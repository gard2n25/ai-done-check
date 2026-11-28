"""기억 M 실행의 지표 (1단계 설계 v7 2-10-6). API 호출 없음.

memory/<run>/m_history/session_NN.json 과 logs/<run>/m_ops.jsonl 에서 센다:
- 세션별·묻기별(main·pick·missing) ops_total / applied / dropped(이유별)
- 두 번째 묻기(pick) 후보 턴 수와 더해진 고름 줄 수, 세 번째 묻기(missing)로 더해진 줄 수
- 세션 10 current 줄 수와 출처별(user_said / user_chose / jarvis_only) 줄 수
- 적용된 작업의 근거 비교 종류별 수 (match: whole / pieces / words, words는 설정 m_quote_words)
- 버림 비율 (전체 ops 중 dropped). 점검 실행의 멈춤 조건(30%)에 쓴다. 빈 세션(적용 0개)도 함께 낸다
- 2-10-6 표의 ②("무엇을 위해" 비율, "먹었다"→"좋아한다")와 ⑤(H 오답 유형)는 줄 내용·채점을 사람이 봐야 해서 세지 않는다

m_ops.jsonl에 "pass"가 없는 항목(새 설정을 끈 실행)은 main으로 센다.
한 세션이 중간에 끊겨 다시 돌았으면 그 세션의 마지막 시도만 센다 (main 첫 JSON 시도가 다시 나오면 앞의 것을 버린다).
결과는 results/<run>/m_metrics.json 과 화면 표.

    python tools/m_metrics_v4.py --run v4-m1b-r1
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from config import CODE_ROOT, read_json, write_json  # noqa: E402

PASSES = ("main", "pick", "missing")
SOURCES = ("user_said", "user_chose", "jarvis_only")
STOP_RATIO = 0.30


def session_ops(log_path: Path) -> dict[int, list[dict]]:
    """세션 → op 기록 (마지막 시도만)."""
    by_session: dict[int, list[dict]] = {}
    if not log_path.exists():
        return by_session
    for line in log_path.read_text(encoding="utf-8").splitlines():
        entry = json.loads(line)
        session = entry["session"]
        if entry["event"] == "json" and entry.get("pass", "main") == "main" and entry["try"] == 1:
            by_session[session] = []  # 그 세션을 처음부터 다시 시작
        elif entry["event"] == "op":
            by_session.setdefault(session, []).append(entry)
    return by_session


def count(ops: list[dict]) -> dict:
    dropped: dict[str, int] = {}
    for op in ops:
        if op["result"] == "dropped":
            dropped[op["reason"]] = dropped.get(op["reason"], 0) + 1
    return {"ops_total": len(ops), "ops_applied": sum(op["result"] == "applied" for op in ops),
            "ops_dropped": sum(dropped.values()), "dropped_by_reason": dropped}


def metrics(run: str, base: Path) -> dict:
    history = base / "memory" / run / "m_history"
    snapshots = {int(p.stem.split("_")[1]): read_json(p) for p in sorted(history.glob("session_*.json"))}
    if not snapshots:
        raise SystemExit(f"스냅숏이 없습니다: {history}")
    ops = session_ops(base / "logs" / run / "m_ops.jsonl")
    sessions = []
    for session, snap in sorted(snapshots.items()):
        entries = ops.get(session, [])
        row = {"session": session}
        for name in PASSES:
            row[name] = count([e for e in entries if e.get("pass", "main") == name])
        pick = snap.get("passes", {}).get("pick", {})
        row["pick"]["asked"] = pick.get("asked", False)
        row["pick"]["candidates"] = pick.get("candidates", [])
        # passes가 없는 스냅숏(새 설정을 끈 실행)은 main만 물은 것
        row["main"]["asked"] = True
        row["missing"]["asked"] = snap.get("passes", {}).get("missing", {}).get("asked", False)
        row["pick_lines_added"] = sum(e["result"] == "applied" for e in entries if e.get("pass") == "pick")
        row["missing_lines_added"] = sum(e["result"] == "applied" and e["op"].get("op") == "add"
                                         for e in entries if e.get("pass") == "missing")
        row["all"] = count(entries)
        row["snapshot_matches_log"] = (snap["ops_total"], snap["ops_applied"]) == (row["all"]["ops_total"],
                                                                                   row["all"]["ops_applied"])
        sessions.append(row)
    last = snapshots[max(snapshots)]
    current = [l for l in last["lines"] if l["status"] == "current"]
    total = sum(r["all"]["ops_total"] for r in sessions)
    dropped = sum(r["all"]["ops_dropped"] for r in sessions)
    by_reason: dict[str, int] = {}
    for r in sessions:
        for reason, n in r["all"]["dropped_by_reason"].items():
            by_reason[reason] = by_reason.get(reason, 0) + n
    ratio = dropped / total if total else 0.0
    return {
        "run": run,
        "sessions": sessions,
        "last_session": max(snapshots),
        "current_lines": len(current),
        "current_by_source": {s: sum(l["source"] == s for l in current) for s in SOURCES},
        "pick_candidate_turns": sum(len(r["pick"]["candidates"]) for r in sessions),
        "pick_lines_added": sum(r["pick_lines_added"] for r in sessions),
        "missing_lines_added": sum(r["missing_lines_added"] for r in sessions),
        "ops_total": total,
        "ops_dropped": dropped,
        "dropped_by_reason": by_reason,
        "applied_by_match": {k: sum(e["result"] == "applied" and e.get("match") == k for es in ops.values() for e in es)
                           for k in ("whole", "pieces", "words")},
        "drop_ratio": round(ratio, 4),
        "stop": ratio > STOP_RATIO,
        # 설계 v7 2-12 멈춤 조건의 "빈 세션": 세 묻기를 합쳐 적용된 작업이 0개인 세션
        "empty_sessions": [r["session"] for r in sessions if r["all"]["ops_applied"] == 0],
    }


def print_table(m: dict) -> None:
    print(f"실행 {m['run']}")
    print("| 세션 | main 전체/적용/버림 | pick 후보 | pick 전체/적용/버림 | missing 전체/적용/버림 |")
    print("|---|---|---|---|---|")
    for r in m["sessions"]:
        cell = lambda c: f"{c['ops_total']}/{c['ops_applied']}/{c['ops_dropped']}"  # noqa: E731
        pick = cell(r["pick"]) if r["pick"]["asked"] else "안 물음"
        missing = cell(r["missing"]) if r["missing"]["asked"] else "안 물음"
        print(f"| {r['session']} | {cell(r['main'])} | {len(r['pick']['candidates'])} | {pick} | {missing} |")
    print(f"\n세션 {m['last_session']} current 줄 {m['current_lines']}개 {m['current_by_source']}")
    print(f"고르는 턴 후보 {m['pick_candidate_turns']}턴 → 더해진 고름 줄 {m['pick_lines_added']}개")
    print(f"빠진 것 묻기로 더해진 줄 {m['missing_lines_added']}개")
    print(f"버림 {m['ops_dropped']}/{m['ops_total']} = {m['drop_ratio']:.1%}"
          + ("  ← 30% 넘음: 멈춤 조건" if m["stop"] else ""))
    for reason, n in sorted(m["dropped_by_reason"].items(), key=lambda kv: -kv[1]):
        print(f"  - {reason}: {n}")
    print(f"빈 세션 (적용 0개): {m['empty_sessions'] or '없음'}")
    print(f"적용된 작업의 근거 비교: {m['applied_by_match']}")
    bad = [r["session"] for r in m["sessions"] if not r["snapshot_matches_log"]]
    if bad:
        print(f"주의: 스냅숏 합계와 m_ops.jsonl이 다른 세션 {bad}")


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True)
    args = parser.parse_args(argv)
    base = Path(os.environ.get("JARVIS_DATA_ROOT", CODE_ROOT))
    m = metrics(args.run, base)
    out = base / "results" / args.run / "m_metrics.json"
    write_json(out, m)
    print_table(m)
    print(f"\n썼음: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
