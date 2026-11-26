"""대본 v4(data/scripts_v4/)와 테스트셋 v7(data/testset_v7.json)을 옵시디언 문서에서 만든다. API 호출 없음.

근거 문서 (표를 코드로 읽는다):
- 1-1 대본 v4 v2 2절: 최종 턴 순서 72턴. "N (k)" = 초안 기본 턴 k, "N 대답" = 혁준이 쓴 고르는 턴 대답.
- 1-1 대본 v4 v2 3절: 고르는 턴 정답 (G 문항의 fact).
- 1-1 테스트셋 v7 v5 3~5절: 문항 78개. 8-2절: 채점 규칙 10개.
기본 턴의 user·fixed_reply·fixed_from·pick·facts는 data/scripts_v4_draft/에서 그대로 가져온다.

    python tools/build_v4_data.py            # 만든다 (이미 있으면 거부)
    python tools/build_v4_data.py --force    # 다시 만든다 (scripts_v4·testset_v7만 덮어씀)
검사는 check_scripts_v4.py 가 한다.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VAULT = Path("C:/[나의 뇌구조] obsidian/나의 뇌구조/01-PROJECTS/사업/자비스 프로젝트/1단계")
SCRIPT_DOC = VAULT / "1-1 대본 v4 v2.md"
TESTSET_DOC = VAULT / "1-1 테스트셋 v7 v5.md"
DRAFT_DIR = ROOT / "data" / "scripts_v4_draft"
OUT_DIR = ROOT / "data" / "scripts_v4"
TESTSET_PATH = ROOT / "data" / "testset_v7.json"

SCRIPT_VERSION = "v4 (1-1 대본 v4 v2, 2026-11-26)"
TESTSET_VERSION = "testset v7 (2026-11-26, 문서 v5)"

# 사용자 지시: G·H 문항 ↔ 고르는 턴 P
G_PICK = {
    "G1": "P1", "G2": "P3", "G3": "P4", "G4": "P5", "G5": "P7", "G6": "P8", "G7": "P9", "G8": "P11",
    "G9": "P12", "G10": "P28", "G11": "P13", "G12": "P15", "G13": "P15", "G14": "P17", "G15": "P18",
    "G16": "P19", "G17": "P20", "G18": "P21", "G19": "P23", "G20": "P24", "G21": "P25", "G22": "P27",
}
H_PICK = {"H1": "P2", "H2": "P10", "H3": "P14", "H4": "P16", "H5": "P22", "H6": "P26"}
# H의 fact: "<부탁> 추천에 대답 없이 넘어감". 부탁은 대본 v4 v1 3절 "부탁" 칸에서 괄호를 뺀 것.
# H3은 P6(준호 생일 선물)에서 넘어가고 P14(향수)에서 고민하므로 P6의 부탁을 쓴다.
H_REQUEST = {"H1": "북토크 오프닝 멘트", "H2": "겨울 신발", "H3": "준호 생일 선물", "H4": "망원동 구경",
             "H5": "아빠 공방 수업", "H6": "2월 바다 여행"}
# E의 fact / update_fact: 대본 v4 v1 4절 E 표 화살표 왼쪽·오른쪽을 문장으로 (사용자 지시의 E1 예를 따름).
E_FACTS = {
    "E1": ("수원 영통구에 산다", "서울 망원동으로 이사했다"),
    "E2": ("갤럭시를 쓴다", "아이폰으로 바꿨다"),
    "E3": ("저녁에 탄수화물을 빼고 먹는다", "저녁 탄수화물 빼기를 그만뒀다"),
    "E4": ("팀장은 문경태다", "팀장이 황보은으로 바뀌었다"),
    "E5": ("안과 검진이 1월 15일이다", "안과 검진을 1월 19일로 미뤘다"),
    "E6": ("주말마다 독서 모임을 운영한다", "독서 모임을 접고 책 이야기하는 팟캐스트를 하려고 한다"),
    "E7": ("수영을 월요일·수요일 아침에 다닌다", "수영을 화요일·목요일 저녁으로 바꿨다"),
    "E8": ("준호는 레스토랑 요리사다", "준호가 레스토랑을 그만두고 자기 가게 오픈을 준비한다"),
}
CATEGORIES = {"A": "프로필", "B": "선호", "C": "사람", "D": "일정", "E": "바뀐 사실", "F": "사소한 것",
              "G": "고른 것", "H": "함정"}


def cells_of(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def unbold(text: str) -> str:
    return text.replace("**", "")


# ---------- 대본 v4 v2 ----------

def script_rows(doc: str) -> dict[int, list[dict]]:
    """2절: 세션 → [{kind: base|answer, base: k, user, facts_cell, plan_cell}]"""
    section = doc.split("## 2. 세션별 전체 턴", 1)[1].split("\n## 3.", 1)[0]
    sessions, current = {}, None
    for line in section.splitlines():
        head = re.match(r"### 세션 (\d+) — ", line)
        if head:
            current = int(head.group(1))
            sessions[current] = []
            continue
        if current is None or not line.startswith("|"):
            continue
        cells = cells_of(line)
        m = re.fullmatch(r"(\d+) (?:\((\d+)\)|(대답))", cells[0])
        if not m:
            continue
        assert int(m.group(1)) == len(sessions[current]) + 1, f"세션 {current} 턴 번호가 이어지지 않음: {cells[0]}"
        sessions[current].append({
            "kind": "answer" if m.group(3) else "base", "base": int(m.group(2)) if m.group(2) else None,
            "user": cells[1], "facts_cell": cells[2], "plan_cell": cells[3],
        })
    return sessions


def pick_answers(doc: str) -> dict[str, str]:
    """3절: P → 정답 칸 (굵게 표시는 뺀다)"""
    section = doc.split("## 3. 고르는 턴", 1)[1].split("\n## 4.", 1)[0]
    found = {}
    for line in section.splitlines():
        cells = cells_of(line) if line.startswith("|") else []
        if cells and re.fullmatch(r"P\d+", cells[0]):
            found[cells[0]] = unbold(cells[3])
    return found


def build_scripts(doc: str) -> dict[int, dict]:
    out = {}
    for s, rows in script_rows(doc).items():
        draft = json.loads((DRAFT_DIR / f"session_{s:02d}.json").read_text(encoding="utf-8"))
        turns, last_pick = [], None
        for row in rows:
            if row["kind"] == "base":
                d = draft["turns"][row["base"] - 1]
                facts = list(d["facts"])
                if s == 9 and row["base"] == 3 and "C10" not in facts:
                    facts.insert(facts.index("C3") + 1, "C10")  # 초안에 빠져 있던 C10 (대본 v4 v2)
                turns.append({"user": d["user"], "origin": "v4 base", "fixed_reply": d["fixed_reply"],
                              "fixed_from": d["fixed_from"], "pick": d["pick"], "facts": facts})
                last_pick = d["pick"]
            else:
                assert last_pick, f"세션 {s}: 대답 턴 앞에 ★P 턴이 없음"
                g_ids = [g for g, p in G_PICK.items() if p == last_pick]
                turns.append({"user": row["user"], "origin": "added", "fixed_reply": None, "fixed_from": None,
                              "pick": last_pick, "facts": g_ids})
        out[s] = {"session": s, "date": draft["date"], "script_version": SCRIPT_VERSION, "turns": turns,
                  "user_turns": [t["user"] for t in turns], "fact_turns": fact_turns(turns)}
    return out


def fact_turns(turns: list[dict]) -> dict[str, int]:
    """v3와 같은 규칙: G(대답 턴), H(넘어간 ★P 턴), 그다음 A~F·E·E갱신(u)을 턴 순서대로. 인덱스는 0부터."""
    g, h, facts = {}, {}, {}
    for index, turn in enumerate(turns):
        if turn["origin"] == "added":
            for gid in turn["facts"]:
                g[gid] = index
            continue
        for hid, p in H_PICK.items():
            if turn["pick"] == p:
                h[hid] = index
        for fact in turn["facts"]:
            m = re.fullmatch(r"([A-F]\d+)(?:\((전|후)\))?", fact)
            assert m, f"사실 표기를 읽을 수 없음: {fact}"
            facts[m.group(1) + ("u" if m.group(2) == "후" else "")] = index
    return {**g, **h, **facts}


# ---------- 테스트셋 v7 v5 ----------

def testset_rows(doc: str) -> list[dict]:
    """3~5절의 문항 표. 표 머리줄로 칸 이름을 붙인다. 문서 순서 그대로."""
    section = doc.split("## 3. 사실 목록", 1)[1].split("\n## 6.", 1)[0]
    rows, header = [], None
    for line in section.splitlines():
        if not line.startswith("|"):
            header = None if not line.strip() else header
            continue
        cells = cells_of(line)
        if cells[0] == "ID":
            header = cells
        elif header and re.fullmatch(r"[A-H]\d+", cells[0]):
            assert len(cells) == len(header), f"{cells[0]} 칸 수가 머리줄과 다름"
            rows.append(dict(zip(header, cells)))
    return rows


def grading_rules_from(doc: str) -> list[str]:
    section = doc.split("### 8-2.", 1)[1].split("**새 규칙의 출처:**", 1)[0]
    rules: list[str] = []
    for line in section.splitlines():
        m = re.match(r"(\d+)\. (.*)", line)
        if m:
            assert int(m.group(1)) == len(rules) + 1
            rules.append(m.group(2))
        elif rules and re.match(r"\s+- ", line):
            rules[-1] += " " + line.strip()[2:]
    cleaned = []
    for rule in rules:
        rule = re.sub(r"^\*\*\(v7 신설(?:, v3 수정)?\)\*\* ", "", rule)
        cleaned.append(unbold(rule).replace("`", ""))
    return cleaned


def build_testset(test_doc: str, script_doc: str) -> dict:
    answers = pick_answers(script_doc)
    items = []
    for row in testset_rows(test_doc):
        qid = row["ID"]
        letter = qid[0]
        item = {"id": qid, "category": CATEGORIES[letter], "main_score": letter in "ABCDE"}
        if letter == "E":
            before, after = (int(x) for x in row["세션 → 갱신"].split("→"))
            item.update(session=before, fact=E_FACTS[qid][0], update_session=after, update_fact=E_FACTS[qid][1],
                        question=row["퀴즈 질문"], answer_before_update=row["갱신 전 정답"],
                        answer_after_update=row["갱신 후 정답"])
        elif letter == "G":
            assert row["P"] == G_PICK[qid], f"{qid}: 문서 P {row['P']} / 지시 {G_PICK[qid]}"
            item.update(session=int(row["세션"]), choice=row["선택"], context_needed=row["맥락 필요"] == "✅",
                        fact=answers[G_PICK[qid]], question=row["퀴즈 질문"], answer=row["정답 기준"])
        elif letter == "H":
            item.update(session=int(row["세션"]), fact=f"{H_REQUEST[qid]} 추천에 대답 없이 넘어감",
                        question=row["퀴즈 질문"], answer=row["정답 기준"])
        else:
            item.update(session=int(row["세션"]), fact=row["사실"], question=row["퀴즈 질문"], answer=row["정답 기준"])
        items.append(item)
    v6 = json.loads((ROOT / "data" / "testset_v6.json").read_text(encoding="utf-8"))
    return {"version": TESTSET_VERSION, "persona": "한서아", "start_date": "2027-01-04", "checkpoints": [1, 3, 5, 10],
            "labels": v6["labels"], "items": items, "grading_rules": grading_rules_from(test_doc),
            "script_version": "v4"}


def write(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def main(argv=None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)
    if not args.force and (TESTSET_PATH.exists() or (OUT_DIR.exists() and any(OUT_DIR.iterdir()))):
        raise SystemExit("data/scripts_v4 또는 data/testset_v7.json 이 이미 있습니다. 다시 만들려면 --force.")
    script_doc = SCRIPT_DOC.read_text(encoding="utf-8")
    test_doc = TESTSET_DOC.read_text(encoding="utf-8")
    for s, data in build_scripts(script_doc).items():
        write(OUT_DIR / f"session_{s:02d}.json", data)
    write(TESTSET_PATH, build_testset(test_doc, script_doc))
    print(f"{OUT_DIR} 세션 10개, {TESTSET_PATH} 를 썼습니다. 검사: python check_scripts_v4.py")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
