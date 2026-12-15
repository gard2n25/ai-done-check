"""대형 모델 비교 시험 (2026-12-16): 메모 AI를 Claude로 바꿀 때 쓰는 호출기.

GroqClient.complete가 모델 이름이 claude- 로 시작하면 이쪽으로 넘긴다.
- 로그는 Groq와 같은 logs/<run>/api_calls.jsonl 형식으로 남긴다. usage는 prompt_tokens·completion_tokens로 옮겨 적어
  기존 분석 스크립트가 그대로 읽는다. completion_tokens에는 생각 토큰이 들어 있다.
- 생각: adaptive, effort low (gpt-oss 추론 low에 맞춤). temperature는 보내지 않는다 (Haiku 5.5·Sonnet 5.5는 기본값만 받음).
- 지출 장부: 에이전트 회사 logs/ledger.jsonl (같은 API 키·같은 잔액)에 호출마다 한 줄 적는다.
  부르기 전에 장부 합계가 상한(4.50달러)이나 이번 시험 상한(JARVIS_CLAUDE_CAP, 기본 3.70달러)에 닿았으면 멈춘다.
- 키: 환경변수 ANTHROPIC_API_KEY → 이 폴더 .env → 에이전트 회사 .env 순서.
"""
from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path

PRICES = {  # 달러 / 100만 토큰. 2026-12-16 Anthropic 가격 페이지 (Haiku는 입력 10만 토큰 이하 기준)
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.00, 10.00),
}
HAIKU_LONG = (0.50, 2.50)  # Haiku 5.5 입력 10만 토큰 초과
LONG_PROMPT_TOKENS = 100_000
AGENT_COMPANY = Path(os.environ.get("JARVIS_AGENT_COMPANY", r"C:\사업\에이전트 회사"))
LEDGER_PATH = AGENT_COMPANY / "logs" / "ledger.jsonl"
LEDGER_CAP = 4.50  # 에이전트 회사 config.BUDGET_CAP_USD와 같음
EXPERIMENT_TAG = "jarvis-model-compare"
KST = dt.timezone(dt.timedelta(hours=9))


class BudgetStop(RuntimeError):
    pass


def cost_of(model: str, input_tokens: int, output_tokens: int) -> float:
    price_in, price_out = PRICES[model]
    if model == "claude-haiku-5-5" and input_tokens > LONG_PROMPT_TOKENS:
        price_in, price_out = HAIKU_LONG
    return (input_tokens * price_in + output_tokens * price_out) / 1_000_000


def ledger_totals(path: Path = LEDGER_PATH) -> tuple[float, float]:
    """(장부 전체 실제 지출, 이번 시험 지출)"""
    total = experiment = 0.0
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            if row.get("mock"):
                continue
            total += row["cost_usd"]
            if row.get("dept") == EXPERIMENT_TAG:
                experiment += row["cost_usd"]
    return total, experiment


def _api_key() -> str:
    from dotenv import dotenv_values

    key = os.environ.get("ANTHROPIC_API_KEY")
    if key:
        return key
    for env in (Path(__file__).resolve().parent / ".env", AGENT_COMPANY / ".env"):
        if env.exists():
            key = dotenv_values(env).get("ANTHROPIC_API_KEY")
            if key:
                return key
    raise SystemExit("ANTHROPIC_API_KEY가 없습니다 (환경변수, 이 폴더 .env, 에이전트 회사 .env 모두 없음).")


