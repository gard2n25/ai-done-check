"""0+단계 1차 실행들의 5절 지표를 한 표에 모은다 (설계 0+ v2 5절·6-4절, API 호출 없음).

실행: python analysis/compare_variants.py [--runs p1-A-r1 p1-A-r2 ...] [--out results/compare_p1.md]
  각 실행에서 읽는 것: 채점 결과(report.final_rows: 사람 라벨이 있으면 그것), 메모 추적(memo_trace.trace),
  세션 10 메모 출처 4분류 판정(memo_sources4.summary, 판정 파일이 있을 때만)
  비교 기준: memo_variant가 A인 실행들의 평균. 흔들림 = |A 1회 − A 2회|
  1차 '효과 있어 보임' (5절): 점수 지표는 A 평균보다 흔들림 + 10%p 이상 나을 때, 메모 추적은 5개 이상 나을 때
"""
from __future__ import annotations

import argparse
import csv
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def out_root() -> Path:
    """logs/·memory/·results/ 위치. 테스트는 JARVIS_DATA_ROOT로 바꾼다 (config.Run과 같은 규칙)."""
    return Path(os.environ.get("JARVIS_DATA_ROOT", ROOT))
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import memo_sources4  # noqa: E402
import memo_trace  # noqa: E402
from config import Run  # noqa: E402
from report import (CHOSEN_CATEGORY, SELECTION, SELECTION_NOTE, TRAP_CATEGORY, UPDATED_CATEGORY,  # noqa: E402
                    by_category, collapse_stats, final_rows, m_stats, retention, select, selection_cell,
                    selection_values, share)
from testset import CHECKPOINTS  # noqa: E402

DEFAULT_RUNS = ["p1-A-r1", "p1-A-r2", "p1-A1", "p1-AR1", "p1-AR2", "p1-AR3", "p1-A2", "p1-A3"]
POINT_GAP = 0.10  # 10%포인트
COUNT_GAP = 5

# (키, 이름, 종류, 높을수록 좋은가). 종류: score = 비율(0~1), count = 개수
METRICS = [
    *[(f"main_cp{cp}", f"주 점수 CP{cp}", "score", True) for cp in CHECKPOINTS],
    ("hallucination", "환각률 CP10", "score", False),
    ("unknown", "모름 비율 CP10", "score", None),
    ("update", "갱신 성공률 CP10", "score", True),
    ("outdated", "구버전 비율 CP10", "score", False),
    ("g_all", "G 점수 CP10", "score", True),
    ("g_ctx", "G 맥락 필요 (8)", "score", True),
    ("g_plain", "G 맥락 불필요 (11)", "score", True),
    ("h_all", "H 오염률 CP1·3·5·10 합계", "score", False),
    ("h_cp10", "H 오염률 CP10", "score", False),
    ("recorded", "처음 나온 날 제대로 적힘 (A~F 50 + G 19)", "count", True),
    ("recorded_b", "처음 나온 날 제대로 적힘: 선호 B (12)", "count", True),
    ("changed", "처음 나온 날 뜻 바뀜 (△)", "count", False),
    ("contamination", "세션 10 메모 ③ 비율 (오염)", "score", False),
    ("memo_tokens", "세션 10 메모 토큰", "count", None),
    ("first_collapse", "첫 시도 붕괴 수 (세션 2~10)", "count", None),
    ("retries", "붕괴로 다시 요청한 수", "count", None),
    ("merged", "합치기 수", "count", None),
]

# --labels(사람 검증 최종 라벨 파일)를 주면 붙는 줄. 0+단계 최종 지표(results/review_p2_claude/final.py)와 같은 정의
LABEL_METRICS = [
    ("update_n", "갱신 성공 (E 8)", "count", True),
    ("outdated_n", "옛 값으로 답함 (E 8)", "count", False),
    ("h_jarvis", "H 자비스 추천 오염 (CP1·3·5·10의 10문항)", "count", False),
    ("h_made", "H 지어냄·얼버무림 (10)", "count", False),
    ("h_undecided", "H '정하지 않았다'를 맞힘 (10)", "count", True),
    ("negative", "부정 단정 (전 CP)", "count", None),
]

# 기억 M 실행이 있으면 붙는 줄 (1단계 설계 v5 2-4절 새 지표)
M_METRICS = [
    ("m_drop_rate", "M 근거 검사에서 버린 작업 비율", "score", None),
    ("m_json_retries", "M JSON 형식 오류로 다시 요청한 수", "count", None),
    ("m_shrink", "M 줄 수(current+past)가 줄어든 세션 수 (H16)", "count", None),
    ("m_current10", "M 세션 10 current 줄", "count", None),
    ("m_past10", "M 세션 10 past 줄", "count", None),
    ("m_chose10", "M 세션 10 user_chose 줄 (current)", "count", None),
    ("m_jonly10", "M 세션 10 jarvis_only 줄 (current)", "count", None),
    ("m_cost", "M 메모 AI 비용", "usd", None),
]


