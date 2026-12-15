"""방식 A: 세션이 끝날 때마다 기존 메모와 대화를 합쳐 메모를 다시 쓴다.

세션별 메모를 memory/<run>/a_history/ 에 보관해서, 체크포인트 퀴즈가
나중에 실행되어도 그 시점의 메모를 쓸 수 있게 한다.

0+단계(설계 0+ v2 3절)부터는 메모 쓰는 방법(memo_variant)을 7가지 중에서 고른다.
- [오늘 대화]에 자비스 답을 넣을지 (A1·A3는 사용자 말만)
- 원래 지시문에 추가 규칙 R1·R2·R3 중 무엇을 넣을지
지시문 문장은 설계 문서 3절과 글자 그대로 같아야 한다 (tests/test_offline.py가 확인).
"""
from __future__ import annotations

import datetime as dt
import json
import re

from config import Run, korean_date, read_json, write_json, write_text
from groq_client import GroqClient

MAX_TOKENS = 4096
SYSTEM = "너는 개인 비서의 장기 기억 메모를 관리한다."

# 3-1. 원래 지시문 (0단계와 글자 하나까지 같음)
INSTRUCTION_HEAD = """기존 메모와 오늘 대화를 합쳐 사용자에 대한 메모 전체를 다시 써줘.

규칙:
- 앞으로 사용자를 돕는 데 필요한 사실을 짧은 항목으로 적는다.
- 기존 메모에서 여전히 유효한 내용은 유지한다.
- 오늘 대화에서 바뀐 사실은 새 값으로 고친다.
- 사용자가 말하지 않은 내용은 추가하지 않는다."""
INSTRUCTION_TAIL = "- 설명 없이 메모 본문만 출력한다."

# 3-2. 추가 규칙 (글자 그대로). 넣는 자리는 HEAD와 TAIL 사이, 순서는 R1 → R2 → R3.
RULES = {
    "R1": "- 자비스가 제안·추천·작성한 내용은 사용자가 고르거나 동의한 것만 사용자가 정한 사실로 적는다. 사용자가 고르지 않은 제안은 적지 않는다.",
    "R2": "- 사용자가 부탁이나 질문을 하면서 함께 말한 사실(좋아하거나 싫어하는 것, 주변 사람, 하고 있는 일, 예정된 일)도 빠짐없이 적는다.",
    "R3": "- 날짜·이름·장소·물건은 사용자가 쓴 표현을 살려 적는다. 다른 말로 바꾸거나 줄이지 않는다.",
}

# 2절 방식 표: (자비스 답을 [오늘 대화]에 넣는가, 추가 규칙)
VARIANTS = {
    "A": (True, ()),
    "A1": (False, ()),
    "A-R1": (True, ("R1",)),
    "A-R2": (True, ("R2",)),
    "A-R3": (True, ("R3",)),
    "A2": (True, ("R1", "R2", "R3")),
    "A3": (False, ("R1", "R2", "R3")),
}

# 0단계 코드와 같은 이름 (기존 import 호환). memo_variant=A의 지시문이다.
REWRITE_INSTRUCTIONS = f"{INSTRUCTION_HEAD}\n{INSTRUCTION_TAIL}"


# 3-4절 메모 붕괴 방지 장치
GUARD_ATTEMPTS = 3  # 처음 1번 + 같은 요청 최대 2번 더
# 합치기 때 붙이지 않는 자리표시 문장 (붕괴 메모가 이전 내용을 대신해 적은 문장)
PLACEHOLDER = re.compile(r"기존 메모|그대로 유지|여전히 유효|등은 .*유지")


def is_collapse(old_note: str, new_note: str, ratio: float) -> bool:
    """새 메모 글자 수 < 이전 메모 글자 수 × ratio 이면 붕괴. 이전 메모가 없으면 판단하지 않는다."""
    return bool(old_note) and len(new_note) < len(old_note) * ratio


def merge_memos(old_note: str, new_note: str) -> str:
    """이전 메모 줄을 모두 남기고, 새 메모에서 이전에 없던 줄을 뒤에 붙인다. 자리표시 문장은 붙이지 않는다."""
    old_lines = [line for line in old_note.splitlines() if line.strip()]
    seen = {line.strip() for line in old_lines}
    added = []
    for line in new_note.splitlines():
        text = line.strip()
        if text and text not in seen and not PLACEHOLDER.search(text):
            added.append(line.rstrip())
            seen.add(text)
    return "\n".join(old_lines + added)


