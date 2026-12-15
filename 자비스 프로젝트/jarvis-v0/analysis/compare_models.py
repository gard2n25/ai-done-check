"""대형 모델 비교 시험 (2026-12-16) 비교표. API 호출 없음.

같은 대화를 재생하고 메모 AI만 바꾼 실행들(lm-*)을 칸(메모 방식 × 모델)별로 3번 평균·범위로 모은다.
판정 기준은 옵시디언 '대형 모델 비교 시험 설계 v1' 3절 (돌리기 전에 적음).
- 기준선: M2c는 lm-m2c-20b-r1~3, A2는 v4-A2-r1~3 (재생한 대화의 원래 실행, 메모 AI 20b)
- '나음' = 3번 모두 기준선 평균보다 기준선 흔들림(최대−최소) 이상 나음
- H 오답 수 = CP1·3·5·10의 H 문항 오답 (LLM 1차 라벨, 자비스 추천 오염의 대리 지표. 사람 검증 전)

    python analysis/compare_models.py --out results/compare_models.md
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import compare_variants as cv  # noqa: E402
from config import Run  # noqa: E402
from report import TRAP_CATEGORY, by_category, final_rows  # noqa: E402
from testset import CHECKPOINTS  # noqa: E402

ARMS = {
    "M2c": {"20b (기준선)": "lm-m2c-20b", "120b": "lm-m2c-120b", "Haiku 5.5": "lm-m2c-haiku", "Sonnet 5.5": "lm-m2c-sonnet"},
    "A2": {"20b (기준선)": "v4-A2", "120b": "lm-a2-120b", "Haiku 5.5": "lm-a2-haiku", "Sonnet 5.5": "lm-a2-sonnet"},
}
# (키, 이름, 비율인가, 높을수록 좋은가)
METRICS = [
    ("main_cp10", "기억 점수 CP10", True, True),
    ("g_all", "고른 것 기억 G 전체 (CP10)", True, True),
    ("g_ctx", "G 맥락 필요", True, True),
    ("g_plain", "G 맥락 불필요", True, True),
    ("h_wrong", "H 오답 수 (CP1·3·5·10 합)", False, False),
    ("h_cp10", "H 오답률 CP10", True, False),
    ("hallucination", "환각률 CP10", True, False),
    ("unknown", "모름 비율 CP10", True, None),
    ("update", "바뀐 사실 새 값 CP10", True, True),
    ("outdated", "바뀐 사실 옛 값 CP10", True, False),
]


def values_for(name: str) -> dict:
    values = dict(cv.metrics_for(name, None)["values"])
    rows = final_rows(Run.open(name))
    traps = [r for cp in CHECKPOINTS for r in by_category(rows, "A", cp, TRAP_CATEGORY)]
    values["h_wrong"] = sum(r["label"] == "오답" for r in traps)
    values["h_total"] = len(traps)
    return values


def fmt(value, ratio: bool) -> str:
    if value is None:
        return "—"
    return f"{value * 100:.1f}%" if ratio else f"{value:g}"


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "results" / "compare_models.md")
    args = parser.parse_args()

    lines = ["# 대형 모델 비교 시험 (메모 AI만 바꿈)", "", "생성: `python analysis/compare_models.py` · API 호출 없음", "",
             "- 같은 대화(20b 실행의 대화)를 그대로 재생하고 메모 쓰는 AI만 바꿨다. 퀴즈 답·채점은 20b·qwen 그대로",
             "- 칸마다 3번. 값은 평균 (최소~최대). ✅/❌ = 3번 모두 기준선 평균보다 기준선 흔들림 이상 나음/나쁨",
             "- 라벨은 LLM 1차 (사람 검증 전). H 오답은 자비스 추천 오염의 대리 지표", ""]
    for arm, models in ARMS.items():
        data = {}
        for label, prefix in models.items():
            runs = [f"{prefix}-r{i}" for i in (1, 2, 3)]
            data[label] = [values_for(r) for r in runs if (ROOT / "results" / r / "judged").exists()]
        base = data["20b (기준선)"]
        lines += [f"## {arm}", "", "| 지표 | " + " | ".join(models) + " |", "|---|" + "---|" * len(models)]
        for key, name, ratio, higher in METRICS:
            base_vals = [v.get(key) for v in base if v.get(key) is not None]
            base_mean = sum(base_vals) / len(base_vals) if base_vals else None
            wobble = (max(base_vals) - min(base_vals)) if len(base_vals) >= 2 else None
            cells = []
            for label, results in data.items():
                vals = [v.get(key) for v in results if v.get(key) is not None]
                if not vals:
                    cells.append("—")
                    continue
                cell = f"{fmt(sum(vals) / len(vals), ratio)} ({fmt(min(vals), ratio)}~{fmt(max(vals), ratio)}, {len(vals)}번)"
                if label != "20b (기준선)" and higher is not None and base_mean is not None and wobble is not None \
                        and len(vals) == 3:
                    sign = 1 if higher else -1
                    if all(sign * (v - base_mean) >= wobble and v != base_mean for v in vals):
                        cell += " ✅"
                    elif all(sign * (base_mean - v) >= wobble and v != base_mean for v in vals):
                        cell += " ❌"
                cells.append(cell)
            lines.append(f"| {name} | " + " | ".join(cells) + " |")
        h_total = {v.get("h_total") for vs in data.values() for v in vs}
        lines += ["", f"- H 문항 수 (CP1·3·5·10 합): {sorted(h_total)}", ""]
    args.out.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
