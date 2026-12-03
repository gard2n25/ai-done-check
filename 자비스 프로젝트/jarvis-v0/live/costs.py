"""비용 지킴이 (설계 v9 3-11): Groq를 부르기 전마다 이번 달 사용액을 로컬 기록으로 계산한다.

- 더하는 기록: 1-1 시험 logs/*/api_calls.jsonl + 봇 live/data/api_calls.jsonl (HTTP 시도마다 한 줄, groq_client가 씀)
- 단가: config.PRICES (report.py와 같음). 캐시 할인은 반영하지 않는다. 정확한 값은 Groq 콘솔.
- 달: 한국 시간 기준. 기록의 time은 노트북 시각(한국)이라 앞 7글자(YYYY-MM)로 고른다.
"""
from __future__ import annotations

import json
from pathlib import Path

from config import PRICES
from groq_client import ApiError, Completion


class BudgetGuard(ApiError):
    """이번 달 사용액이 지킴이 기준을 넘어 Groq를 부르지 않았다."""


def usage_of(record: dict) -> dict:
    response = record.get("response")
    return (response.get("usage") or {}) if isinstance(response, dict) else {}


def record_cost(record: dict) -> float:
    usage = usage_of(record)
    price_in, price_out = PRICES.get((record.get("request") or {}).get("model"), (0.0, 0.0))
    return (usage.get("prompt_tokens", 0) * price_in + usage.get("completion_tokens", 0) * price_out) / 1_000_000


def jsonl_records(lines, path: Path, on_bad=None, first_line: int = 1):
    """JSONL 줄을 하나씩 읽는다. 깨진 줄(반쯤 쓰인 줄 등)은 건너뛰고 on_bad(path, 줄 번호)만 부른다 (2026-11-30)."""
    for number, line in enumerate(lines, first_line):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except ValueError:
            if on_bad is not None:
                on_bad(path, number)
            continue
        if isinstance(record, dict):
            yield record
        elif on_bad is not None:
            on_bad(path, number)


class SpendMeter:
    """파일마다 (크기, 수정 시각)이 같으면 지난 계산을 다시 쓴다. 1-1 기록(약 100MB)을 매번 읽지 않으려고."""

    def __init__(self, paths_fn, on_bad=None):
        self._paths_fn = paths_fn  # 부를 때마다 파일 목록을 다시 본다 (새 실행 폴더가 생겨도 들어가게)
        self._cache: dict[Path, tuple[tuple[int, float], dict[str, float]]] = {}
        self._on_bad = on_bad

    def month_total(self, month: str) -> float:
        total = 0.0
        for path in self._paths_fn():
            if not path.exists():
                continue
            stat = path.stat()
            key = (stat.st_size, stat.st_mtime)
            cached = self._cache.get(path)
            if cached is None or cached[0] != key:
                cached = (key, by_month(path, self._on_bad))
                self._cache[path] = cached
            total += cached[1].get(month, 0.0)
        return total


def by_month(path: Path, on_bad=None) -> dict[str, float]:
    months: dict[str, float] = {}
    with path.open(encoding="utf-8", errors="replace") as log:  # 끊긴 줄에 반쪽 글자가 있어도 읽는다
        for record in jsonl_records(log, path, on_bad):
            month = str(record.get("time", ""))[:7]
            months[month] = months.get(month, 0.0) + record_cost(record)
    return months


def call_kind(tag: str) -> str:
    """calls.jsonl의 tag: chat / memo_main / memo_pick / memo_missing (JSON 다시 묻기 " tryN"은 같은 종류)."""
    if tag.startswith("chat"):
        return "chat"
    words = [w for w in tag.split() if not w.startswith("try")]
    return {"pick": "memo_pick", "missing": "memo_missing"}.get(words[-1], "memo_main")


