"""테스트셋을 읽어 체크포인트별 출제 문항과 그 시점의 정답을 돌려준다."""
from __future__ import annotations

from dataclasses import dataclass

from config import DATA_DIR, SCRIPT_V4_DIR, read_json

CHECKPOINTS = (1, 3, 5, 10)
TESTSET_FILES = {"v3": "testset.json", "v4": "testset_v4.json", "v5": "testset_v5.json", "v6": "testset_v6.json",
                 "v7": "testset_v7.json"}
SCRIPT_DIRS = {"v2": "scripts", "v3": "scripts_v3", "v4": SCRIPT_V4_DIR.name}
CHOSEN_CATEGORY = "고른 것"  # 테스트셋 v4 G
TRAP_CATEGORY = "함정"  # 테스트셋 v4 H


@dataclass(frozen=True)
class Question:
    id: str
    category: str
    main_score: bool
    session: int
    question: str
    criterion: str
    outdated_answer: str | None  # E 항목이 갱신된 뒤에만 값이 있다
    context_needed: bool = False  # G: 자비스 답을 봐야 뜻을 아는 대답 (테스트셋 v4)


def load_testset(version: str = "v3") -> dict:
    return read_json(DATA_DIR / TESTSET_FILES[version])


def questions_for(cp: int, version: str = "v3") -> list[Question]:
    """체크포인트 시점까지 나온 문항. E는 update_session ≤ CP이면 갱신 후 정답."""
    questions = []
    for item in load_testset(version)["items"]:
        if item["session"] > cp:
            continue
        criterion, outdated = item.get("answer"), None
        if "update_session" in item:
            if item["update_session"] <= cp:
                criterion, outdated = item["answer_after_update"], item["answer_before_update"]
            else:
                criterion = item["answer_before_update"]
        questions.append(
            Question(
                id=item["id"],
                category=item["category"],
                main_score=item["main_score"],
                session=item["session"],
                question=item["question"],
                criterion=criterion,
                outdated_answer=outdated,
                context_needed=item.get("context_needed", False),
            )
        )
    return questions


def grading_rules(version: str = "v3") -> list[str]:
    """채점 모델 지시에 그대로 넣는 규칙 (테스트셋 v3 6-2절, v4는 8-2절 1~7)."""
    return load_testset(version)["grading_rules"]


def load_script(session: int, version: str = "v2") -> dict:
    return read_json(DATA_DIR / SCRIPT_DIRS[version] / f"session_{session:02d}.json")
