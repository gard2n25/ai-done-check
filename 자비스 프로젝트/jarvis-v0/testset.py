"""테스트셋을 읽어 체크포인트별 출제 문항과 그 시점의 정답을 돌려준다."""
from __future__ import annotations

from dataclasses import dataclass

from config import DATA_DIR, read_json

CHECKPOINTS = (1, 3, 5, 10)


@dataclass(frozen=True)
class Question:
    id: str
    category: str
    main_score: bool
    session: int
    question: str
    criterion: str
    outdated_answer: str | None  # E 항목이 갱신된 뒤에만 값이 있다


def questions_for(cp: int) -> list[Question]:
    """체크포인트 시점까지 나온 문항. E는 update_session ≤ CP이면 갱신 후 정답."""
    questions = []
    for item in read_json(DATA_DIR / "testset.json")["items"]:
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
            )
        )
    return questions


def grading_rules() -> list[str]:
    """채점 모델 지시에 그대로 넣는 규칙 (테스트셋 v3 6-2절)."""
    return read_json(DATA_DIR / "testset.json")["grading_rules"]


def load_script(session: int) -> dict:
    return read_json(DATA_DIR / "scripts" / f"session_{session:02d}.json")
