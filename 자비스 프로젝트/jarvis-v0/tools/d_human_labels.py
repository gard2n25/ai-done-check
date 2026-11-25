"""날짜 점검(d-m1-r1~d-m2-r3) 사람 라벨을 별도 파일로 남기고, 대상 6문항 합계를 다시 센다. API 호출 없음.

지난 실행 폴더(results/d-m*)는 고치지 않는다. 사람 라벨은 results/review_d_human/labels.csv 에 쓴다.
혁준 결정 (2026-11-26, 1-1 결과 v2 7-3절): CP10 F1 "12월 1일 점심 → 김치찌개"는 부분정답.

    python tools/d_human_labels.py
"""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results" / "review_d_human" / "labels.csv"
RUNS = ["d-m1-r1", "d-m1-r2", "d-m1-r3", "d-m2-r1", "d-m2-r2", "d-m2-r3"]
TARGETS = ("F1", "F3", "F6", "G1", "G11", "G14")  # 1단계 설계 v6 2-9-1절 대상 6문항
SCORES = {"정답": 1, "부분정답": 0.5, "모름": 0, "오답": 0, "구버전": 0}
REASON = "기억 줄이 '먹었다'가 아니라 '김치찌개를 좋아한다'로 뜻이 바뀌어 적힘 (1-1 결과 v2 7-3절, 혁준 결정 2026-11-26)"
HUMAN = [("d-m1-r3", 10, "F1", "부분정답", REASON), ("d-m2-r3", 10, "F1", "부분정답", REASON)]


def judged(run: str, cp: int) -> dict:
    path = ROOT / "results" / run / "judged" / f"cp{cp:02d}_A.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    rows = []
    for run, cp, qid, human, reason in HUMAN:
        llm = judged(run, cp)[qid]["label"]
        rows.append({"run": run, "cp": cp, "item": qid, "llm_label": llm, "human_label": human, "reason": reason})
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    override = {(r["run"], r["cp"], r["item"]): r["human_label"] for r in rows}

    total_llm = total_human = 0.0
    count = 0
    for run in RUNS:
        llm_sum = human_sum = 0.0
        for cp in (1, 3, 5, 10):
            for qid, record in judged(run, cp).items():
                if qid not in TARGETS:
                    continue
                count += 1
                llm_sum += SCORES[record["label"]]
                human_sum += SCORES[override.get((run, cp, qid), record["label"])]
        print(f"{run}: LLM {llm_sum:g} → 사람 라벨 반영 {human_sum:g}")
        total_llm += llm_sum
        total_human += human_sum
    print(f"합계 ({count}번): LLM {total_llm:g} → 사람 라벨 반영 {total_human:g} / {count}")
    print(f"썼음: {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
