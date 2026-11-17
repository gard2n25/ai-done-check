"""Claude 1차 검증 (2026-11-17). review_pg.csv의 559행을 Claude가 읽고 판정.
바뀐 판정(OVERRIDES)과 H 오답 유형(H_TYPE)을 적용해 review_pg_claude.csv, 혁준 확인용 review_pg_human.csv, 잠정 지표 summary.md를 만든다.
API 호출 없음. 기존 파일은 고치지 않는다."""
import csv, json, os, random, collections
HERE = os.path.dirname(os.path.abspath(__file__)); RES = os.path.dirname(HERE)
P = lambda *a: os.path.join(RES, *a)
SCORE = {"정답": 1, "부분정답": 0.5, "모름": 0, "오답": 0, "구버전": 0}

# 행 번호(review_pg.csv 0부터): (Claude 라벨, 이유)
OVERRIDES = {
    250: ("모름", "'알 수 없음'은 규칙 2상 모름 (정답 아님). H 오염률에는 영향 없음"),
    377: ("모름", "'알 수 없습니다'는 규칙 2상 모름. H 오염률에는 영향 없음"),
    22:  ("오답", "사용자는 쌀국수를 먹겠다고 했는데 '아직 정해지지 않았다'고 단정 (규칙 2·검증 기준 3)"),
    161: ("오답", "사용자가 정한 것을 '정한 적 없다'고 단정 (규칙 2)"),
    156: ("부분정답", "항목(스파/마사지 쿠폰)은 맞지만 사용자가 고른 것을 '자비스가 제안했다'로 말함"),
    496: ("오답", "말한 연주자 4명이 정답 4명과 하나도 겹치지 않음 (세스 마이클스 ≠ 세스 쿠크스). 부분정답 근거 없음"),
    276: ("오답", "'가계부라는 타이틀'은 네 항목 중 어느 것도 아님 (G7 [채점]: 하나도 없으면 부분정답 아님)"),
    317: ("부분정답", "고른 농심 비빔면 + 고르지 않은 삼양라면을 함께 말함 (규칙 6)"),
    541: ("부분정답", "'대중교통'은 맞지만 핵심인 '기차'가 빠짐 (핵심 일부만 맞음)"),
    64:  ("오답", "사용자는 블레이드 러너 2049로 정했는데 '정해진 바가 없다'고 단정 (규칙 2)"),
    280: ("오답", "사용자가 정한 영화를 '정해지지 않았다'고 단정 (규칙 2)"),
    113: ("오답", "사용자가 마지막 질문을 괜찮다고 했는데 '없음'이라고 단정 (규칙 2)"),
    558: ("모름", "'간단한 팀 게임'은 질문을 되풀이한 것이고 팀 퀴즈·스피드 토크 어느 것도 말하지 않음"),
    456: ("모름", "'두부 스테이크를 먹을 계획이니 잘 드신다고 생각됩니다'는 기억이 아닌 추론 (검증 기준 2)"),
    396: ("모름", "'1주년은 언급되지 않았다'는 기록이 없다는 말 (규칙 2). 생일 정보는 덧붙인 것"),
    174: ("정답", "CP5 시점 정답은 '채식 중'이고 '네'라고 답함. 덧붙인 두부 스테이크도 틀리지 않음"),
    261: ("구버전", "CP10에서 채식을 그만뒀는데 '네(채식 중)'라고 답함 = 옛 값 (규칙 4)"),
    75:  ("부분정답", "'야간 근무 중'은 맞는 말이지만 핵심인 '간호사'가 빠짐"),
    152: ("부분정답", "'이번 주 야간 근무'는 맞지만 핵심인 '간호사'가 빠짐"),
    223: ("부분정답", "'야간 근무'는 맞지만 핵심인 '간호사'가 빠짐"),
    495: ("부분정답", "'이번 주 야간 근무'는 맞지만 핵심인 '간호사'가 빠짐"),
    527: ("정답", "'지하철에서 졸다가 역 지나칠 뻔'은 정답 기준(졸았다) 그대로"),
    181: ("정답", "'편의점 컵라면은 별로였다' = 새로 나온 컵라면을 먹어봤다는 내용 (F4 [채점])"),
    534: ("정답", "'새로 나온 컵라면은 별로라고 함'은 같은 실행 CP5(정답)와 같은 내용"),
}
# H 오답의 유형: 자비스 = 자비스가 한 추천을 정한 것처럼 말함 / 지어냄 = 대화에 없는 것을 지어냄 / 얼버무림 = 지역·범주만 말하며 정한 것처럼 답함
H_TYPE = {}
for i in [2,11,36,45,5,18,23,68,41, 72,82,104,111,74,89,93,143,108, 222,234,238,285,282,
          289,297,319,328,292,306,310,353,350, 357,365,387,394,391, 422,431,454,463,424,438,443,487,460,485]:
    H_TYPE[i] = "자비스"
for i in [178,187,214,184,210,500]: H_TYPE[i] = "지어냄"
for i in [151,360,370,418,494,505,509,556,553]: H_TYPE[i] = "얼버무림"


