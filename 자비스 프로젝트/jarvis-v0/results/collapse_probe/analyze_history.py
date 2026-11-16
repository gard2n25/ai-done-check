"""메모 붕괴 분석 1: 기존 기록만 사용 (API 호출 없음). 0+단계 1차 8개 실행의 메모 다시 쓰기 80번.

실행: python results/collapse_probe/analyze_history.py
출력: results/collapse_probe/history.md, history.csv
- 길이 비율 = 새 메모 ÷ 이전 메모 (글자 수, 그리고 API가 보고한 메모 토큰 수). 세션 1은 이전 메모가 없어 비율이 없다 (72개)
- 출력 모양: 자리표시(이전 내용을 '그대로 유지' 같은 문장으로 대신함) / 그날 내용만 / 한 줄 / 정상
"""
import csv
import json
import re
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).resolve().parent
RUNS = ["p1-A-r1", "p1-A-r2", "p1-A1", "p1-AR1", "p1-AR2", "p1-AR3", "p1-A2", "p1-A3"]
COLLAPSES = {("p1-A-r2", 7), ("p1-AR1", 7), ("p1-A2", 4), ("p1-A2", 7), ("p1-AR3", 10), ("p1-A3", 10)}
PLACEHOLDER = re.compile(r"기존 메모|그대로 유지|여전히 유효|등은 .*유지")


def lines_of(text: str) -> list[str]:
    return [l.strip() for l in text.splitlines() if l.strip()]


def shape(old: str, new: str) -> str:
    new_lines = lines_of(new)
    if len(new_lines) <= 1:
        return "한 줄"
    if any(PLACEHOLDER.search(l) for l in new_lines):
        return "자리표시"
    old_lines = set(lines_of(old))
    kept = sum(1 for l in new_lines if l in old_lines)
    if old and kept == 0 and len(new) < 0.5 * len(old):
        return "그날 내용만"
    return "정상"


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    rows = []
    for run in RUNS:
        variant = json.loads((ROOT / f"results/{run}/config.json").read_text(encoding="utf-8"))["settings"]["memo_variant"]
        calls = {}
        for raw in (ROOT / f"logs/{run}/api_calls.jsonl").read_text(encoding="utf-8").splitlines():
            r = json.loads(raw)
            m = re.fullmatch(rf"memo {re.escape(variant)} s(\d\d)", r["tag"])
            if m and r["status"] == 200:
                calls.setdefault(int(m.group(1)), []).append(r)
        for s in range(1, 11):
            final = calls[s][-1]
            usage = final["response"]["usage"]
            prompt = final["request"]["messages"][1]["content"]
            old = prompt.split("[기존 메모]\n", 1)[1].split("\n\n[오늘 대화]", 1)[0]
            old = "" if old == "(아직 없음)" else old
            new = final["response"]["choices"][0]["message"]["content"].strip()
            snap = json.loads((ROOT / f"memory/{run}/a_history/session_{s:02d}.json").read_text(encoding="utf-8"))
            prev = json.loads((ROOT / f"memory/{run}/a_history/session_{s - 1:02d}.json").read_text(encoding="utf-8")) if s > 1 else None
            assert snap["note"] == new, (run, s)
            today_turns = len(json.loads((ROOT / f"results/{run}/conversations/A/session_{s:02d}.json").read_text(encoding="utf-8"))["turns"])
            rows.append({
                "run": run, "variant": variant, "session": s, "today_turns": today_turns,
                "input_tokens": usage["prompt_tokens"], "output_tokens": usage["completion_tokens"],
                "reasoning_tokens": (usage.get("completion_tokens_details") or {}).get("reasoning_tokens"),
                "attempts": len(calls[s]), "old_chars": len(old), "new_chars": len(new),
                "old_lines": len(lines_of(old)), "new_lines": len(lines_of(new)),
                "char_ratio": round(len(new) / len(old), 3) if old else "",
                "token_ratio": round(snap["tokens"] / prev["tokens"], 3) if prev else "",
                "shape": shape(old, new) if old else "첫 메모",
                "collapse": (run, s) in COLLAPSES,
            })

    with (OUT / "history.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

    def table(header, body):
        return ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)] + ["| " + " | ".join(map(str, r)) + " |" for r in body]

    out = ["# 메모 붕괴 분석 1 — 기존 기록 (API 없음)", "", "생성: `python results/collapse_probe/analyze_history.py`", "",
           "## 붕괴 6건 (세션 기준)", ""]
    col = [r for r in rows if r["collapse"]]
    out += table(["실행", "세션", "그날 턴", "입력 토큰", "출력 토큰", "추론 토큰", "이전 → 새 글자", "글자 비율", "토큰 비율", "모양"],
                 [[r["run"], r["session"], r["today_turns"], r["input_tokens"], r["output_tokens"], r["reasoning_tokens"],
                   f"{r['old_chars']} → {r['new_chars']}", r["char_ratio"], r["token_ratio"], r["shape"]] for r in col])
    normal = [r for r in rows if not r["collapse"] and r["char_ratio"] != ""]
    out += ["", "## 정상과 비교 (세션 2~10)", ""]
    for key, name in (("today_turns", "그날 턴"), ("input_tokens", "입력 토큰"), ("reasoning_tokens", "추론 토큰"), ("output_tokens", "출력 토큰")):
        a = [r[key] for r in col]; b = [r[key] for r in normal]
        out.append(f"- {name}: 붕괴 평균 {statistics.mean(a):.0f} (범위 {min(a)}~{max(a)}) / 정상 평균 {statistics.mean(b):.0f} (범위 {min(b)}~{max(b)})")
    out += ["", "## 새 메모 길이 ÷ 이전 메모 길이 (세션 2~10, 72번. 세션 1은 이전 메모가 없음)", ""]
    bins = [(0, 0.25), (0.25, 0.5), (0.5, 0.6), (0.6, 0.7), (0.7, 0.8), (0.8, 0.9), (0.9, 1.0), (1.0, 1.1), (1.1, 1.3), (1.3, 10)]
    ratios = [r for r in rows if r["char_ratio"] != ""]
    body = []
    for lo, hi in bins:
        inside = [r for r in ratios if lo <= r["char_ratio"] < hi]
        body.append([f"{lo:.2f} ~ {hi:.2f}" if hi < 10 else f"{lo:.2f} 이상", len(inside),
                     sum(r["collapse"] for r in inside),
                     ", ".join(f"{r['run']} s{r['session']:02d}({r['char_ratio']})" for r in inside if r["char_ratio"] < 0.9)])
    out += table(["글자 비율", "개수", "그중 붕괴", "0.9 미만인 경우"], body)
    out += ["", f"- 글자 비율 중앙값 {statistics.median(r['char_ratio'] for r in ratios):.3f}, "
                f"정상만 최소 {min(r['char_ratio'] for r in normal)}, 붕괴 최대 {max(r['char_ratio'] for r in col)}",
            f"- 줄 수 기준: 정상 중 줄이 줄어든 경우 {sum(r['new_lines'] < r['old_lines'] for r in normal)}번 / {len(normal)}번"]
    out += ["", "## 실행별 세션 순서 (글자 비율, * = 붕괴)", ""]
    out += table(["실행", *[f"s{s:02d}" for s in range(2, 11)]],
                 [[run, *[f"{r['char_ratio']}{'*' if r['collapse'] else ''}" for r in rows if r["run"] == run and r["session"] > 1]] for run in RUNS])
    (OUT / "history.md").write_text("\n".join(out) + "\n", encoding="utf-8", newline="\n")
    print("\n".join(out))


main()
