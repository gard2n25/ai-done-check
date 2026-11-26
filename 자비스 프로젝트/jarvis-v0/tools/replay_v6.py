"""점검 실행의 메모 AI 출력을 고친 코드(메모 지시문 v6 6-3·7-3절)로 다시 적용해 본다. API 호출 없음.

logs/<run>/m_ops.jsonl에 남은 작업(op)을 묻기별·순서대로 그대로 다시 넣는다. 대화는 results/<run>/conversations/A,
고르는 턴 후보는 memory/<run>/m_history의 passes.pick.candidates를 쓴다.
update·retire의 target은 원래 실행의 줄 id를 다시 적용한 줄 id로 옮겨서 쓴다 (앞에서 버린 줄이 생기면 id가 밀리므로).
같은 메모 AI 출력을 쓰므로 {} 처리(7-3절)는 결과를 바꾸지 않는다 (호출 수만 준다).

결과는 results/replay_v6/<run>/ 에만 쓴다 (원래 실행 폴더는 건드리지 않음).

    python tools/replay_v6.py --run v4-m1b-r1
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from config import read_json, write_json  # noqa: E402
from memory_m import Store  # noqa: E402


def main(argv=None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True)
    args = parser.parse_args(argv)
    run = args.run
    log = [json.loads(l) for l in (ROOT / "logs" / run / "m_ops.jsonl").read_text(encoding="utf-8").splitlines()]
    out = ROOT / "results" / "replay_v6" / run
    lines, next_id = [], 0
    id_map: dict[str, str] = {}
    changes, summary = [], []
    for session in range(1, 11):
        snap = read_json(ROOT / "memory" / run / "m_history" / f"session_{session:02d}.json")
        conv = read_json(ROOT / "results" / run / "conversations" / "A" / f"session_{session:02d}.json")
        store = Store([dict(l) for l in lines], next_id, snap["variant"], session, snap["date"], conv["turns"])
        store.example_check = True
        candidates = snap["passes"]["pick"]["candidates"]
        main_chose: set[int] = set()
        counts = {}
        for name in ("main", "pick", "missing"):
            if name == "pick":
                main_chose = {l["evidence"]["turn"] for l in store._today() if l["source"] == "user_chose"}
            ops = [e for e in log if e["session"] == session and e["event"] == "op" and e["pass"] == name]
            applied_n = 0
            for e in ops:
                op = dict(e["op"])
                if op.get("op") in ("update", "retire") and op.get("target") in id_map:
                    op["target"] = id_map[op["target"]]
                if name == "main":
                    ok, reason, ids = store.apply(op)
                elif name == "pick":
                    ok, reason, ids = store.apply_pick(op, candidates, main_chose)
                else:
                    ok, reason, ids = store.apply_missing(op)
                applied_n += ok
                if ok and e["result"] == "applied":
                    id_map[e["ids"][-1]] = ids[-1]
                before = "applied" if e["result"] == "applied" else f"dropped: {e['reason']}"
                after = "applied" if ok else f"dropped: {reason}"
                if before != after:
                    evidence = op.get("evidence") if isinstance(op.get("evidence"), dict) else {}
                    changes.append({"session": session, "pass": name, "index": e["index"],
                                    "turn": evidence.get("turn"), "source": op.get("source"), "text": op.get("text"),
                                    "before": before, "after": after, "example_words": store.examples})
            counts[name] = {"ops": len(ops), "applied": applied_n}
        lines, next_id = store.lines, store.next_id
        write_json(out / "m_history" / f"session_{session:02d}.json",
                   {"session": session, "date": snap["date"], "next_id": next_id, "lines": lines, "counts": counts})
        current = [l for l in lines if l["status"] == "current"]
        summary.append({"session": session, **{k: v["applied"] for k, v in counts.items()},
                        "current": len(current), "original_current": sum(l["status"] == "current" for l in snap["lines"])})
    write_json(out / "changes.json", {"run": run, "changes": changes, "sessions": summary})
    print(f"달라진 작업 {len(changes)}개")
    for c in changes:
        print(f"- 세션 {c['session']} {c['pass']} #{c['index']} t{c['turn']} [{c['source']}] {c['text']}\n"
              f"    {c['before']} → {c['after']}" + (f" (예시 단어 {c['example_words']})" if c["example_words"] else ""))
    print("\n| 세션 | main 적용 | pick 적용 | missing 적용 | current (다시 적용) | current (원래) |")
    print("|---|---|---|---|---|---|")
    for r in summary:
        print(f"| {r['session']} | {r['main']} | {r['pick']} | {r['missing']} | {r['current']} | {r['original_current']} |")
    print(f"\n썼음: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
