"""0+단계 최종 라벨 (2026-11-18): pg-* 8개 + p2-* 5개 = 13개 실행.
- pg-*: results/review_pg_claude/review_pg_final.csv (1차 사람 검증 완료)
- p2-*: review_p2_claude.csv (Claude) + 혁준 확인([[0+단계 검증표 p2 v1]])
혁준 결정 (2차): 21번(민지 선물 "아직 정해지지 않았어요") → 부분정답. "안 정해진 건 사실이지만 핵심(기억에 남을 선물)이 빠짐"
같은 유형(사실인 '아직 안 정함' + 핵심 빠짐)을 일관되게 적용: G9·G19의 '아직 안 정함' 답 → 부분정답
부정 단정 표시는 두 회차 모두 같은 정규식으로 다시 센다 (라벨은 바뀌지 않음).
API 호출 없음. 기존 파일은 고치지 않는다."""
import csv, json, os, re, collections, statistics
HERE = os.path.dirname(os.path.abspath(__file__)); RES = os.path.dirname(HERE)
SCORE = {"정답": 1, "부분정답": 0.5, "모름": 0, "오답": 0, "구버전": 0}
NEG_RE = re.compile(r'^(없음|없습니다|아니요|아니오|0|0개|없었음)$|정해지지 않|정해진 바가? 없|정해진 적 없|아직 정하지 않|한 적은 없|없었습니다|없었다|아직 없|물어보지 않았')
TRUE_UNDECIDED = {  # (회차, 행): 사실인 '아직 안 정함' + 핵심 빠짐 → 부분정답
    ("p2", 314): "혁준(21번): 안 정해진 건 사실이지만 '기억에 남을 선물'이 빠짐",
    ("p2", 200): "21번과 같은 유형: 게임이 아직 안 정해진 건 사실이지만 '팀 퀴즈·스피드 토크'가 빠짐",
    ("p2", 335): "21번과 같은 유형",
    ("pg", 489): "21번과 같은 유형 (1차 행)",
}


def load():
    pg = list(csv.DictReader(open(os.path.join(RES, "review_pg_claude", "review_pg_final.csv"), encoding="utf-8-sig")))
    p2 = list(csv.DictReader(open(os.path.join(HERE, "review_p2_claude.csv"), encoding="utf-8-sig")))
    out = []
    for tag, rows, col in (("pg", pg, "final_label"), ("p2", p2, "claude_label")):
        for r in rows:
            i = int(r["row"]); lab = r[col]; why = ""
            if (tag, i) in TRUE_UNDECIDED:
                lab, why = "부분정답", TRUE_UNDECIDED[(tag, i)]
            neg = "부정단정" if (not r["id"].startswith("H") and lab in ("오답", "모름") and NEG_RE.search(r["answer"].strip())) else ""
            if neg and lab == "오답":
                lab = "모름"
            out.append({"set": tag, "row": i, "run": r["run"], "key": r["key"], "id": r["id"], "answer": r["answer"],
                        "llm_label": r["llm_label"], "final_label": lab, "neg": neg, "h_type": r.get("h_type", ""), "note": why})
    return out


