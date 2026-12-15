"""Groq 호출을 한곳에서 처리한다: 재시도와 원문 로그.

HTTP 시도마다 요청·응답 원문과 토큰 사용량을 logs/<run>/api_calls.jsonl 에 남긴다.
API 키는 헤더로만 보내므로 로그에 들어가지 않는다.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import time
from dataclasses import dataclass

import requests
from dotenv import load_dotenv

from config import CODE_ROOT, Run

URL = "https://api.groq.com/openai/v1/chat/completions"
MAX_ATTEMPTS = 8
MAX_WAIT_SECONDS = 300
TOKEN_BUDGET_STEPS = (1, 2, 4)


class ApiError(RuntimeError):
    """재시도로 해결되지 않은 API 실패. 같은 명령을 다시 실행하면 이어서 진행한다."""


class TokenBudgetExhausted(ApiError):
    """토큰 한도를 끝까지 늘려도 완전한 답(JSON 모드면 올바른 JSON)을 받지 못했다."""


class _JsonTokenLimit(Exception):
    """JSON 모드에서 한도에 걸린 400 (json_validate_failed, "max completion tokens"). 다음 한도 단계로 넘어간다."""


def is_json_token_limit(status: int | None, body) -> bool:
    if status != 400 or not isinstance(body, dict):
        return False
    error = body.get("error") or {}
    return error.get("code") == "json_validate_failed" and "max completion tokens" in str(error.get("failed_generation", ""))


@dataclass(frozen=True)
class Completion:
    content: str
    reasoning: str
    finish_reason: str
    prompt_tokens: int
    completion_tokens: int
    reasoning_tokens: int | None  # API가 알려주지 않으면 None

    @property
    def answer_tokens(self) -> tuple[int, str]:
        """최종 답의 토큰 수와 출처. 추론 토큰이 보고되지 않으면 글자 수 비율로 추정한다."""
        if self.reasoning_tokens is not None:
            return self.completion_tokens - self.reasoning_tokens, "reported"
        if not self.reasoning:
            return self.completion_tokens, "reported"
        share = len(self.content) / (len(self.content) + len(self.reasoning))
        return round(self.completion_tokens * share), "estimated"


def reasoning_tokens_in(usage: dict) -> int | None:
    # Groq Chat Completions 문서에 이 필드가 없다. 응답에 있을 때만 쓴다.
    for details_key in ("completion_tokens_details", "output_tokens_details"):
        details = usage.get(details_key) or {}
        if details.get("reasoning_tokens") is not None:
            return details["reasoning_tokens"]
    return None


class GroqClient:
    def __init__(self, run: Run):
        load_dotenv(CODE_ROOT / ".env", override=True)  # 시스템 환경변수보다 .env의 키를 우선
        self._key = os.environ.get("GROQ_API_KEY")
        if not self._key:
            raise SystemExit("GROQ_API_KEY가 없습니다. .env에 넣어주세요 (.env.example 참고).")
        self._log_path = run.api_log_path
        self._system_prompt_log_path = run.system_prompt_log_path
        self._log_path.parent.mkdir(parents=True, exist_ok=True)

    def complete(
        self,
        tag: str,
        model: str,
        messages: list[dict],
        temperature: float,
        max_tokens: int,
        reasoning_effort: str | None = None,
        json_mode: bool = False,
        reasoning_format: str | None = None,
    ) -> Completion:
        """최종 답을 받을 때까지 호출한다. 답이 비거나 잘리면 토큰 한도를 늘려 다시 시도한다.
        JSON 모드에서 한도에 걸려 Groq가 400 json_validate_failed를 주면 잘린 것과 똑같이 다음 단계로 넘어간다."""
        self._log_system_prompt(tag, model, messages)
        if model.startswith("claude-"):  # 대형 모델 비교 시험 (2026-12-16): 메모 AI만 Claude
            return self._complete_claude(tag, model, messages, max_tokens)
        payload = {"model": model, "messages": messages, "temperature": temperature}
        if reasoning_effort:
            payload["reasoning_effort"] = reasoning_effort
        if reasoning_format:
            payload["reasoning_format"] = reasoning_format
        if json_mode:
            payload["response_format"] = {"type": "json_object"}

        for step in TOKEN_BUDGET_STEPS:
            payload["max_completion_tokens"] = max_tokens * step
            try:
                completion = self._post_until_ok(tag, payload)
            except _JsonTokenLimit:
                continue
            if completion.content.strip() and completion.finish_reason != "length":
                return completion
        raise TokenBudgetExhausted(f"[{tag}] 토큰 한도를 늘려도 완전한 답을 받지 못했습니다.")

    def _complete_claude(self, tag: str, model: str, messages: list[dict], max_tokens: int) -> Completion:
        """Groq 경로와 같은 규칙: 답이 비거나 잘리면 한도를 늘려 다시. 생각 토큰 몫으로 8000을 더 준다."""
        from claude_client import BudgetStop, ClaudeCaller

        if getattr(self, "_claude", None) is None:
            self._claude = ClaudeCaller(self._log)
        for step in TOKEN_BUDGET_STEPS:
            try:
                completion = self._claude.complete(tag, model, messages, max_tokens * step + 8000)
            except BudgetStop as error:
                raise ApiError(f"[{tag}] {error}") from error
            except Exception as error:  # SDK가 재시도한 뒤의 실패
                raise ApiError(f"[{tag}] Claude 호출 실패: {type(error).__name__}: {error}") from error
            if completion.finish_reason == "refusal":
                raise ApiError(f"[{tag}] Claude가 거절했습니다 (stop_reason refusal).")
            if completion.content.strip() and completion.finish_reason != "length":
                return completion
        raise TokenBudgetExhausted(f"[{tag}] 토큰 한도를 늘려도 완전한 답을 받지 못했습니다.")

    def _post_until_ok(self, tag: str, payload: dict) -> Completion:
        headers = {"Authorization": f"Bearer {self._key}"}
        problem = "알 수 없는 오류"
        for attempt in range(1, MAX_ATTEMPTS + 1):
            started = time.monotonic()
            try:
                response = requests.post(URL, headers=headers, json=payload, timeout=180)
            except requests.RequestException as error:
                problem = f"{type(error).__name__}"
                self._log(tag, attempt, payload, None, problem, time.monotonic() - started, {})
                self._wait(tag, attempt, None, problem)
                continue

            body = _parse_body(response)
            self._log(
                tag, attempt, payload, response.status_code, body,
                time.monotonic() - started, _rate_headers(response),
            )
            if response.status_code == 200:
                return parse_completion(body)
            problem = f"HTTP {response.status_code}: {_error_message(body)}"
            if is_json_token_limit(response.status_code, body):
                raise _JsonTokenLimit(problem)
            if response.status_code != 429 and response.status_code < 500:
                raise ApiError(f"[{tag}] {problem}")
            self._wait(tag, attempt, response.headers.get("retry-after"), problem)
        raise ApiError(f"[{tag}] {MAX_ATTEMPTS}번 시도했지만 실패했습니다. 마지막 오류: {problem}")

    def _wait(self, tag: str, attempt: int, retry_after: str | None, problem: str) -> None:
        seconds = float(retry_after) if retry_after else min(2**attempt, 60)
        if seconds > MAX_WAIT_SECONDS:
            raise ApiError(
                f"[{tag}] {seconds:.0f}초를 기다려야 합니다 ({problem}). "
                "한도가 풀린 뒤 같은 명령을 다시 실행하면 이어서 진행합니다."
            )
        print(f"  대기 {seconds:.0f}초 ({tag}, {problem})", flush=True)
        time.sleep(seconds)

    def _log_system_prompt(self, tag: str, model: str, messages: list[dict]) -> None:
        record = {
            "time": dt.datetime.now().isoformat(timespec="seconds"),
            "tag": tag,
            "model": model,
            "system_prompt": "\n".join(m["content"] for m in messages if m["role"] == "system"),
        }
        with self._system_prompt_log_path.open("a", encoding="utf-8") as log:
            log.write(json.dumps(record, ensure_ascii=False) + "\n")

    def _log(self, tag, attempt, payload, status, body, seconds, rate_headers) -> None:
        record = {
            "time": dt.datetime.now().isoformat(timespec="seconds"),
            "tag": tag,
            "attempt": attempt,
            "status": status,
            "seconds": round(seconds, 3),
            "request": payload,
            "response": body,
            "rate_limit_headers": rate_headers,
        }
        with self._log_path.open("a", encoding="utf-8") as log:
            log.write(json.dumps(record, ensure_ascii=False) + "\n")


def _parse_body(response):
    try:
        return response.json()
    except ValueError:
        return response.text


def _error_message(body) -> str:
    if isinstance(body, dict):
        return str((body.get("error") or {}).get("message", body))
    return str(body)[:300]


def _rate_headers(response) -> dict:
    return {
        key.lower(): value
        for key, value in response.headers.items()
        if key.lower() == "retry-after" or key.lower().startswith("x-ratelimit-")
    }


def parse_completion(body: dict) -> Completion:
    choice = body["choices"][0]
    message = choice["message"]
    usage = body.get("usage") or {}
    return Completion(
        content=message.get("content") or "",
        reasoning=message.get("reasoning") or "",
        finish_reason=choice.get("finish_reason") or "",
        prompt_tokens=usage.get("prompt_tokens", 0),
        completion_tokens=usage.get("completion_tokens", 0),
        reasoning_tokens=reasoning_tokens_in(usage),
    )
