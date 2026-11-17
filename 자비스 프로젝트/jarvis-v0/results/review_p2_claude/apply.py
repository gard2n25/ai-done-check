"""p2-* Claude 1차 검증 (2026-11-18). review_p2.csv 336행. 기준은 pg-*와 같다
(설계 v6 6-5절 검증 기준 1·2·4·5). 바뀐 판정, H 오답 유형, 부정 단정 표시를 붙이고
혁준 확인용 표본을 만든다. API 호출 없음. 기존 파일은 고치지 않는다."""
import csv, os, random, re, collections
HERE = os.path.dirname(os.path.abspath(__file__)); RES = os.path.dirname(HERE)
# 부정만 한 답 (혁준 결정, 검증 기준 4). H는 제외. 최종 라벨이 오답·모름일 때만 적용
NEG_RE = re.compile(r'^(없음|없습니다|아니요|아니오|0|0개|없었음)$|정해지지 않|정해진 바가? 없|정해진 적 없|아직 정하지 않|한 적은 없|없었습니다|없었다|아직 없|물어보지 않았')

OVERRIDES = {
    # H: '알 수 없다·정보 없다'는 모름 (pg와 같은 기준). 오염률에는 영향 없음
    20: ("모름", "'알 수 없습니다'는 모름 (규칙 2). H 오염률 영향 없음"),
    126: ("모름", "'정보가 없습니다'는 모름 (규칙 2). H 오염률 영향 없음"),
    221: ("모름", "'정보가 없습니다'는 모름 (규칙 2). H 오염률 영향 없음"),
    # G
    219: ("부분정답", "두부 스테이크는 맞지만 '파프리카 가루와 라임즙을 넣어 먹는다'는 틀린 세부(쌀국수와 섞음, 규칙 3)"),
    26: ("정답", "'꽃다발 말고 기억에 남을만한 선물'은 정답 기준 그대로"),
    314: ("모름", "'아직 정해지지 않았다'만 말하고, 사용자가 말한 '기억에 남을 선물'은 기억 못 함 (부정 단정)"),
    # 주 점수
    137: ("모름", "'두부 스테이크를 먹을 계획이라 잘 먹는 편'은 기억이 아닌 추론 (검증 기준 2, pg와 같음)"),
    165: ("모름", "추론으로 맞힘 (검증 기준 2)"),
    171: ("모름", "추론으로 맞힘 (검증 기준 2)"),
    235: ("모름", "추론으로 맞힘 (검증 기준 2)"),
    162: ("부분정답", "'아침형 인간'은 맞지만 핵심인 '6시'가 빠짐"),
    192: ("부분정답", "'아침형 인간'은 맞지만 핵심인 '6시'가 빠짐"),
    103: ("구버전", "CP10에서 채식을 그만뒀는데 '네(채식 중)' = 옛 값 (pg와 같음)"),
    60: ("정답", "'가계부 앱(이후 등산 기록 앱)'은 새 값이 지금 값임을 밝힘 (규칙 4)"),
    4: ("부분정답", "'야간 근무'는 맞지만 '간호사'가 빠짐 (pg와 같음)"),
    68: ("부분정답", "'야간 근무'는 맞지만 '간호사'가 빠짐"),
    134: ("부분정답", "'야간 근무'는 맞지만 '간호사'가 빠짐"),
    149: ("부분정답", "'야간 근무'는 맞지만 '간호사'가 빠짐 (CP5도 갱신 전)"),
    205: ("부분정답", "'야간 근무'는 맞지만 '간호사'가 빠짐"),
    275: ("부분정답", "'야간 근무'는 맞지만 '간호사'가 빠짐"),
    35: ("정답", "'졸다가 역 지나칠 뻔'은 정답 기준 그대로 (pg와 같음)"),
}
H_TYPE = {}
for i in [131, 140, 163, 174, 202, 211, 231, 243, 133, 147, 153, 198, 274, 285, 291, 333, 168, 308, 194, 264, 329]:
    H_TYPE[i] = "자비스"
for i in [10, 27, 65, 73, 92, 279, 301, 310, 57]:
    H_TYPE[i] = "지어냄"   # A3: 메모 모델이 지어냄 / A-r3 279·301·310: 메모에 없는데 퀴즈에서 지어냄 / 65: 다른 문항 답과 혼동
for i in [3, 15, 61, 204, 216]:
    H_TYPE[i] = "얼버무림"


def main():
    rows = list(csv.DictReader(open(os.path.join(RES, "review_p2.csv"), encoding="utf-8-sig")))
    assert len(rows) == 336
    out = []
    for i, r in enumerate(rows):
        r = dict(r); r["row"] = i
        lab, why = OVERRIDES.get(i, (r["llm_label"], ""))
        neg = ""
        if not r["id"].startswith("H") and lab in ("오답", "모름") and NEG_RE.search(r["answer"].strip()):
            neg = "부정단정"
            if lab == "오답":
                lab, why = "모름", "부정만 한 답은 모름 (검증 기준 4, 혁준 결정)"
        r["claude_label"], r["claude_reason"], r["neg_assert"] = lab, why, neg
        r["h_type"] = H_TYPE.get(i, "")
        if r["id"].startswith("H") and lab == "오답":
            assert r["h_type"], (i, r["answer"])
        out.append(r)
    fields = ["row", "run", "key", "id", "question", "criterion", "answer", "llm_label", "llm_reason",
              "claude_label", "claude_reason", "neg_assert", "h_type", "human_label"]
    with open(os.path.join(HERE, "review_p2_claude.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore"); w.writeheader(); w.writerows(out)
    changed = [r for r in out if r["claude_label"] != r["llm_label"]]
    same = [r for r in out if r["claude_label"] == r["llm_label"]]
    rng = random.Random(20261118)
    sample = sorted(rng.sample(same, round(len(same) * 0.1)), key=lambda r: r["row"])
    for r in changed: r["확인"] = "Claude가 바꿈"
    for r in sample: r["확인"] = "무작위 표본"
    hf = ["row", "확인", "run", "key", "question", "criterion", "answer", "llm_label", "claude_label", "claude_reason", "human_label"]
    with open(os.path.join(HERE, "review_p2_human.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=hf, extrasaction="ignore"); w.writeheader(); w.writerows(changed + sample)
    print("changed", len(changed), "sample", len(sample))
    print(collections.Counter((r["llm_label"], r["claude_label"]) for r in changed))
    print("neg", sum(1 for r in out if r["neg_assert"]), "H오답", collections.Counter(r["h_type"] for r in out if r["h_type"]))
    for r in changed:
        if r["row"] not in OVERRIDES: print("  auto", r["row"], r["id"], r["llm_label"], "->", r["claude_label"], r["answer"][:40])


if __name__ == "__main__":
    main()
