"""자비스 v0 대화 엔진. 기억 방식(0/A/B)을 골라 쓴다."""
from __future__ import annotations

from config import Run, korean_date
from groq_client import Completion, GroqClient
from memory_a import SummaryNoteMemory
from memory_b import TranscriptSearchMemory
from memory_m import StructuredMemory

CHAT_MAX_TOKENS = 2048


class NoMemory:
    """방식 0 (대조군): 아무것도 저장하지 않는다."""

    label = ""

    def context_for_turn(self, user_text: str, session: int) -> str:
        return ""

    def context_for_quiz(self, questions: list[str], cp: int) -> str:
        return ""

    def is_ready_for(self, cp: int) -> bool:
        return True

    def end_session(self, session: int, date: str, turns: list[dict]) -> None:
        pass


def make_memory(method: str, run: Run, client: GroqClient):
    if method == "0":
        return NoMemory()
    if method == "A":
        # 1단계: memory_type=M이면 방식 A 자리에 기억 M을 쓴다
        return StructuredMemory(run, client) if run.settings.memory_type == "M" else SummaryNoteMemory(run, client)
    if method == "B":
        return TranscriptSearchMemory(run)
    raise ValueError(f"알 수 없는 기억 방식: {method}")


def system_prompt(date: str, memory_label: str, memory_text: str, style: str = "") -> str:
    lines = ["너는 사용자의 개인 비서 자비스다. 사용자와 한국어로 대화한다."]
    if style:
        lines.append(style)
    lines.append(f"오늘은 {korean_date(date)}이다.")
    prompt = "\n".join(lines)
    if memory_text:
        # 기억 M은 제목을 보여주기 형식 안에 직접 갖는다 (label 없음)
        prompt += f"\n\n[{memory_label}]\n{memory_text}" if memory_label else f"\n\n{memory_text}"
    return prompt


class Jarvis:
    def __init__(self, memory, client: GroqClient, run: Run, method: str):
        self.memory = memory
        self._client = client
        self._settings = run.settings
        self._method = method

    def reply(self, session: int, date: str, history: list[dict], user_text: str, tag: str) -> str:
        """이번 턴의 답을 돌려준다. 내부 추론은 logs/에만 남고 대화 기록에는 들어가지 않는다."""
        memory_text = self.memory.context_for_turn(user_text, session)
        system = system_prompt(
            date, self.memory.label, memory_text, style="답은 자연스럽고 간결하게, 보통 세 문장 이내로 한다."
        )
        messages = [{"role": "system", "content": system}, *history, {"role": "user", "content": user_text}]
        return self._generate(tag, messages, CHAT_MAX_TOKENS).content.strip()

    def answer_quiz(self, date: str, memory_text: str, prompt: str, tag: str) -> Completion:
        """대화 기록 없이 기억 장치의 내용만 주고 퀴즈 묶음을 푼다."""
        system = system_prompt(date, self.memory.label, memory_text)
        messages = [{"role": "system", "content": system}, {"role": "user", "content": prompt}]
        return self._generate(tag, messages, CHAT_MAX_TOKENS * 2)

    def _generate(self, tag: str, messages: list[dict], max_tokens: int) -> Completion:
        return self._client.complete(
            tag=tag,
            model=self._settings.jarvis_model,
            messages=messages,
            temperature=self._settings.jarvis_temperature,
            max_tokens=max_tokens,
            reasoning_effort=self._settings.reasoning_effort,
        )
