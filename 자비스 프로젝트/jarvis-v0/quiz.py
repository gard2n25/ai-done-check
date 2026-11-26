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

# 테스트셋 v4: G·H 질문에 A~F의 정답(옛 값 포함)이 나오는 경우를 더한다. v3 묶음은 바뀌지 않게 따로 둔다.
ANSWER_REVEALED_BY_V4 = {
    **ANSWER_REVEALED_BY,
    "C4": ANSWER_REVEALED_BY["C4"] | {"G6", "G13"},  # 하은
    "C1": ANSWER_REVEALED_BY["C1"] | {"G9", "G18"},  # 민지
    "B1": {"G2"},  # 고수
    "B3": {"G4"},  # 빌 에반스
    "B10": {"H4"},  # 산
    "C10": {"G18"},  # 일본
    "D1": {"H1"},  # 12월 5일
    "D5": {"G10"},  # 청주
    "E3": {"G5"},  # 채식
    "E4": {"G17"},  # 오세린
    "E5": {"G14"},  # 12월 8일 (옛 값)
    "E6": {"G7", "G15"},  # 가계부 (옛 값), 등산 기록 앱
    "F4": {"G8"},  # 컵라면
}
# 테스트셋 v7 (대본 v4, 한서아): 왼쪽 문항의 정답이 오른쪽 문항의 질문에 나온다 (E는 새 값).
ANSWER_REVEALED_BY_V7 = {
    "A4": {"G2"},  # 콩이
    "B6": {"G7", "C8", "E7"},  # 수영
    "C1": {"C9"},  # 도윤
    "C3": {"C10", "D6", "G20"},  # 수아
    "C4": {"D2", "E8", "G16", "H3"},  # 준호
    "C5": {"G9"},  # 귤
    "C7": {"G14"},  # 춘천
    "C8": {"G21"},  # 가은
    "E1": {"H4"},  # 망원동 (새 값)
    "E2": {"G11"},  # 아이폰 (새 값)
    "E6": {"G15"},  # 팟캐스트 (새 값)
    "E8": {"G16"},  # 가게 오픈 (새 값)
    "F2": {"G3"},  # 장갑
}
# v5·v6는 v4와 질문이 같고 채점 규칙·정답 기준만 다르다.
REVEALED_BY_TESTSET = {"v3": ANSWER_REVEALED_BY, "v4": ANSWER_REVEALED_BY_V4,
                       "v5": ANSWER_REVEALED_BY_V4, "v6": ANSWER_REVEALED_BY_V4, "v7": ANSWER_REVEALED_BY_V7}


def conflicts(first: str, second: str, revealed: dict = ANSWER_REVEALED_BY) -> bool:
    return second in revealed.get(first, ()) or first in revealed.get(second, ())


def make_batches(questions: list[Question], cp: int, revealed: dict = ANSWER_REVEALED_BY) -> list[list[Question]]:
    """분류를 섞어 묶는다. 힌트 충돌이 있는 문항부터 배치해서 빈자리가 모자라지 않게 한다."""
    rng = random.Random(cp)
    pool = list(questions)
    rng.shuffle(pool)
    constrained = set(revealed) | set().union(*revealed.values())
    pool.sort(key=lambda q: q.id not in constrained)

    def place(count: int) -> list[list[Question]] | None:
        batches: list[list[Question]] = [[] for _ in range(count)]
        for question in pool:
            candidates = [
                batch for batch in batches
                if len(batch) < BATCH_SIZE and not any(conflicts(question.id, q.id, revealed) for q in batch)
            ]
            if not candidates:
                return None
            target = min(
                candidates,
                key=lambda batch: (Counter(q.category for q in batch)[question.category], len(batch)),
            )
            target.append(question)
        return batches

    # 테스트셋 v4 CP1처럼 문항이 10개뿐인데 서로 힌트가 되는 문항(D1·H1)이 있으면 묶음을 하나 늘린다.
    # v3는 늘 첫 시도에서 성공하므로 0단계와 같은 묶음이 나온다.
    count = math.ceil(len(pool) / BATCH_SIZE)
    while (batches := place(count)) is None:
        count += 1
        if count > len(pool):
            raise RuntimeError("힌트가 겹치지 않게 묶을 수 없습니다.")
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


def ask_batch(jarvis: Jarvis, cp: int, batch: list[Question], tag: str, date: str | None = None) -> list[dict]:
    date = date or session_date(cp)  # 대본 v4는 run_checkpoint가 대본 파일의 날짜를 넘긴다
    memory_text = jarvis.memory.context_for_quiz([q.question for q in batch], cp)
    prompt = quiz_prompt(batch)
    raw = ""
    for attempt in range(1, FORMAT_ATTEMPTS + 1):
        raw = jarvis.answer_quiz(date, memory_text, prompt, f"{tag} try{attempt}").content
        answers = parse_answers(raw, len(batch))
        if answers is not None:
            return [{"id": q.id, "answer": a, "format_error": False} for q, a in zip(batch, answers)]
    return [{"id": q.id, "answer": raw, "format_error": True} for q in batch]


def run_checkpoint(jarvis: Jarvis, run: Run, cp: int, method: str) -> None:
    path = run.quiz_path(cp, method)
    version = run.settings.testset_version
    batches = make_batches(questions_for(cp, version), cp, REVEALED_BY_TESTSET[version])
    state = read_json(path) if path.exists() else {"cp": cp, "method": method, "answers": [], "batches_done": 0}
    for index, batch in enumerate(batches[state["batches_done"] :], state["batches_done"]):
        tag = f"quiz {method} cp{cp:02d} b{index}"
        state["answers"] += ask_batch(jarvis, cp, batch, tag, session_date(cp, run.settings.script_version))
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