class GuardedClient:
    """GroqClient 앞에 선다: 부르기 전에 지킴이 확인, 부른 뒤 calls.jsonl 한 줄.

    calls.jsonl의 토큰·비용은 그 호출이 api_calls.jsonl에 남긴 HTTP 시도를 모두 더한 값이다 (다시 시도 포함).
    snapshot은 그 호출이 본 기억 스냅숏 번호 (대화: 보여준 기억, 메모: [지금 기억 목록]의 바탕). 봇이 정해 둔다.
    """

    def __init__(self, inner, meter: SpendMeter, guard: float, api_log_path: Path, calls_path: Path, clock,
                 on_bad=None, on_error=None):
        self._inner = inner
        self._on_bad = on_bad  # 깨진 줄: (파일, 줄 번호)
        self._on_error = on_error  # calls.jsonl 쓰기 실패: 예외 (원래 결과·예외를 덮지 않는다)
        self._meter = meter
        self._guard = guard
        self._api_log = api_log_path
        self._calls = calls_path
        self._clock = clock
        self.snapshot: int = 0
        self.session: int | None = None
        self.prompt: str | None = None  # 대화 호출이 쓴 지시문 파일 이름 (메모 호출은 None)

    def spend(self) -> float:
        return self._meter.month_total(self._clock().strftime("%Y-%m"))

    def over_budget(self) -> bool:
        return self.spend() > self._guard

    def complete(self, tag: str, model: str, messages: list[dict], temperature: float, max_tokens: int,
                 reasoning_effort: str | None = None, json_mode: bool = False,
                 reasoning_format: str | None = None) -> Completion:
        spent = self.spend()
        if spent > self._guard:
            raise BudgetGuard(f"[{tag}] 이번 달 사용액 추정 ${spent:.4f}가 지킴이 기준 ${self._guard}를 넘었습니다.")
        start = self._api_log.stat().st_size if self._api_log.exists() else 0
        try:
            return self._inner.complete(tag=tag, model=model, messages=messages, temperature=temperature,
                                        max_tokens=max_tokens, reasoning_effort=reasoning_effort,
                                        json_mode=json_mode, reasoning_format=reasoning_format)
        finally:
            try:
                self._record(tag, model, start, reasoning_effort)
            except Exception as error:  # 기록 실패가 Groq 결과나 원래 예외를 덮지 않게 (2026-11-30)
                if self._on_error is not None:
                    self._on_error(error)

    def _record(self, tag: str, model: str, start: int, reasoning_effort: str | None = None) -> None:
        prompt = completion = reasoning = attempts = 0
        cost = 0.0
        statuses = []
        if self._api_log.exists():
            with self._api_log.open("rb") as log:
                first_line = log.read(start).count(b"\n") + 1  # 깨진 줄 번호를 파일 전체 기준으로
                rest = log.read().decode("utf-8", errors="replace").splitlines()
                for record in jsonl_records(rest, self._api_log, self._on_bad, first_line):
                    attempts += 1
                    statuses.append(record.get("status"))
                    cost += record_cost(record)
                    usage = usage_of(record)
                    prompt += usage.get("prompt_tokens", 0)
                    completion += usage.get("completion_tokens", 0)
                    details = usage.get("completion_tokens_details") or usage.get("output_tokens_details") or {}
                    reasoning += details.get("reasoning_tokens") or 0
        entry = {"ts": self._clock().isoformat(timespec="seconds"), "tag": call_kind(tag), "groq_tag": tag,
                 "model": model, "session": self.session, "prompt_tokens": prompt, "completion_tokens": completion,
                 "reasoning_tokens": reasoning, "cost": round(cost, 6), "http_attempts": attempts,
                 "statuses": statuses, "snapshot": self.snapshot,
                 "prompt": self.prompt, "reasoning_effort": reasoning_effort}  # 쓴 추론 강도 (2026-12-02)
        self._calls.parent.mkdir(parents=True, exist_ok=True)
        with self._calls.open("a", encoding="utf-8") as out:
            out.write(json.dumps(entry, ensure_ascii=False) + "\n")
