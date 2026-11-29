"""근거 검사 C2(설정 m_evidence_v2)를 지난 기억 M 실행의 m_ops 기록에 다시 적용한다. API 호출 없음.

대상 작업: result=dropped이고 이유가 "근거 문구가 사용자 말에 없음…" 또는 "evidence.turn이 오늘 대화의 턴이 아님".
세션마다 앞 세션 스냅숏에서 시작해, 기록된 작업을 그 실행의 설정 그대로(C2 끔) 같은 순서·같은 묻기 검사로 다시 적용하며 따라간다.
대상 작업 차례가 오면 그때 상태(앞서 적용된 작업 포함)를 복사해 C2를 켜고 그 작업만 다시 적용해 본다.
따라가며 다시 적용한 결과가 기록과 다르면 그 세션의 상태 재구성이 정확하지 않은 것이므로 state_exact=false로 남긴다.

대화: 사용자 말은 대본(data/scripts_v3 또는 scripts_v4), 자비스 말은 results/<run>/conversations/A.
봇: live/data/memory/m_ops.jsonl + live/data/sessions/session_*.json (결과 파일에 글을 남기지 않는다).
결과: results/replay_evidence_v2/replay.json·replay.csv (1-1), bot.json·bot.csv (봇, 글 없음). 원래 파일은 읽기만 한다.

    python tools/replay_evidence_v2.py
"""
from __future__ import annotations

import copy
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from config import Run, read_json, write_json  # noqa: E402
from memory_m import Store, _turn_number  # noqa: E402
from tools.m_metrics_v4 import session_ops  # noqa: E402

TARGET_REASONS = ("근거 문구가 사용자 말에 없음", "evidence.turn이 오늘 대화의 턴이 아님")
OUT = ROOT / "results" / "replay_evidence_v2"


def m_runs() -> list[str]:
    return sorted(p.name for p in (ROOT / "memory").iterdir()
                  if (p / "m_history").is_dir() and (ROOT / "logs" / p.name / "m_ops.jsonl").exists())


def extended(settings) -> bool:  # StructuredMemory.extended와 같은 조건
    return (getattr(settings, "m_prompt", "v3") != "v3" or getattr(settings, "m_pick_pass", False)
            or getattr(settings, "m_missing_pass", False) or getattr(settings, "m_jarvis_only_warn", False))


def new_store(prev: dict, settings, session: int, date: str, turns: list[dict]) -> Store:
    store = Store([dict(l) for l in prev["lines"]], prev["next_id"], settings.m_variant, session, date, turns)
    store.example_check = extended(settings)
    store.chose_context = getattr(settings, "m_chose_context", False)
    store.quote_words = getattr(settings, "m_quote_words", False)
    return store


def check(store: Store, entry: dict, candidates: list[int], main_chose: set[int]):
    name = entry.get("pass", "main")
    if name == "pick":
        return store.apply_pick(entry["op"], candidates, main_chose)
    if name == "missing":
        return store.apply_missing(entry["op"])
    return store.apply(entry["op"])


def replay_session(entries, prev, settings, session, date, turns, candidates) -> tuple[list[dict], bool]:
    store = new_store(prev, settings, session, date, turns)
    exact, main_chose, found = True, None, []
    for entry in entries:
        if entry.get("pass", "main") != "main" and main_chose is None:
            main_chose = {l["evidence"]["turn"] for l in store._today() if l["source"] == "user_chose"}
        if entry["result"] == "dropped" and entry["reason"].startswith(TARGET_REASONS):
            trial = copy.deepcopy(store)
            trial.evidence_v2 = True
            applied, reason, ids = check(trial, entry, candidates, main_chose or set())
            line = next((l for l in trial.lines if l["id"] in ids and l["status"] == "current"), None)
            found.append({"entry": entry, "applied": applied, "reason": reason, "match": trial.match if applied else None,
                          "new_turn": line["evidence"]["turn"] if line else None})
        applied, reason, _ = check(store, entry, candidates, main_chose or set())
        if (applied, reason) != (entry["result"] == "applied", entry["reason"]):
            exact = False
    return found, exact