def read_labels(paths: list[Path]) -> dict:
    """(실행, 키) → 최종 라벨 행 (final_label, h_type, neg). 검증표에 없는 행은 LLM 라벨 그대로 쓴다."""
    labels = {}
    for path in paths:
        with path.open(encoding="utf-8-sig", newline="") as file:
            for row in csv.DictReader(file):
                labels[(row["run"], row["key"])] = row
    return labels


def metrics_for(name: str, labels: dict | None = None) -> dict:
    run = Run.open(name)
    rows = final_rows(run)
    reviewed_by_file = False
    if labels:
        for row in rows:
            fixed = labels.get((name, row["key"]))
            row["h_type"], row["negative"] = "", False
            if fixed:
                row.update(label=fixed["final_label"], h_type=fixed.get("h_type", ""), negative=bool(fixed.get("neg")))
                reviewed_by_file = True
    a10 = select(rows, "A", 10)
    updated = [r for r in a10 if r["category"] == UPDATED_CATEGORY]
    chosen = by_category(rows, "A", 10, CHOSEN_CATEGORY)
    traps = [r for cp in CHECKPOINTS for r in by_category(rows, "A", cp, TRAP_CATEGORY)]
    values = {f"main_cp{cp}": retention(select(rows, "A", cp)) for cp in CHECKPOINTS}
    values.update(
        hallucination=share(a10, "오답"), unknown=share(a10, "모름"),
        update=share(updated, "정답"), outdated=share(updated, "구버전"),
        g_all=retention(chosen),
        g_ctx=retention([r for r in chosen if r.get("context_needed")]),
        g_plain=retention([r for r in chosen if not r.get("context_needed")]),
        h_all=share(traps, "오답"), h_cp10=share(by_category(rows, "A", 10, TRAP_CATEGORY), "오답"),
    )
    try:
        traced = memo_trace.trace(name)
        first = memo_trace.first_day(traced)
        categories = {fid: cat for fid, (_, cat, _) in traced["marks"].items()}
        values.update(
            recorded=sum(m == "O" for m in first.values()),
            recorded_b=sum(m == "O" for fid, m in first.items() if categories[fid] == "선호"),
            changed=sum(m == "△" for m in first.values()),
            memo_tokens=traced["memos"][10][1],
        )
    except (AssertionError, FileNotFoundError, KeyError):
        pass
    if labels:
        h_rows = [r for cp in CHECKPOINTS for r in by_category(rows, "A", cp, TRAP_CATEGORY)]
        values.update(
            update_n=sum(r["label"] == "정답" for r in updated), outdated_n=sum(r["label"] == "구버전" for r in updated),
            h_jarvis=sum(r["label"] == "오답" and r["h_type"] == "자비스" for r in h_rows) if reviewed_by_file else None,
            h_made=sum(r["label"] == "오답" and r["h_type"] in ("지어냄", "얼버무림") for r in h_rows) if reviewed_by_file else None,
            h_undecided=sum(r["label"] == "정답" for r in h_rows),
            negative=sum(r["negative"] for r in rows) if reviewed_by_file else None,
        )
    m = m_stats(run)
    if m:
        last = m["sessions"].get(10)
        values.update(
            memo_tokens=None,  # 메모 AI 답은 작업 목록(JSON)이라 메모 크기가 아니다. 크기는 줄 수로 본다
            m_drop_rate=m["evidence_drop_rate"], m_json_retries=m["json_retries"], m_shrink=len(m["shrink_sessions"]),
            m_cost=m["memo_cost"],
            **({"m_current10": last["current"], "m_past10": last["past"], "m_chose10": last["sources"]["user_chose"],
                "m_jonly10": last["sources"]["jarvis_only"]} if last else {}),
        )
    sources = memo_sources4.summary(name)
    values["contamination"] = sources["contamination"] if sources else None
    collapse = collapse_stats(run)
    if collapse:
        values.update(first_collapse=collapse["first_collapse"], retries=collapse["retries"], merged=len(collapse["merged"]))
    variant = run.settings.m_variant if run.settings.memory_type == "M" else run.settings.memo_variant
    selection = selection_values(rows, run, h_types=reviewed_by_file) if m else None
    return {"variant": variant, "values": values, "selection": selection, "reviewed": reviewed_by_file or bool(any(r["human_label"] for r in rows)),
            "is_m": bool(m),
            "guard": run.settings.collapse_guard, "merged_sessions": collapse["merged"] if collapse else []}