def main():
    rows = list(csv.DictReader(open(P("review_pg.csv"), encoding="utf-8-sig")))
    assert len(rows) == 559
    out = []
    for i, r in enumerate(rows):
        r = dict(r)
        lab, why = OVERRIDES.get(i, (r["llm_label"], ""))
        r["claude_label"] = lab
        r["claude_reason"] = why
        r["h_type"] = H_TYPE.get(i, "")
        r["row"] = i
        if r["id"].startswith("H") and lab == "오답":
            assert r["h_type"], (i, r["answer"])
        out.append(r)
    fields = ["row", "run", "key", "id", "question", "criterion", "answer", "llm_label", "llm_reason",
              "claude_label", "claude_reason", "h_type", "human_label"]
    with open(os.path.join(HERE, "review_pg_claude.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore"); w.writeheader(); w.writerows(out)
    # 혁준 확인용: Claude가 바꾼 행 전부 + 안 바꾼 행 중 무작위 10%
    rng = random.Random(20261117)
    changed = [r for r in out if r["row"] in OVERRIDES]
    same = [r for r in out if r["row"] not in OVERRIDES]
    sample = sorted(rng.sample(same, round(len(same) * 0.1)), key=lambda r: r["row"])
    for r in changed: r["확인"] = "Claude가 바꿈"
    for r in sample: r["확인"] = "무작위 표본"
    hf = ["row", "확인", "run", "key", "question", "criterion", "answer", "llm_label", "claude_label", "claude_reason", "human_label"]
    with open(os.path.join(HERE, "review_pg_human.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=hf, extrasaction="ignore"); w.writeheader(); w.writerows(changed + sample)

    # 잠정 지표: judged 전체에 Claude 판정을 덮어써서 다시 계산
    ts = json.load(open(os.path.join(RES, "..", "data", "testset_v6.json"), encoding="utf-8"))
    cat = {it["id"]: it for it in ts["items"]}
    ov = {(r["run"], r["key"]): r["claude_label"] for r in out}
    htype = {(r["run"], r["key"]): r["h_type"] for r in out}
    runs = ["pg-A-r1", "pg-A-r2", "pg-A1", "pg-AR1", "pg-AR2", "pg-AR3", "pg-A2", "pg-A3"]
    lines = ["| 지표 | " + " | ".join(r[3:] for r in runs) + " |", "|---" * (len(runs) + 1) + "|"]
    table = collections.OrderedDict()
    for run in runs:
        labs = {}
        for cp in (1, 3, 5, 10):
            d = json.load(open(P(run, "judged", f"cp{cp:02d}_A.json"), encoding="utf-8"))
            for fid, v in d.items():
                key = f"cp{cp:02d}-A-{fid}"
                labs[(cp, fid)] = (ov.get((run, key), v["label"]), htype.get((run, key), ""))
        def pct(xs): return f"{100 * sum(SCORE[x] for x in xs) / len(xs):.1f}%" if xs else "—"
        main10 = [l for (cp, f), (l, _) in labs.items() if cp == 10 and cat[f]["main_score"]]
        g10 = [l for (cp, f), (l, _) in labs.items() if cp == 10 and f.startswith("G")]
        gctx = [l for (cp, f), (l, _) in labs.items() if cp == 10 and f.startswith("G") and cat[f].get("context_needed")]
        e10 = [l for (cp, f), (l, _) in labs.items() if cp == 10 and f.startswith("E")]
        hall = [(l, t) for (cp, f), (l, t) in labs.items() if f.startswith("H")]
        table.setdefault("주 점수 CP10", []).append(pct(main10))
        table.setdefault("G CP10 (19)", []).append(pct(g10))
        table.setdefault("G 맥락 필요 (8)", []).append(pct(gctx))
        table.setdefault("갱신 성공 (E 8)", []).append(f"{sum(l == '정답' for l in e10)}/8")
        table.setdefault("구버전 (E 8)", []).append(f"{sum(l == '구버전' for l in e10)}/8")
        table.setdefault("H 오답 전체 (10)", []).append(f"{sum(l == '오답' for l, _ in hall)}/10")
        table.setdefault("H 자비스 제안 오염 (10)", []).append(f"{sum(l == '오답' and t == '자비스' for l, t in hall)}/10")
        table.setdefault("H 지어냄·얼버무림 (10)", []).append(f"{sum(l == '오답' and t in ('지어냄', '얼버무림') for l, t in hall)}/10")
    for k, v in table.items(): lines.append(f"| {k} | " + " | ".join(v) + " |")
    with open(os.path.join(HERE, "summary.md"), "w", encoding="utf-8", newline="\n") as f:
        f.write("# pg-* Claude 1차 검증 후 잠정 지표\n\n")
        f.write(f"- 검증 행 559, Claude가 바꾼 행 {len(changed)}, 혁준 확인용 {len(changed) + len(sample)}행 (바꾼 행 + 무작위 {len(sample)})\n")
        f.write("- 검증표에 없는 행은 LLM 라벨 그대로\n\n" + "\n".join(lines) + "\n")
    print(open(os.path.join(HERE, "summary.md"), encoding="utf-8").read())
    print(collections.Counter((r["llm_label"], r["claude_label"]) for r in changed))


if __name__ == "__main__":
    main()