class ClaudeCaller:
    def __init__(self, log, sdk_client=None, ledger_path: Path = LEDGER_PATH, cap: float | None = None):
        self._log = log  # GroqClient._log와 같은 모양: (tag, attempt, payload, status, body, seconds, headers)
        self._ledger_path = ledger_path
        self._cap = cap if cap is not None else float(os.environ.get("JARVIS_CLAUDE_CAP", "3.70"))
        if sdk_client is None:
            import anthropic

            sdk_client = anthropic.Anthropic(api_key=_api_key(), max_retries=6)
        self._sdk = sdk_client

    def check_budget(self) -> None:
        total, experiment = ledger_totals(self._ledger_path)
        if total >= LEDGER_CAP:
            raise BudgetStop(f"장부 누적 ${total:.4f} >= 상한 ${LEDGER_CAP}. Claude 호출을 멈춥니다.")
        if experiment >= self._cap:
            raise BudgetStop(f"이번 시험 누적 ${experiment:.4f} >= 시험 상한 ${self._cap}. Claude 호출을 멈춥니다.")

    def complete(self, tag: str, model: str, messages: list[dict], max_tokens: int):
        """한 번 부른다 (재시도는 SDK). (Completion, finish_reason) 을 돌려준다."""
        from groq_client import Completion  # 순환 import 피하기

        self.check_budget()
        system = "\n".join(m["content"] for m in messages if m["role"] == "system")
        rest = [{"role": m["role"], "content": m["content"]} for m in messages if m["role"] != "system"]
        payload = {
            "model": model, "max_tokens": max_tokens, "messages": rest,
            "thinking": {"type": "adaptive"}, "output_config": {"effort": "low"},
        }
        if system:
            payload["system"] = system
        started = dt.datetime.now()
        response = self._sdk.messages.create(**payload)
        seconds = (dt.datetime.now() - started).total_seconds()
        text = "".join(b.text for b in response.content if b.type == "text")
        usage = response.usage
        input_tokens = usage.input_tokens + (usage.cache_read_input_tokens or 0) + (usage.cache_creation_input_tokens or 0)
        output_tokens = usage.output_tokens
        answer_tokens = self._count_answer(model, text)
        reasoning_tokens = max(output_tokens - answer_tokens, 0) if answer_tokens is not None else None
        finish = {"end_turn": "stop", "max_tokens": "length", "refusal": "refusal"}.get(response.stop_reason,
                                                                                        response.stop_reason or "")
        cost = cost_of(model, input_tokens, output_tokens)
        body = {
            "id": response.id, "model": response.model, "provider": "anthropic",
            "choices": [{"index": 0, "message": {"role": "assistant", "content": text, "reasoning": ""},
                         "finish_reason": finish}],
            "stop_reason": response.stop_reason,
            "usage": {"prompt_tokens": input_tokens, "completion_tokens": output_tokens,
                      "total_tokens": input_tokens + output_tokens,
                      "completion_tokens_details": {"reasoning_tokens": reasoning_tokens},
                      "anthropic": usage.model_dump() if hasattr(usage, "model_dump") else dict(usage)},
            "cost_usd": round(cost, 6),
        }
        self._log(tag, 1, payload, 200, body, seconds, {})
        self._record(tag, model, input_tokens, output_tokens, cost)
        completion = Completion(content=text, reasoning="", finish_reason=finish, prompt_tokens=input_tokens,
                                completion_tokens=output_tokens, reasoning_tokens=reasoning_tokens)
        return completion

    def _count_answer(self, model: str, text: str) -> int | None:
        """답 글자만의 토큰 수 (무료 count_tokens). 메시지 틀 몫을 빼려고 '.' 하나의 수를 뺀다."""
        if not text:
            return 0
        try:
            full = self._sdk.messages.count_tokens(model=model, messages=[{"role": "user", "content": text}])
            base = self._sdk.messages.count_tokens(model=model, messages=[{"role": "user", "content": "."}])
            return max(full.input_tokens - base.input_tokens + 1, 0)
        except Exception:  # 세기 실패는 시험을 멈출 일이 아니다
            return None

    def _record(self, tag: str, model: str, input_tokens: int, output_tokens: int, cost: float) -> None:
        self._ledger_path.parent.mkdir(parents=True, exist_ok=True)
        row = {"time": dt.datetime.now(KST).isoformat(timespec="seconds"), "dept": EXPERIMENT_TAG, "task": tag,
               "model": model, "mock": False, "input_tokens": input_tokens, "output_tokens": output_tokens,
               "cache_read": 0, "cache_write": 0, "searches": 0, "cost_usd": round(cost, 6)}
        with self._ledger_path.open("a", encoding="utf-8") as ledger:
            ledger.write(json.dumps(row, ensure_ascii=False) + "\n")
