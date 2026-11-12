"""방식 A: 세션이 끝날 때마다 기존 메모와 대화를 합쳐 메모를 다시 쓴다.

세션별 메모를 memory/<run>/a_history/ 에 보관해서, 체크포인트 퀴즈가
나중에 실행되어도 그 시점의 메모를 쓸 수 있게 한다.
"""
from __future__ import annotations

from config import Run, korean_date, read_json, write_json, write_text
from groq_client import GroqClient

MAX_TOKENS = 4096

REWRITE_INSTRUCTIONS = """기존 메모와 오늘 대화를 합쳐 사용자에 대한 메모 전체를 다시 써줘.

규칙:
- 앞으로 사용자를 돕는 데 필요한 사실을 짧은 항목으로 적는다.
- 기존 메모에서 여전히 유효한 내용은 유지한다.
- 오늘 대화에서 바뀐 사실은 새 값으로 고친다.
- 사용자가 말하지 않은 내용은 추가하지 않는다.
- 설명 없이 메모 본문만 출력한다."""


class SummaryNoteMemory:
    label = "사용자에 대한 메모"

    def __init__(self, run: Run, client: GroqClient):
        self._run = run
        self._client = client

    def context_for_turn(self, user_text: str, session: int) -> str:
        return self._note_after(session - 1)

    def context_for_quiz(self, questions: list[str], cp: int) -> str:
        return self._note_after(cp)

    def is_ready_for(self, cp: int) -> bool:
        return self._snapshot_path(cp).exists()

    def end_session(self, session: int, date: str, turns: list[dict]) -> None:
        settings = self._run.settings
        old_note = self._note_after(session - 1) or "(아직 없음)"
        dialogue = "\n".join(f"사용자: {t['user']}\n자비스: {t['assistant']}" for t in turns)
        prompt = (
            f"{REWRITE_INSTRUCTIONS}\n\n오늘 날짜: {korean_date(date)}\n\n"
            f"[기존 메모]\n{old_note}\n\n[오늘 대화]\n{dialogue}"
        )
        completion = self._client.complete(
            tag=f"memo A s{session:02d}",
            model=settings.jarvis_model,
            messages=[
                {"role": "system", "content": "너는 개인 비서의 장기 기억 메모를 관리한다."},
                {"role": "user", "content": prompt},
            ],
            temperature=settings.jarvis_temperature,
            max_tokens=MAX_TOKENS,
            reasoning_effort=settings.reasoning_effort,
        )
        note = completion.content.strip()
        tokens, source = completion.answer_tokens
        write_json(
            self._snapshot_path(session),
            {"session": session, "note": note, "tokens": tokens,
             "tokens_source": source, "chars": len(note)},
        )
        write_text(self._run.memory_dir / "a_note.md", note + "\n")

    def _note_after(self, session: int) -> str:
        path = self._snapshot_path(session)
        return read_json(path)["note"] if path.exists() else ""

    def _snapshot_path(self, session: int):
        return self._run.memory_dir / "a_history" / f"session_{session:02d}.json"