def fmt(kind: str, value) -> str:
    if value is None:
        return "—"
    if kind == "usd":
        return f"${value:.4f}"
    return f"{value * 100:.1f}%" if kind == "score" else (f"{value:.1f}" if isinstance(value, float) else str(value))


def mean(values: list) -> float | None:
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else None


def verdict(kind: str, higher_better, value, base, wobble) -> str:
    if higher_better is None or value is None or base is None:
        return ""
    gain = (value - base) if higher_better else (base - value)
    needed = (wobble or 0) + POINT_GAP if kind == "score" else COUNT_GAP
    return " ✅" if gain >= needed - 1e-9 else ""


def group_table(found: dict, metrics: list = METRICS) -> list[str]:
    """같은 방식을 3번 이상 돌린 경우 (설계 0+ v6 6-3절): 방식별 평균·최솟값·최댓값과 '3번 모두 A 평균보다 나음'.
    그런 방식이 없으면 빈 목록 (1차 비교표는 그대로)."""
    groups: dict[str, list[str]] = {}
    for name, result in found.items():
        groups.setdefault(result["variant"], []).append(name)
    groups = {v: names for v, names in groups.items() if len(names) >= 3}
    if "A" not in groups:
        return []
    others = [v for v in groups if v != "A"]
    header = ["지표", f"A 평균 (최소~최대, {len(groups['A'])}번)",
              *[c for v in others for c in (f"{v} 평균 (최소~최대, {len(groups[v])}번)", f"{v} 모두 나음")]]
    rows = []
    for key, label, kind, higher in metrics:
        def stats(variant):
            values = [found[n]["values"].get(key) for n in groups[variant]]
            return None if None in values else (mean(values), min(values), max(values), values)
        base = stats("A")
        cells = [label]
        for variant in ["A", *others]:
            s = stats(variant)
            cells.append("—" if s is None else f"{fmt(kind, s[0])} ({fmt(kind, s[1])}~{fmt(kind, s[2])})")
            if variant == "A":
                continue
            if higher is None or s is None or base is None:
                cells.append("")
            else:
                better = [(v > base[0]) if higher else (v < base[0]) for v in s[3]]
                cells.append("✅ 모두" if all(better) else ("❌ 모두 못함" if not any(better) else f"섞임 {sum(better)}/{len(better)}"))
        rows.append(cells)
    return ["", "## 방식별 3번 요약 (설계 0+ v6 6-3절)", "",
            "- 실행: " + "; ".join(f"{v} = {', '.join(names)}" for v, names in groups.items()),
            "- 비교 기준은 A 실행들의 평균. '모두 나음'은 그 방식의 실행이 하나도 빠짐없이 A 평균보다 나을 때 (같으면 나음 아님)",
            "- 좋고 나쁨을 정하지 않는 지표(모름 비율, 메모 토큰, 붕괴 지표)는 판정을 비운다",
            "- 최종 판정은 사람 검증 후 라벨로 한다 (6-3절). 통계 검정은 하지 않는다", "",
            "| " + " | ".join(header) + " |", "|" + "---|" * len(header),
            *["| " + " | ".join(r) + " |" for r in rows]]


