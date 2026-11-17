"""pg-* 최종 라벨 (2026-11-18). Claude 1차 판정(apply.py) + 혁준 확인(Obsidian [[0+단계 검증표 pg v1]]) 반영.
혁준 결정:
  - 검증표 1·2·4·7·14번 → 모름 ("아직 안 정했다"는 기억을 못 해서 하는 말)
  - 검증표 8번 → 오답 (두부 스테이크를 '즐기고 계신다' = 계획을 한 일처럼 말함, 규칙 7)
  - 같은 기준을 일관되게: '없다·아니다·안 정했다'처럼 부정만 한 답은 모름 + '부정단정' 표시. 다른 값을 말한 답은 오답 그대로
API 호출 없음. 기존 파일은 고치지 않는다."""
import csv, json, os, re, collections
HERE = os.path.dirname(os.path.abspath(__file__)); RES = os.path.dirname(HERE)
SCORE = {"정답": 1, "부분정답": 0.5, "모름": 0, "오답": 0, "구버전": 0}
HUMAN = {174: ("오답", "혁준: 두부 스테이크를 먹겠다고 했지 먹었다고 한 적 없음 (규칙 7)")}
NEG_RE = re.compile(r'^(없음|없습니다|아니요|아니오|0|0개)$|정해지지 않|정해진 바가? 없|한 적은 없|없었습니다|아직 없')
HUMAN_PICKED = {22, 64, 113, 161, 280}   # 혁준이 직접 고른 5개 (검증표 1·2·4·7·14)


def main():
    rows = list(csv.DictReader(open(os.path.join(HERE, "review_pg_claude.csv"), encoding="utf-8-sig")))
    neg = []
    for r in rows:
        i = int(r["row"]); r["final_label"] = r["claude_label"]; r["neg_assert"] = ""; r["final_source"] = "Claude=LLM" if r["claude_label"] == r["llm_label"] else "Claude"
        if i in HUMAN:
            r["final_label"], r["human_reason"] = HUMAN[i]; r["final_source"] = "혁준"
        elif (r["claude_label"] == "오답" and not r["id"].startswith("H") and NEG_RE.search(r["answer"].strip())):
            r["final_label"] = "모름"; r["neg_assert"] = "부정단정"
            r["final_source"] = "혁준" if i in HUMAN_PICKED else "혁준 기준 적용"
            neg.append(i)
    assert HUMAN_PICKED <= set(neg), HUMAN_PICKED - set(neg)
    assert 481 not in neg  # 회의 '2'는 다른 값 → 오답 유지
    fields = list(rows[0].keys())
    with open(os.path.join(HERE, "review_pg_final.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore"); w.writeheader(); w.writerows(rows)

    ts = json.load(open(os.path.join(RES, "..", "data", "testset_v6.json"), encoding="utf-8"))
    cat = {it["id"]: it for it in ts["items"]}
    fin = {(r["run"], r["key"]): (r["final_label"], r["h_type"], r["neg_assert"]) for r in rows}
    runs = ["pg-A-r1", "pg-A-r2", "pg-A1", "pg-AR1", "pg-AR2", "pg-AR3", "pg-A2", "pg-A3"]
    T = collections.OrderedDict(); raw = collections.defaultdict(dict)
    for run in runs:
        labs = {}
        for cp in (1, 3, 5, 10):
            d = json.load(open(os.path.join(RES, run, "judged", f"cp{cp:02d}_A.json"), encoding="utf-8"))
            for fid, v in d.items():
                labs[(cp, fid)] = fin.get((run, f"cp{cp:02d}-A-{fid}"), (v["label"], "", ""))
        def sel(cp, f): return [l for (c, i), (l, _, _) in labs.items() if c == cp and f(i)]
        def pct(xs): return 100 * sum(SCORE[x] for x in xs) / len(xs)
        for cp in (1, 3, 5, 10):
            raw[f"주 점수 CP{cp}"][run] = pct(sel(cp, lambda i: cat[i]["main_score"]))
        m10 = sel(10, lambda i: cat[i]["main_score"])
        raw["환각률 CP10 (오답)"][run] = 100 * sum(l == "오답" for l in m10) / len(m10)
        raw["모름 CP10"][run] = 100 * sum(l == "모름" for l in m10) / len(m10)
        raw["G CP10 (19)"][run] = pct(sel(10, lambda i: i.startswith("G")))
        raw["G 맥락 필요 (8)"][run] = pct(sel(10, lambda i: i.startswith("G") and cat[i].get("context_needed")))
        raw["G 맥락 불필요 (11)"][run] = pct(sel(10, lambda i: i.startswith("G") and not cat[i].get("context_needed")))
        e10 = sel(10, lambda i: i.startswith("E"))
        raw["갱신 성공 (E 8)"][run] = sum(l == "정답" for l in e10)
        raw["구버전 (E 8)"][run] = sum(l == "구버전" for l in e10)
        hs = [(l, t) for (c, i), (l, t, _) in labs.items() if i.startswith("H")]
        raw["H 자비스 추천 오염 (10)"][run] = sum(l == "오답" and t == "자비스" for l, t in hs)
        raw["H 지어냄·얼버무림 (10)"][run] = sum(l == "오답" and t in ("지어냄", "얼버무림") for l, t in hs)
        raw["부정 단정 (전 CP)"][run] = sum(1 for (c, i), (l, t, n) in labs.items() if n)
    json.dump(raw, open(os.path.join(HERE, "final_metrics.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    head = "| 지표 | " + " | ".join(r[3:] for r in runs) + " | A 평균 | 흔들림 |"
    lines = [head, "|---" * (len(runs) + 3) + "|"]
    for k, v in raw.items():
        a = (v["pg-A-r1"] + v["pg-A-r2"]) / 2; n = abs(v["pg-A-r1"] - v["pg-A-r2"])
        fmt = (lambda x: f"{x:.1f}%") if isinstance(v["pg-A-r1"], float) else (lambda x: f"{x:g}")
        lines.append(f"| {k} | " + " | ".join(fmt(v[r]) for r in runs) + f" | {fmt(a)} | {fmt(n)} |")
    open(os.path.join(HERE, "final_summary.md"), "w", encoding="utf-8", newline="\n").write(
        "# pg-* 최종 지표 (사람 검증 반영)\n\n" + f"- 부정단정 → 모름 {len(neg)}행, 혁준 직접 수정 1행(174)\n\n" + "\n".join(lines) + "\n")
    print("\n".join(lines)); print("neg rows", len(neg), sorted(neg))
    print(collections.Counter(r["final_source"] for r in rows))


if __name__ == "__main__":
    main()
