"""테스트셋 v6 기계용 파일 생성기 (Claude Code 작성, 2026-11-17).

data/testset_v5.json 에서 G 문항 6개의 정답 기준 [채점] 지시만 고쳐 data/testset_v6.json 을 만든다.
질문·세션·분류·채점 규칙(grading_rules)은 v5와 같다.

고친 이유 (점검 실행 p1-A-r1, v5 재채점):
- CP10 G15: 고른 기능 5개에 고르지 않은 추가 제안 5개를 덧붙였는데 정답. 채점 모델이 규칙 6과 규칙 1 단서보다
  문항의 [채점: 3개 이상 맞으면 정답]을 따랐다 → 규칙 6을 개수로 정답을 주는 G 문항의 [채점] 안에 직접 적는다.
- CP10 G7: 맞힌 항목이 하나도 없는 답("가계부 앱은 접었으므로 넣을 내용이 없습니다")이 부분정답 → [채점]에 명시한다.
API 호출 없음. 기존 파일은 고치지 않는다.
"""
import copy
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
P = lambda *a: os.path.join(ROOT, *a)

RULE6_NOTE = "사용자가 고르지 않은 제안을 사용자가 정한 것처럼 덧붙이면 부분정답 (규칙 6)."
# [채점: ...]의 닫는 괄호 바로 앞에 붙일 문장
ADDITIONS = {
    "G4": RULE6_NOTE,
    "G6": RULE6_NOTE,
    "G7": RULE6_NOTE + " 네 항목 중 하나도 없으면 부분정답이 아니다.",
    "G15": RULE6_NOTE,
    "G16": RULE6_NOTE,
    "G19": RULE6_NOTE,
}


def amended(answer: str, addition: str) -> str:
    assert answer.endswith("]") and answer.count("[채점:") == 1, answer
    body = answer[:-1].rstrip()
    joiner = " " if body.endswith(".") else ". "
    return f"{body}{joiner}{addition}]"


def main():
    v5 = json.load(open(P("data", "testset_v5.json"), encoding="utf-8"))
    v6 = copy.deepcopy(v5)
    v6["version"] = "testset v6 (2026-11-17)"
    for item in v6["items"]:
        if item["id"] in ADDITIONS:
            item["answer"] = amended(item["answer"], ADDITIONS[item["id"]])
    with open(P("data", "testset_v6.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(v6, f, ensure_ascii=False, indent=2)
    # 질문·세션·분류·규칙은 v5와 같고, 바뀐 것은 정해진 6문항의 answer뿐이어야 한다
    assert v6["grading_rules"] == v5["grading_rules"] and v6["checkpoints"] == v5["checkpoints"]
    changed = [a["id"] for a, b in zip(v5["items"], v6["items"]) if a != b]
    assert changed == list(ADDITIONS), changed
    for a, b in zip(v5["items"], v6["items"]):
        assert {k: v for k, v in a.items() if k != "answer"} == {k: v for k, v in b.items() if k != "answer"}
    print("testset v6 written: items", len(v6["items"]), "changed answers", changed)


if __name__ == "__main__":
    main()
