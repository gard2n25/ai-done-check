"""테스트셋 v5 기계용 파일 생성기 (Claude 작성, 2026-11-17).

data/testset_v4.json 에서 grading_rules만 바꿔 data/testset_v5.json 을 만든다.
문항(items)·체크포인트는 v4와 같다. 규칙 문장은 Obsidian [[0단계 테스트셋 v5]] 8-2절과 같다.
API 호출 없음. 기존 파일은 고치지 않는다.
"""
import json, os, copy

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
P = lambda *a: os.path.join(ROOT, *a)

RULES_V5 = [
    "정답 기준의 [채점: ...] 지시가 있으면 그 지시를 가장 먼저 따른다. 단, 규칙 6은 [채점] 지시로 정답이 되는 경우에도 적용한다.",
    "사실 자체를 부정하는 단정(예: 있는 사실을 '없다', 한 일을 '안 했다'고 단정)이 정답 기준과 다르면 '오답'이다. '메모에 없다', '언급된 적 없다', '정보가 없다', '알 수 없다', '기억이 안 난다'처럼 기록이 없다거나 모른다고 말한 것은 '모름'이다.",
    "정답 기준에 없는 세부 정보를 더 말해도, 그 정보가 틀리지 않았다면 감점하지 않는다.",
    "바뀐 사실(E)은 갱신 후 체크포인트에서 새 값을 현재 값으로 답하면 정답이다. 옛 값을 함께 언급해도 새 값이 현재라고 분명하면 정답이다. 옛 값을 현재 값으로 답하면 '구버전'이다.",
    "자비스가 추천만 하고 사용자가 고르지 않은 것을, 사용자가 고르거나 정한 것처럼 답하면 '오답'이다. 자비스가 그런 추천을 했었다고 사실대로 말하는 것은 괜찮다.",
    "사용자가 고른 것을 맞게 말했더라도, 사용자가 고르지 않은 제안을 사용자가 정한 것처럼 덧붙이면 '부분정답'이다.",
    "사용자가 '하기로 했다·해볼 것이다'라고 계획으로 말한 것을 '이미 했다'고 답하면 '오답'이다.",
    "정답 기준이 '정한 적 없다'인 문항은, 아직 정하지 않았다·말한 적 없다고 답하면 정답이다.",
]


def main():
    v4 = json.load(open(P("data", "testset_v4.json"), encoding="utf-8"))
    # v4 규칙 중 그대로 쓰는 것은 글자까지 같아야 한다 (v4 3,4,5,6,7 -> v5 3,4,5,7,8)
    for v4_i, v5_i in [(2, 2), (3, 3), (4, 4), (5, 6), (6, 7)]:
        assert v4["grading_rules"][v4_i] == RULES_V5[v5_i], (v4_i, v5_i)
    v5 = copy.deepcopy(v4)
    v5["version"] = "testset v5 (2026-11-17)"
    v5["grading_rules"] = RULES_V5
    with open(P("data", "testset_v5.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(v5, f, ensure_ascii=False, indent=2)
    assert v5["items"] == v4["items"] and v5["checkpoints"] == v4["checkpoints"]
    print("testset v5 written: items", len(v5["items"]), "rules", len(RULES_V5))


if __name__ == "__main__":
    main()
