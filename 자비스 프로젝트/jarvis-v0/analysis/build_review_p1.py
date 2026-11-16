"""0+단계 1차 실행들의 사람 검증표를 하나로 합친다 (설계 0+ v4 8절 14번 (마), 6-5절. API 호출 없음).

실행: python analysis/build_review_p1.py [--runs p1-A-r1 ...] [--out results/review_p1.csv]
  각 실행의 LLM 1차 채점 결과(judged/)에서 다음을 모은다:
    - 오답·구버전·부분정답·채점불가 전부
    - G(고른 것)·H(함정) 전부
    - 나머지 모름 중 20%, 정답 중 10% (실행·키로 고정된 무작위 = 다시 돌려도 같은 줄)
  열: run, key, id, question, criterion, answer, llm_label, llm_reason, claude_label(빈칸), human_label(빈칸)
  이미 파일이 있으면 claude_label·human_label에 적힌 값은 보존한다.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import math
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from config import Run  # noqa: E402
from judge import collect_rows  # noqa: E402
from compare_variants import DEFAULT_RUNS  # noqa: E402

ALWAYS = {"오답", "구버전", "부분정답", "채점불가"}
ALWAYS_CATEGORIES = {"고른 것", "함정"}
SAMPLE_RATES = {"모름": 0.20, "정답": 0.10}
FIELDS = ["run", "key", "id", "question", "criterion", "answer", "llm_label", "llm_reason", "claude_label", "human_label"]


def out_root() -> Path:
    return Path(os.environ.get("JARVIS_DATA_ROOT", ROOT))


def stable_order(run: str, key: str) -> str:
    return hashlib.sha256(f"{run}:{key}".encode()).hexdigest()


def select_rows(run_name: str) -> list[dict]:
    rows = collect_rows(Run.open(run_name))
    chosen = [r for r in rows if r["llm_label"] in ALWAYS or r["category"] in ALWAYS_CATEGORIES]
    picked = {r["key"] for r in chosen}
    for label, rate in SAMPLE_RATES.items():
        pool = sorted((r for r in rows if r["llm_label"] == label and r["key"] not in picked),
                      key=lambda r: stable_order(run_name, r["key"]))
        chosen += pool[: math.ceil(len(pool) * rate)]
    order = {r["key"]: i for i, r in enumerate(rows)}
    return [{"run": run_name, **r} for r in sorted(chosen, key=lambda r: order[r["key"]])]


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="0+단계 1차 사람 검증표 합치기")
    parser.add_argument("--runs", nargs="+", default=DEFAULT_RUNS)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()
    out = args.out or out_root() / "results" / "review_p1.csv"

    existing = {}
    if out.exists():
        with out.open(encoding="utf-8-sig", newline="") as file:
            existing = {(r["run"], r["key"]): r for r in csv.DictReader(file)}

    rows, missing = [], []
    for name in args.runs:
        if not (out_root() / "results" / name / "judged").exists():
            missing.append(name)
            continue
        for row in select_rows(name):
            kept = existing.get((name, row["key"]), {})
            row["claude_label"] = kept.get("claude_label", "")
            row["human_label"] = kept.get("human_label", "")
            rows.append(row)

    with out.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    by_run = {}
    for r in rows:
        by_run[r["run"]] = by_run.get(r["run"], 0) + 1
    print(f"저장: {out} ({len(rows)}행: {by_run})" + (f" · 결과 없는 실행: {missing}" if missing else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