def outcome(row: dict) -> str:
    if row["applied"]:
        return "새로 통과"
    return "그대로 실패" if row["reason"].startswith(TARGET_REASONS) else "다른 검사에서 다시 버려짐"


def replay(label, ops_path, history, settings, turns_for, private: bool) -> list[dict]:
    rows = []
    for session, entries in sorted(session_ops(ops_path).items()):
        if not entries:
            continue
        prev = read_json(history / f"session_{session - 1:02d}.json") if session > 1 else {"lines": [], "next_id": 0}
        snap = read_json(history / f"session_{session:02d}.json")
        turns = turns_for(session)
        candidates = snap.get("passes", {}).get("pick", {}).get("candidates", [])
        found, exact = replay_session(entries, prev, settings, session, snap["date"], turns, candidates)
        for f in found:
            e, op = f["entry"], f["entry"]["op"]
            evidence = op.get("evidence") if isinstance(op.get("evidence"), dict) else {}
            row = {"run": label, "session": session, "pass": e.get("pass", "main"), "index": e["index"],
                   "original_reason": e["reason"], "result": outcome(f), "reason": f["reason"], "match": f["match"],
                   "original_turn": evidence.get("turn"), "new_turn": f["new_turn"], "state_exact": exact}
            if not private:
                new = f["new_turn"] or _turn_number(evidence.get("turn"))
                ok = new is not None and 1 <= new <= len(turns)
                row.update({"op": op.get("op"), "kind": op.get("kind"), "source": op.get("source"), "text": op.get("text"),
                            "quote": evidence.get("quote"), "chosen_from": op.get("chosen_from"),
                            "user_at_turn": turns[new - 1]["user"] if ok else None,
                            "jarvis_before": turns[new - 2]["assistant"] if ok and new >= 2 else None})
            rows.append(row)
    return rows


def run_turns(run: str, settings):
    folder = "scripts_v3" if settings.script_version == "v3" else "scripts_v4"

    def turns_for(session: int) -> list[dict]:
        users = read_json(ROOT / "data" / folder / f"session_{session:02d}.json")["user_turns"]
        conv = read_json(ROOT / "results" / run / "conversations" / "A" / f"session_{session:02d}.json")["turns"]
        if [t["user"] for t in conv] != users:
            raise SystemExit(f"{run} 세션 {session}: 대본 사용자 말과 대화 기록이 다릅니다")
        return [{"user": u, "assistant": t["assistant"]} for u, t in zip(users, conv)]
    return turns_for


def write(rows: list[dict], name: str) -> None:
    write_json(OUT / f"{name}.json", rows)
    with open(OUT / f"{name}.csv", "w", encoding="utf-8-sig", newline="") as f:
        keys = list(dict.fromkeys(k for r in rows for k in r))
        writer = csv.DictWriter(f, fieldnames=keys)
        writer.writeheader()
        writer.writerows([{k: json.dumps(v, ensure_ascii=False) if isinstance(v, dict) else v for k, v in r.items()}
                          for r in rows])


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    OUT.mkdir(parents=True, exist_ok=True)
    rows = []
    for run in m_runs():
        settings = Run.open(run).settings  # 있는 실행만 연다 (설정은 읽기만)
        rows += replay(run, ROOT / "logs" / run / "m_ops.jsonl", ROOT / "memory" / run / "m_history", settings,
                       run_turns(run, settings), private=False)
    write(rows, "replay")

    sys.path.insert(0, str(ROOT / "live"))
    from live.settings import MEMORY_SETTINGS  # noqa: E402
    live = ROOT / "live" / "data"
    sessions = {int(p.stem.split("_")[1]): read_json(p)["turns"] for p in (live / "sessions").glob("session_*.json")}
    bot = replay("bot", live / "memory" / "m_ops.jsonl", live / "memory" / "m_history", MEMORY_SETTINGS,
                 lambda s: sessions[s], private=True)
    write(bot, "bot")
    print(f"1-1 대상 작업 {len(rows)}개, 봇 대상 작업 {len(bot)}개 → {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
