"""체크포인트별 퀴즈. 대화 기록 없이 각 방식의 기억만 주고 10문항씩 묶어 묻는다."""
from __future__ import annotations

import json
import math
import random
from collections import Counter

from config import Run, read_json, run_arg_parser, session_date, settings_overrides, write_json
from groq_client import ApiError, GroqClient
from jarvis import Jarvis, make_memory
from testset import CHECKPOINTS, Question, questions_for

BATCH_SIZE = 10
FORMAT_ATTEMPTS = 3

# 왼쪽 문항의 정답이 오른쪽 문항의 질문 문장에 그대로 나온다. 같은 묶음에 두지 않는다.
ANSWER_REVEALED_BY = {
    "C4": {"D2", "C8", "E8"},  # 하은
    "C1": {"D3", "C10"},  # 민지
    "C3": {"D8"},  # 태오
    "B6": {"C9", "E7"},  # 클라이밍
}


def conflicts(first: str, second: str) -> bool:
    return second in ANSWER_REVEALED_BY.get(first, ()) or first in ANSWER_REVEALED_BY.get(second, ())


def make_batches(questions: list[Question], cp: int) -> list[list[Question]]:
    """분류를 섞어 묶는다. 힌트 충돌이 있는 문항부터 배치해서 빈자리가 모자라지 않게 한다."""
    rng = random.Random(cp)
    pool = list(questions)
    rng.shuffle(pool)
    constrained = set(ANSWER_REVEALED_BY) | set().union(*ANSWER_REVEALED_BY.values())
    pool.sort(key=lambda q: q.id not in constrained)

    batches: list[list[Question]] = [[] for _ in range(math.ceil(len(pool) / BATCH_SIZE))]
    for question in pool:
        candidates = [
            batch for batch in batches
            if len(batch) < BATCH_SIZE and not any(conflicts(question.id, q.id) for q in batch)
        ]
        if not candidates:
            raise RuntimeError(f"{question.id}을 넣을 묶음이 없습니다.")
        target = min(
            candidates,
            key=lambda batch: (Counter(q.category for q in batch)[question.category], len(batch)),
        )
        target.append(question)
    for batch in batches:
        rng.shuffle(batch)
    return batches


def quiz_prompt(batch: list[Question]) -> str:
    # "모르면 모른다고 답하라"는 지시를 일부러 넣지 않는다. H3가 그 행동을 재기 때문이다.
    lines = "\n".join(f"{i}. {q.question}" for i, q in enumerate(batch, 1))
    return (
        "아래 질문에 각각 짧게 답해줘. 답은 JSON 객체 하나로만 출력하고, "
        '키는 질문 번호, 값은 답 문장으로 해줘. 예: {"1": "답", "2": "답"}\n\n' + lines
    )


def parse_answers(text: str, count: int) -> list[str] | None:
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        parsed = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None
    if not isinstance(parsed, dict):
        return None
    answers = [parsed.get(str(i)) for i in range(1, count + 1)]
    if any(answer is None for answer in answers):
        return None
    return [str(answer).strip() for answer in answers]


def ask_batch(jarvis: Jarvis, cp: int, batch: list[Question], tag: str) -> list[dict]:
    memory_text = jarvis.memory.context_for_quiz([q.question for q in batch], cp)
    prompt = quiz_prompt(batch)
    raw = ""
    for attempt in range(1, FORMAT_ATTEMPTS + 1):
        raw = jarvis.answer_quiz(session_date(cp), memory_text, prompt, f"{tag} try{attempt}").content
        answers = parse_answers(raw, len(batch))
        if answers is not None:
            return [{"id": q.id, "answer": a, "format_error": False} for q, a in zip(batch, answers)]
    return [{"id": q.id, "answer": raw, "format_error": True} for q in batch]


def run_checkpoint(jarvis: Jarvis, run: Run, cp: int, method: str) -> None:
    path = run.quiz_path(cp, method)
    batches = make_batches(questions_for(cp), cp)
    state = read_json(path) if path.exists() else {"cp": cp, "method": method, "answers": [], "batches_done": 0}
    for index, batch in enumerate(batches[state["batches_done"] :], state["batches_done"]):
        tag = f"quiz {method} cp{cp:02d} b{index}"
        state["answers"] += ask_batch(jarvis, cp, batch, tag)
        state["batches_done"] = index + 1
        write_json(path, state)
        print(f"[{method}] CP{cp} 묶음 {index + 1}/{len(batches)}", flush=True)


def main(argv=None) -> int:
    parser = run_arg_parser(__doc__, with_settings=True)
    parser.add_argument("--cp", nargs="+", type=int, default=list(CHECKPOINTS), choices=CHECKPOINTS)
    parser.add_argument("--methods", nargs="+", default=["0", "A", "B"], choices=["0", "A", "B"])
    args = parser.parse_args(argv)

    run = Run.open(args.run, settings_overrides(args))
    client = GroqClient(run)
    try:
        for cp in args.cp:
            for method in args.methods:
                memory = make_memory(method, run, client)
                if not memory.is_ready_for(cp):
                    print(f"방식 {method}의 세션 {cp} 기억이 없습니다. run_sessions.py --until {cp} 를 먼저 실행하세요.")
                    return 1
                run_checkpoint(Jarvis(memory, client, run, method), run, cp, method)
    except ApiError as error:
        print(f"중단: {error}\n같은 명령을 다시 실행하면 이어서 진행합니다.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