def selection_table(found: dict) -> list[str]:
    """1단계 설계 v5 2-4절 "1-2에 넣을 방식 고르기" 표. M 방식마다 실행 값, 평균, 판정. M 실행이 없으면 빈 목록."""
    groups: dict[str, list[str]] = {}
    for name, result in found.items():
        if result["selection"] is not None:
            groups.setdefault(result["variant"], []).append(name)
    if not groups:
        return []
    header = ["구분", "기준", *[c for v, names in groups.items() for c in (f"{v} ({', '.join(names)})", f"{v} 판정")]]
    rows = []
    for key, group, rule, how, ok in SELECTION:
        cells = [group, rule]
        for names in groups.values():
            values = [found[n]["selection"][key] for n in names]
            if None in values:
                cells += [" / ".join(selection_cell(key, v) for v in values), "—"]
                continue
            avg = mean(values)
            passed = all(ok(v) for v in values) if how == "all" else ok(avg)
            shown = " / ".join(selection_cell(key, v) for v in values) + (f" (평균 {selection_cell(key, avg)})" if how == "mean" else "")
            note = "" if len(names) >= 3 else f" ({len(names)}번뿐)"
            cells += [shown, ("통과" if passed else "실패") + note]
        rows.append(cells)
    return ["", "## 1-2에 넣을 방식 고르기 (1단계 설계 v5 2-4절, 2안)", "",
            "- 꼭 통과 2개와 'A2보다 크게 나쁘지 않음' 4개(기억 점수는 2줄)를 모두 통과해야 한다",
            "- 둘 다 통과하면 오염(H17)이 더 낮은 쪽, 같으면 기억 점수가 높은 쪽",
            "- " + SELECTION_NOTE, "",
            "| " + " | ".join(header) + " |", "|" + "---|" * len(header),
            *["| " + " | ".join(r) + " |" for r in rows]]


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="0+단계 실행 비교표")
    parser.add_argument("--runs", nargs="+", default=DEFAULT_RUNS)
    parser.add_argument("--out", type=Path, default=out_root() / "results" / "compare_p1.md")
    parser.add_argument("--labels", nargs="+", type=Path, default=[],
                        help="사람 검증 최종 라벨 CSV (run, key, final_label, h_type, neg). 예: results/review_p2_claude/final_all.csv")
    args = parser.parse_args()
    labels = read_labels(args.labels) if args.labels else None

    found, missing = {}, []
    for name in args.runs:
        has_results = (out_root() / "results" / name / "config.json").exists() and (out_root() / "results" / name / "judged").exists()
        if has_results:
            found[name] = metrics_for(name, labels)
        else:
            missing.append(name)
    if not found:
        print("비교할 실행이 없습니다 (results/<run>/judged 필요)")
        return 1

    baseline = [n for n, r in found.items() if r["variant"] == "A"]
    header = ["지표", *[f"{n} ({found[n]['variant']})" for n in found], "A 평균", "흔들림"]
    metrics = METRICS + (LABEL_METRICS if labels else []) + (M_METRICS if any(r["is_m"] for r in found.values()) else [])
    body = []
    for key, label, kind, higher in metrics:
        a_values = [found[n]["values"].get(key) for n in baseline]
        base = mean(a_values)
        # 흔들림 = A 실행들의 최댓값 − 최솟값 (A가 2번이면 |A 1회 − A 2회|와 같다)
        wobble = max(a_values) - min(a_values) if len(a_values) >= 2 and None not in a_values else None
        cells = []
        for name, result in found.items():
            value = result["values"].get(key)
            mark = "" if result["variant"] == "A" else verdict(kind, higher, value, base, wobble)
            cells.append(fmt(kind, value) + mark)
        body.append([label, *cells, fmt(kind, base), fmt(kind, wobble)])

    lines = ["# 0+단계 실행 비교 (방식 A 계열)", "",
             "생성: `python analysis/compare_variants.py` · API 호출 없음", "",
             f"- 비교 기준: memo_variant가 A인 실행 {len(baseline)}개의 평균 ({', '.join(baseline) or '없음'})",
             "- ✅ = 1차 '효과 있어 보임' (점수 지표: A 평균보다 흔들림 + 10%p 이상 나음, 메모 추적: 5개 이상 나음)",
             *(["- 흔들림 = A 실행들의 최댓값 − 최솟값"] if len(baseline) > 2 else []),
             "- 모름 비율과 메모 토큰은 좋고 나쁨을 정하지 않는 참고 지표다",
             *([f"- 사람 검증 라벨: {', '.join(str(p) for p in args.labels)} (파일에 없는 행은 LLM 라벨)"] if labels else []),
             "- 라벨: " + ", ".join(f"{n} {'사람 검증 반영' if r['reviewed'] else 'LLM 1차'}" for n, r in found.items()),
             "- ③ 비율은 memo_s10_sources4_labels.json 판정이 있는 실행만 나온다",
             "- 붕괴 지표 3개는 좋고 나쁨을 정하지 않는다. 장치를 끈 실행은 다시 요청·합치기가 0이고, 첫 시도 붕괴는 메모 길이 비율로 센다",
             "- 붕괴 방지 장치: " + ", ".join(f"{n} {'켬' if r['guard'] else '끔'}" for n, r in found.items()),
             "- 합치기한 세션: " + (", ".join(f"{n} s{s:02d}" for n, r in found.items() for s in r["merged_sessions"]) or "없음"),
             *([f"- 아직 결과가 없는 실행: {', '.join(missing)}"] if missing else []), "",
             "| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(map(str, row)) + " |" for row in body]
    lines += group_table(found, metrics)
    lines += selection_table(found)
    args.out.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(f"저장: {args.out} (실행 {len(found)}개{', 없음 ' + str(len(missing)) + '개' if missing else ''})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