def instructions_for(variant: str) -> str:
    _, rules = VARIANTS[variant]
    return "\n".join([INSTRUCTION_HEAD, *(RULES[r] for r in rules), INSTRUCTION_TAIL])


def dialogue_for(variant: str, turns: list[dict]) -> str:
    """[오늘 대화] 입력. 고정 답도 보통 답과 똑같이 들어간다."""
    include_jarvis, _ = VARIANTS[variant]
    if include_jarvis:
        return "\n".join(f"사용자: {t['user']}\n자비스: {t['assistant']}" for t in turns)
    return "\n".join(f"사용자: {t['user']}" for t in turns)


class SummaryNoteMemory:
    label = "사용자에 대한 메모"

    def __init__(self, run: Run, client: GroqClient):
        self._run = run
        self._client = client
        self.variant = run.settings.memo_variant

    def context_for_turn(self, user_text: str, session: int) -> str:
        return self._note_after(session - 1)

    def context_for_quiz(self, questions: list[str], cp: int) -> str:
        return self._note_after(cp)

    def is_ready_for(self, cp: int) -> bool:
        return self._snapshot_path(cp).exists()

    def rewrite_messages(self, session: int, date: str, turns: list[dict]) -> list[dict]:
        old_note = self._note_after(session - 1) or "(아직 없음)"
        prompt = (
            f"{instructions_for(self.variant)}\n\n오늘 날짜: {korean_date(date)}\n\n"
            f"[기존 메모]\n{old_note}\n\n[오늘 대화]\n{dialogue_for(self.variant, turns)}"
        )
        return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}]

    def end_session(self, session: int, date: str, turns: list[dict]) -> None:
        settings = self._run.settings
        messages = self.rewrite_messages(session, date, turns)
        old_note = self._note_after(session - 1)
        guarded = settings.collapse_guard and bool(old_note)  # 세션 1은 검사하지 않는다 (이전 메모 없음)
        base_tag = f"memo {self.variant} s{session:02d}"
        attempts = []
        for attempt in range(1, (GUARD_ATTEMPTS if guarded else 1) + 1):
            completion = self._client.complete(
                tag=base_tag if attempt == 1 else f"{base_tag} try{attempt}",  # 같은 요청을 그대로 다시 보낸다
                model=getattr(settings, "memo_model", None) or settings.jarvis_model,  # 비교 시험: 메모 AI만 따로
                messages=messages,
                temperature=settings.jarvis_temperature,
                max_tokens=MAX_TOKENS,
                reasoning_effort=settings.reasoning_effort,
            )
            note = completion.content.strip()
            if not guarded:
                break
            ratio = len(note) / len(old_note)
            attempts.append({"try": attempt, "old_chars": len(old_note), "new_chars": len(note),
                             "ratio": round(ratio, 3), "collapse": is_collapse(old_note, note, settings.collapse_ratio)})
            self._log_guard(session, attempts[-1])
            if not attempts[-1]["collapse"]:
                break
        tokens, source = completion.answer_tokens
        record = {"session": session, "note": note, "tokens": tokens, "tokens_source": source, "chars": len(note)}
        if guarded:
            fallback = attempts[-1]["collapse"]
            if fallback:  # 3번 다 붕괴: API 없이 이전 메모와 마지막 시도 메모를 합친다
                note = merge_memos(old_note, note)
                previous = read_json(self._snapshot_path(session - 1))
                tokens = round(len(note) * previous["tokens"] / max(previous["chars"], 1))
                record.update(note=note, tokens=tokens, tokens_source="estimated_merge", chars=len(note))
                self._log_guard(session, {"try": "merge", "old_chars": len(old_note), "new_chars": len(note),
                                          "ratio": round(len(note) / len(old_note), 3), "collapse_fallback": True})
            record["collapse_guard"] = {"ratio_threshold": settings.collapse_ratio, "attempts": attempts,
                                        "retries": len(attempts) - 1, "collapse_fallback": fallback}
        write_json(self._snapshot_path(session), record)
        write_text(self._run.memory_dir / "a_note.md", note + "\n")

    def _log_guard(self, session: int, entry: dict) -> None:
        path = self._run.logs_dir / "collapse_guard.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as log:
            log.write(json.dumps({"time": dt.datetime.now().isoformat(timespec="seconds"),
                                  "variant": self.variant, "session": session, **entry}, ensure_ascii=False) + "\n")

    def _note_after(self, session: int) -> str:
        path = self._snapshot_path(session)
        return read_json(path)["note"] if path.exists() else ""

    def _snapshot_path(self, session: int):
        return self._run.memory_dir / "a_history" / f"session_{session:02d}.json"