def main():
    rows = load()
    with open(os.path.join(HERE, "final_all.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
    ts = json.load(open(os.path.join(RES, "..", "data", "testset_v6.json"), encoding="utf-8"))
    cat = {it["id"]: it for it in ts["items"]}
    fin = {(r["run"], r["key"]): r for r in rows}
    runs = {"A": ["pg-A-r1", "pg-A-r2", "p2-A-r3"], "A1": ["pg-A1"], "A-R1": ["pg-AR1"], "A-R2": ["pg-AR2"],
            "A-R3": ["pg-AR3"], "A2": ["pg-A2", "p2-A2-r2", "p2-A2-r3"], "A3": ["pg-A3", "p2-A3-r2", "p2-A3-r3"]}
    M = collections.defaultdict(dict)
    for runs_ in runs.values():
        for run in runs_:
            labs = {}
            for cp in (1, 3, 5, 10):
                d = json.load(open(os.path.join(RES, run, "judged", f"cp{cp:02d}_A.json"), encoding="utf-8"))
                for fid, v in d.items():
                    r = fin.get((run, f"cp{cp:02d}-A-{fid}"))
                    labs[(cp, fid)] = (r["final_label"], r["h_type"], r["neg"]) if r else (v["label"], "", "")
            sel = lambda cp, f: [l for (c, i), (l, _, _) in labs.items() if c == cp and f(i)]
            pct = lambda xs: 100 * sum(SCORE[x] for x in xs) / len(xs)
            for cp in (3, 5, 10):
                M[f"주 점수 CP{cp}"][run] = pct(sel(cp, lambda i: cat[i]["main_score"]))
            m10 = sel(10, lambda i: cat[i]["main_score"])
            M["환각률 CP10"][run] = 100 * sum(l == "오답" for l in m10) / len(m10)
            M["G CP10 (19)"][run] = pct(sel(10, lambda i: i.startswith("G")))
            M["G 맥락 필요 (8)"][run] = pct(sel(10, lambda i: i.startswith("G") and cat[i].get("context_needed")))
            M["G 맥락 불필요 (11)"][run] = pct(sel(10, lambda i: i.startswith("G") and not cat[i].get("context_needed")))
            e10 = sel(10, lambda i: i.startswith("E"))
            M["갱신 성공 (E 8)"][run] = sum(l == "정답" for l in e10)
            M["옛 값으로 답함 (E 8)"][run] = sum(l == "구버전" for l in e10)
            hs = [(l, t) for (c, i), (l, t, _) in labs.items() if i.startswith("H")]
            M["H 자비스 추천 오염 (10)"][run] = sum(l == "오답" and t == "자비스" for l, t in hs)
            M["H 지어냄·얼버무림 (10)"][run] = sum(l == "오답" and t in ("지어냄", "얼버무림") for l, t in hs)
            M["부정 단정 (전 CP)"][run] = sum(1 for (c, i), (l, t, n) in labs.items() if n)
    json.dump(M, open(os.path.join(HERE, "final_metrics.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    lower_better = {"환각률 CP10", "옛 값으로 답함 (E 8)", "H 자비스 추천 오염 (10)", "H 지어냄·얼버무림 (10)"}
    fmt = lambda k, x: f"{x:.1f}"
    L = ["| 지표 | A 평균 (최소~최대) | A2 평균 (최소~최대) | A2 판정 | A3 평균 (최소~최대) | A3 판정 | A1 | A-R1 | A-R2 | A-R3 |", "|---" * 11 + "|"]
    for k, v in M.items():
        a = [v[r] for r in runs["A"]]; am = statistics.mean(a)
        cells = [f"{fmt(k, am)} ({fmt(k, min(a))}~{fmt(k, max(a))})"]
        for m in ("A2", "A3"):
            xs = [v[r] for r in runs[m]]
            better = [(x < am) if k in lower_better else (x > am) for x in xs]
            judge = "(참고)" if k.startswith("부정 단정") else None
            judge = judge or ( "✅ 3번 모두 나음" if all(better) else ("❌ 3번 모두 못함" if not any(better) else f"섞임 {sum(better)}/3"))
            cells += [f"{fmt(k, statistics.mean(xs))} ({fmt(k, min(xs))}~{fmt(k, max(xs))})", judge]
        cells += [fmt(k, v[runs[m][0]]) for m in ("A1", "A-R1", "A-R2", "A-R3")]
        L.append(f"| {k} | " + " | ".join(cells) + " |")
    open(os.path.join(HERE, "final_summary.md"), "w", encoding="utf-8", newline="\n").write(
        "# 0+단계 최종 지표 (13개 실행, 사람 검증 반영)\n\n- 판정: A 3번 평균과 비교. 낮을수록 좋은 지표는 낮으면 나음\n\n" + "\n".join(L) + "\n")
    print("\n".join(L))
    # 가설 H11~H15
    v = M
    print("H11", [v["주 점수 CP10"][r] for r in runs["A3"]], statistics.mean(v["주 점수 CP10"][r] for r in runs["A"]))
    print("H12", [v["주 점수 CP10"][r] for r in runs["A2"]])
    print("H13", [v["H 자비스 추천 오염 (10)"][r] for r in runs["A3"]])
    print("H14 A3", [v["옛 값으로 답함 (E 8)"][r] for r in runs["A3"]], "A2", [v["옛 값으로 답함 (E 8)"][r] for r in runs["A2"]])
    print("H15 A2", [v["G 맥락 필요 (8)"][r] for r in runs["A2"]], "A3", [v["G 맥락 필요 (8)"][r] for r in runs["A3"]])
    print("changed vs llm", collections.Counter(r["set"] for r in rows if r["final_label"] != r["llm_label"]))
    print("neg", collections.Counter(r["set"] for r in rows if r["neg"]))


if __name__ == "__main__":
    main()
