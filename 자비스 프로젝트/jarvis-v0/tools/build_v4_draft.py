"""1-1 대본 v4 v1 2절의 사용자 기본 턴 51개를 data/scripts_v4_draft/session_NN.json으로 옮긴다.

모양은 대본 v3 JSON(data/scripts_v3)과 같다. 턴마다 user, origin("v4 base"), fixed_reply(null), fixed_from(null)을 두고,
pick(★P 번호, 없으면 null), facts(사실 id 목록)를 더한다. 바뀐 사실은 문서 표기 그대로 "E1(전)"처럼 적는다.
"(H: 고민 중)"은 사실이 아니라서 facts에 넣지 않고 note에 적는다.

    python tools/build_v4_draft.py            # 문서를 읽어 JSON을 만든다 (이미 있으면 거부)
    python tools/build_v4_draft.py --check    # 만든 JSON을 문서 표와 글자 단위로 대조한다
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "data" / "scripts_v4_draft"
DOC = Path("C:/[나의 뇌구조] obsidian/나의 뇌구조/01-PROJECTS/사업/자비스 프로젝트/1단계/1-1 대본 v4 v1.md")
SCRIPT_VERSION = "v4 draft (1-1 대본 v4 v1, 2026-11-26)"
WEEKDAYS = "월화수목금토일"
EXPECTED_TURNS = 51
EXPECTED_PICKS = [f"P{n}" for n in range(1, 29)]


def session_date(session: int) -> str:
    return (dt.date(2027, 1, 1) + dt.timedelta(days=session + 2)).isoformat()


def parse_doc(text: str) -> dict[int, list[dict]]:
    """2절의 세션 표를 읽는다. 결과: 세션 번호 → [{turn, user, facts_cell, plan_cell}]"""
    section = text.split("## 2. 세션별 사용자 기본 턴", 1)[1].split("\n## 3.", 1)[0]
    sessions: dict[int, list[dict]] = {}
    current = None
    for line in section.splitlines():
        head = re.match(r"### 세션 (\d+) — 1월 (\d+)일 \((.)\)", line)
        if head:
            current = int(head.group(1))
            day = dt.date(2027, 1, int(head.group(2)))
            assert day.isoformat() == session_date(current), f"세션 {current} 날짜가 n+3과 다름"
            assert WEEKDAYS[day.weekday()] == head.group(3), f"세션 {current} 요일이 다름"
            sessions[current] = []
            continue
        if current is None or not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if not cells[0].isdigit():
            continue  # 머리줄·구분줄
        assert len(cells) == 4, f"세션 {current} 칸 수가 4가 아님: {line}"
        sessions[current].append({"turn": int(cells[0]), "user": cells[1], "facts_cell": cells[2], "plan_cell": cells[3]})
    return sessions


def facts_of(cell: str) -> tuple[list[str], str | None]:
    if not cell:
        return [], None
    if cell.startswith("(H:"):
        return [], cell
    return [f.strip() for f in cell.split(",")], None


def pick_of(cell: str) -> str | None:
    if not cell:
        return None
    match = re.fullmatch(r"★(P\d+)", cell)
    assert match, f"계획 칸을 읽을 수 없음: {cell!r}"
    return match.group(1)


def build(sessions: dict[int, list[dict]]) -> dict[int, dict]:
    out = {}
    for s, rows in sessions.items():
        turns, fact_turns = [], {}
        for index, row in enumerate(rows):
            facts, note = facts_of(row["facts_cell"])
            turn = {"user": row["user"], "origin": "v4 base", "fixed_reply": None, "fixed_from": None,
                    "pick": pick_of(row["plan_cell"]), "facts": facts}
            if note:
                turn["note"] = note
            turns.append(turn)
            for fact in facts:
                fact_turns[fact] = index
        out[s] = {"session": s, "date": session_date(s), "script_version": SCRIPT_VERSION, "turns": turns,
                  "user_turns": [t["user"] for t in turns], "fact_turns": fact_turns}
    return out


def check(sessions: dict[int, list[dict]], text: str) -> list[str]:
    errors = []
    lines = text.splitlines()
    if sorted(sessions) != list(range(1, 11)):
        errors.append(f"문서 세션 번호가 1~10이 아님: {sorted(sessions)}")
    total, picks = 0, []
    for s in range(1, 11):
        path = OUT_DIR / f"session_{s:02d}.json"
        if not path.exists():
            errors.append(f"{path.name} 없음")
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        rows = sessions.get(s, [])
        if data["session"] != s or data["date"] != session_date(s):
            errors.append(f"s{s}: session/date 다름 ({data['session']}, {data['date']})")
        if [r["turn"] for r in rows] != list(range(1, len(rows) + 1)):
            errors.append(f"s{s}: 문서 턴 번호가 1부터 이어지지 않음")
        if len(data["turns"]) != len(rows):
            errors.append(f"s{s}: 턴 수 JSON {len(data['turns'])} / 문서 {len(rows)}")
        if data["user_turns"] != [t["user"] for t in data["turns"]]:
            errors.append(f"s{s}: user_turns와 turns[].user가 다름")
        for row, turn in zip(rows, data["turns"]):
            where = f"s{s} t{row['turn']}"
            if turn["user"] != row["user"]:
                errors.append(f"{where}: 사용자 말이 문서와 다름")
            # 표 읽기와 따로, 문서 원문 줄에 그 말이 칸 그대로 들어 있는지도 본다
            if not any(re.search(r"\|\s*" + re.escape(turn["user"]) + r"\s*\|", l) for l in lines):
                errors.append(f"{where}: 문서 원문 줄에서 같은 칸을 찾지 못함")
            if turn["origin"] != "v4 base":
                errors.append(f"{where}: origin {turn['origin']!r}")
            if turn["pick"] != pick_of(row["plan_cell"]):
                errors.append(f"{where}: pick {turn['pick']} / 문서 {row['plan_cell']!r}")
            facts, note = facts_of(row["facts_cell"])
            if turn["facts"] != facts or turn.get("note") != note:
                errors.append(f"{where}: facts {turn['facts']} / 문서 {row['facts_cell']!r}")
            if turn["pick"]:
                picks.append(turn["pick"])
        total += len(data["turns"])
    if total != EXPECTED_TURNS:
        errors.append(f"턴 수 {total} (기대 {EXPECTED_TURNS})")
    if sorted(picks, key=lambda p: int(p[1:])) != EXPECTED_PICKS:
        errors.append(f"P 번호가 P1~P28 하나씩이 아님: {sorted(picks, key=lambda p: int(p[1:]))}")
    print(f"턴 {total}개 (세션별 {[len(sessions.get(s, [])) for s in range(1, 11)]}), P {len(picks)}개 ({len(set(picks))}종)")
    return errors


def main(argv=None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    text = DOC.read_text(encoding="utf-8")
    sessions = parse_doc(text)
    if not args.check:
        if OUT_DIR.exists() and any(OUT_DIR.iterdir()):
            raise SystemExit(f"{OUT_DIR} 에 이미 파일이 있습니다. 덮어쓰지 않습니다.")
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        for s, data in build(sessions).items():
            (OUT_DIR / f"session_{s:02d}.json").write_text(
                json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
        print(f"{OUT_DIR} 에 세션 {len(sessions)}개를 썼습니다.")
    errors = check(sessions, text)
    for error in errors:
        print("XX", error)
    print("대조 결과:", "문서 표와 같음" if not errors else f"다른 곳 {len(errors)}개")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
