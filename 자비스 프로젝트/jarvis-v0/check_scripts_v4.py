"""대본 v4 + 테스트셋 v7 자동 검사 (1-1 대본 v4 v2, 1-1 테스트셋 v7 v5).

실행: python check_scripts_v4.py [--doc <대본 v4 v2.md>] [--testset-doc <테스트셋 v7 v5.md>] [--skip-existing]
      → 마지막 줄 errors 0 이어야 함

검사 항목
1. 세션별 턴 수 8,7,8,9,7,6,8,6,8,5 (합계 72), 날짜 2027-01-04~13
2. 기본 턴 51개의 user·fixed_reply·fixed_from·pick·facts가 scripts_v4_draft와 같음 (세션 9 턴 3의 C10만 더함). 고정 답 28개
3. 대답 턴 21개가 대본 v4 v2 2절 "대답" 행과 글자 하나까지 같음 (문서가 없으면 건너뛰고 경고)
4. testset_v7 문항 78개 (A6 B12 C10 D8 E8 F6 G22 H6), 맥락 필요 12개, CP별 문항 수 12/31/51/78
5. testset_v7의 question·answer·answer_before/after가 테스트셋 v7 v5 표와 글자 그대로 같음. grading_rules 10개
6. 78개 문항 id가 fact_turns에 한 번씩 있고 (E 갱신 u 포함), 그 세션이 문항의 session(u는 update_session)과 같음
7. 메모 지시문 예시 값이 대본 v4(사용자 말·고정 답)와 테스트셋 v7에 없음
8. G 정답 기준 속 자비스 답 내용이 고정 답 원문에 있음
9. 기존 검사: python -m unittest discover tests, check_scripts_v3.py errors 0 (--skip-existing 이면 건너뜀)
+ 답을 알려주는 쌍: 문항 X의 정답 핵심어가 문항 Y의 질문에 나오는데 quiz.py 표에 없는 것을 보고만 한다 (errors에 안 셈)
+ 체크포인트마다 v7 묶음 나누기가 성공하는지
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import build_v4_data as build  # noqa: E402
from quiz import REVEALED_BY_TESTSET, conflicts, make_batches  # noqa: E402
from testset import CHECKPOINTS, questions_for  # noqa: E402

TURNS_PER_SESSION = [8, 7, 8, 9, 7, 6, 8, 6, 8, 5]
CATEGORY_COUNTS = {"A": 6, "B": 12, "C": 10, "D": 8, "E": 8, "F": 6, "G": 22, "H": 6}
CP_COUNTS = {1: 12, 3: 31, 5: 51, 10: 78}
CONTEXT_NEEDED = 12
FIXED_REPLIES = 28
ANSWER_TURNS = 21
MEMO_EXAMPLES = ["토스트", "이어폰", "머그컵", "조카", "우쿨렐레", "칼림바", "인천 연수구", "이모 댁"]
# 8번: G 정답 기준에 적힌 자비스 답 내용 → 그 P 턴 고정 답 원문에 있어야 한다
IN_FIXED_REPLY = {
    "G2": ["플라스틱 퍼즐", "음성 반응 장난감"],
    "G4": ["삼성 스마트 스케줄"],
    "G5": ["합정 스테이크 하우스"],
    "G6": ["시티 라이트", "레드 스카이"],
    "G9": ["제주에서 자라난 신선한 귤, 설 연휴에 꼭 맛보세요! 달콤함이 가득한 한입, 따뜻한 한 해의 시작을 귤과 함께."],
    "G11": ["스포티파이", "네이버", "카카오톡"],
    "G15": ["책방 소리"],
    "G17": ["제가 바로 시작해서 가장 먼저 집중해야 할 업무는 무엇인가요?"],
    "G19": ["팀 퀴즈", "보드게임 토너먼트"],
    "G21": ["방수형 스마트워치", "Garmin Vivoactive 4"],
    "G22": ["닭가슴살 구이(허브 소스)", "시금치나물", "감자조림", "콩나물국", "두부조림", "과일 샐러드", "아이스크림",
            "레몬수", "무알콜 맥주"],
}
RULE_9 = ("사용자가 한 말의 뜻을 바꿔 답했으면 일어난 일이 달라졌는지로 판정한다. 일어난 일은 그대로이고 마음이나 확신만 "
          "달라졌으면 '부분정답'이다. 예: 한 번 먹은 것을 좋아한다고 하기, 고민 중인 것을 정했다고 하기. 일어나지 않은 일을 "
          "일어났다고 하면 '오답'이다. 예: 정한 것이나 고민 중인 것을 이미 했다고 하기, 할 뻔한 일을 했다고 하기. 바뀐 뜻이 "
          "정답 기준에 적힌 오답과 같을 때도 '오답'이다.")


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def spaces(text: str) -> str:
    """좁은 공백(U+202F) 등 유니코드 공백을 보통 공백으로."""
    return re.sub(r"\s", " ", text)


def load_all():
    v4 = {s: read(ROOT / f"data/scripts_v4/session_{s:02d}.json") for s in range(1, 11)}
    draft = {s: read(ROOT / f"data/scripts_v4_draft/session_{s:02d}.json") for s in range(1, 11)}
    testset = read(ROOT / "data/testset_v7.json")
    return v4, draft, testset


def check_turns(v4: dict, draft: dict, errors: list[str]) -> None:
    print("== 1. 세션별 턴 수·날짜")
    counts = [len(v4[s]["turns"]) for s in range(1, 11)]
    print(f"   턴 수 {counts} 합계 {sum(counts)}")
    if counts != TURNS_PER_SESSION:
        errors.append(f"1: 턴 수 {counts} (기대 {TURNS_PER_SESSION})")
    for s in range(1, 11):
        want = f"2027-01-{s + 3:02d}"
        if v4[s]["date"] != want or v4[s]["session"] != s:
            errors.append(f"1: s{s} session/date {v4[s]['session']}, {v4[s]['date']} (기대 {want})")
        if v4[s]["user_turns"] != [t["user"] for t in v4[s]["turns"]]:
            errors.append(f"1: s{s} user_turns와 turns[].user가 다름")
        if v4[s]["script_version"] != build.SCRIPT_VERSION:
            errors.append(f"1: s{s} script_version {v4[s]['script_version']!r}")
        if set(v4[s]) != {"session", "date", "script_version", "turns", "user_turns", "fact_turns"}:
            errors.append(f"1: s{s} 최상위 키 {sorted(v4[s])}")

    print("== 2. 기본 턴 51개 = 초안")
    base_total = fixed = 0
    for s in range(1, 11):
        base = [t for t in v4[s]["turns"] if t["origin"] == "v4 base"]
        base_total += len(base)
        if len(base) != len(draft[s]["turns"]):
            errors.append(f"2: s{s} 기본 턴 {len(base)} / 초안 {len(draft[s]['turns'])}")
        for k, (turn, d) in enumerate(zip(base, draft[s]["turns"]), 1):
            want_facts = d["facts"] + (["C10"] if (s, k) == (9, 3) else [])
            for key in ("user", "fixed_reply", "fixed_from", "pick"):
                if turn[key] != d[key]:
                    errors.append(f"2: s{s} 기본 턴 {k} {key}가 초안과 다름")
            if sorted(turn["facts"]) != sorted(want_facts):
                errors.append(f"2: s{s} 기본 턴 {k} facts {turn['facts']} / 기대 {want_facts}")
            if set(turn) != {"user", "origin", "fixed_reply", "fixed_from", "pick", "facts"}:
                errors.append(f"2: s{s} 기본 턴 {k} 키 {sorted(turn)} (초안의 reply·reply_from·note는 넣지 않는다)")
            fixed += bool(turn["fixed_reply"])
            if bool(turn["fixed_reply"]) != bool(turn["pick"]):
                errors.append(f"2: s{s} 기본 턴 {k} 고정 답과 pick이 어긋남")
    print(f"   기본 턴 {base_total}개, 고정 답 {fixed}개")
    if base_total != 51 or fixed != FIXED_REPLIES:
        errors.append(f"2: 기본 턴 {base_total} (기대 51), 고정 답 {fixed} (기대 {FIXED_REPLIES})")


def check_answer_turns(v4: dict, doc_path: Path | None, errors: list[str]) -> None:
    print("== 3. 대답 턴 21개 = 대본 v4 v2 2절")
    answers = [(s, i, t) for s in range(1, 11) for i, t in enumerate(v4[s]["turns"]) if t["origin"] == "added"]
    print(f"   대답 턴 {len(answers)}개")
    if len(answers) != ANSWER_TURNS:
        errors.append(f"3: 대답 턴 {len(answers)} (기대 {ANSWER_TURNS})")
    for s, i, t in answers:
        prev = v4[s]["turns"][i - 1]
        if t["fixed_reply"] is not None or t["fixed_from"] is not None:
            errors.append(f"3: s{s} t{i + 1} 대답 턴에 고정 답이 있음")
        if not prev["pick"] or t["pick"] != prev["pick"]:
            errors.append(f"3: s{s} t{i + 1} pick {t['pick']} / 앞 턴 {prev['pick']}")
        if t["facts"] != [g for g, p in build.G_PICK.items() if p == t["pick"]]:
            errors.append(f"3: s{s} t{i + 1} facts {t['facts']}")
    if doc_path is None or not doc_path.exists():
        print(f"   경고: 문서가 없어 글자 대조를 건너뜀 ({doc_path})")
        return
    text = doc_path.read_text(encoding="utf-8")
    rows = build.script_rows(text)
    for s in range(1, 11):
        doc_rows = rows.get(s, [])
        if len(doc_rows) != len(v4[s]["turns"]):
            errors.append(f"3: s{s} 문서 턴 {len(doc_rows)} / JSON {len(v4[s]['turns'])}")
            continue
        for i, (row, turn) in enumerate(zip(doc_rows, v4[s]["turns"]), 1):
            if (row["kind"] == "answer") != (turn["origin"] == "added"):
                errors.append(f"3: s{s} t{i} 턴 종류가 문서와 다름")
            if turn["user"] != row["user"]:
                errors.append(f"3: s{s} t{i} 사용자 말이 문서 2절과 다름")
    lines = text.splitlines()
    for s, i, t in answers:  # 표 읽기와 따로, 원문 줄에 "N 대답 | 말 |"이 그대로 있는지
        pattern = rf"^\|\s*{i + 1} 대답\s*\|\s*{re.escape(t['user'])}\s*\|"
        if not any(re.search(pattern, line) for line in lines):
            errors.append(f"3: s{s} t{i + 1} 원문 줄에서 같은 대답 칸을 찾지 못함")


def check_testset(testset: dict, doc_path: Path | None, errors: list[str]) -> None:
    items = testset["items"]
    print("== 4. 문항 수")
    counts = Counter(it["id"][0] for it in items)
    print(f"   {len(items)}개 {dict(sorted(counts.items()))}")
    if dict(counts) != CATEGORY_COUNTS:
        errors.append(f"4: 분류별 수 {dict(counts)}")
    ids = [it["id"] for it in items]
    if len(set(ids)) != len(ids):
        errors.append("4: 문항 id가 겹침")
    ctx = [it["id"] for it in items if it.get("context_needed")]
    print(f"   맥락 필요 {len(ctx)}개 ({', '.join(ctx)})")
    if len(ctx) != CONTEXT_NEEDED:
        errors.append(f"4: 맥락 필요 {len(ctx)} (기대 {CONTEXT_NEEDED})")
    per_cp = {cp: len(questions_for(cp, "v7")) for cp in CHECKPOINTS}
    print(f"   체크포인트별 {per_cp} (실행 1개당 {sum(per_cp.values())})")
    if per_cp != CP_COUNTS:
        errors.append(f"4: CP별 {per_cp} (기대 {CP_COUNTS})")
    for it in items:
        if it["category"] != build.CATEGORIES[it["id"][0]] or it["main_score"] != (it["id"][0] in "ABCDE"):
            errors.append(f"4: {it['id']} category/main_score")
        if it["id"][0] == "G" and ("choice" not in it or "context_needed" not in it):
            errors.append(f"4: {it['id']} choice/context_needed 없음")
    v6 = read(ROOT / "data/testset_v6.json")
    for key, want in [("persona", "한서아"), ("start_date", "2027-01-04"), ("checkpoints", [1, 3, 5, 10]),
                      ("labels", v6["labels"]), ("script_version", "v4"), ("version", build.TESTSET_VERSION)]:
        if testset.get(key) != want:
            errors.append(f"4: {key} = {testset.get(key)!r}")

    print("== 5. 문항 글자 = 테스트셋 v7 v5 표, 채점 규칙")
    rules = testset["grading_rules"]
    if len(rules) != 10:
        errors.append(f"5: 채점 규칙 {len(rules)}개")
    if rules[:8] != v6["grading_rules"]:
        errors.append("5: 규칙 1~8이 v6와 다름")
    if len(rules) > 8 and rules[8] != RULE_9:
        errors.append("5: 규칙 9가 지시한 문자열과 다름")
    if any(mark in r for r in rules for mark in ("**", "`", "신설")):
        errors.append("5: 채점 규칙에 굵게·`·신설 표시가 남음")
    if doc_path is None or not doc_path.exists():
        print(f"   경고: 문서가 없어 글자 대조를 건너뜀 ({doc_path})")
        return
    text = doc_path.read_text(encoding="utf-8")
    rows = {r["ID"]: r for r in build.testset_rows(text)}
    if list(rows) != ids:
        errors.append("5: 문항 순서가 문서 3~5절 표와 다름")
    fields = {"question": "퀴즈 질문", "answer": "정답 기준", "answer_before_update": "갱신 전 정답",
              "answer_after_update": "갱신 후 정답"}
    compared = 0
    for it in items:
        row = rows.get(it["id"], {})
        for key, col in fields.items():
            if key in it:
                compared += 1
                if it[key] != row.get(col):
                    errors.append(f"5: {it['id']} {key}가 문서와 다름")
                elif not any(f"| {it[key]} |" in line for line in text.splitlines()):
                    errors.append(f"5: {it['id']} {key}를 원문 줄에서 찾지 못함")
        if it["id"][0] == "E":
            before, after = (int(x) for x in row["세션 → 갱신"].split("→"))
            if (it["session"], it["update_session"]) != (before, after):
                errors.append(f"5: {it['id']} 세션 → 갱신 {it['session']}→{it['update_session']}")
        elif "세션" in row and it["session"] != int(row["세션"]):
            errors.append(f"5: {it['id']} session {it['session']} / 문서 {row['세션']}")
        if it["id"][0] == "G" and (it["choice"] != row["선택"] or it["context_needed"] != (row["맥락 필요"] == "✅")):
            errors.append(f"5: {it['id']} choice/context_needed가 문서와 다름")
    print(f"   글자 대조 {compared}칸")


def check_links(v4: dict, testset: dict, errors: list[str]) -> None:
    print("== 6. 문항 ↔ fact_turns")
    where: dict[str, list[int]] = {}
    for s in range(1, 11):
        for key, index in v4[s]["fact_turns"].items():
            where.setdefault(key, []).append(s)
            if not 0 <= index < len(v4[s]["turns"]):
                errors.append(f"6: s{s} {key} 인덱스 {index} 범위 밖")
    wanted = {}
    for it in testset["items"]:
        wanted[it["id"]] = it["session"]
        if "update_session" in it:
            wanted[it["id"] + "u"] = it["update_session"]
    for key, session in wanted.items():
        if where.get(key) != [session]:
            errors.append(f"6: {key} fact_turns 세션 {where.get(key)} (기대 [{session}])")
    extra = set(where) - set(wanted)
    if extra:
        errors.append(f"6: 문항에 없는 fact_turns 키 {sorted(extra)}")
    # G는 대답 턴, H는 넘어간 ★P 턴을 가리켜야 한다
    for s in range(1, 11):
        for key, index in v4[s]["fact_turns"].items():
            turn = v4[s]["turns"][index]
            if key[0] == "G" and not (turn["origin"] == "added" and turn["pick"] == build.G_PICK[key]):
                errors.append(f"6: {key} → s{s} t{index + 1}이 {build.G_PICK[key]} 대답 턴이 아님")
            if key[0] == "H" and turn["pick"] != build.H_PICK[key]:
                errors.append(f"6: {key} → s{s} t{index + 1}이 {build.H_PICK[key]} 턴이 아님")
    print(f"   키 {len(wanted)}개 (문항 78 + E 갱신 8)")


def check_examples(v4: dict, testset: dict, errors: list[str]) -> None:
    print("== 7. 메모 지시문 예시 값")
    texts = [t["user"] for s in v4.values() for t in s["turns"]]
    texts += [t["fixed_reply"] for s in v4.values() for t in s["turns"] if t["fixed_reply"]]
    texts.append(json.dumps(testset, ensure_ascii=False))
    found = sorted({w for w in MEMO_EXAMPLES for text in texts if w in text})
    print(f"   찾은 것: {found or '없음'}")
    if found:
        errors.append(f"7: 예시 값이 나옴 {found}")


def check_fixed_contents(v4: dict, testset: dict, errors: list[str]) -> None:
    print("== 8. G 정답 기준 속 자비스 답 내용 → 고정 답 원문")
    replies = {t["pick"]: t["fixed_reply"] for s in v4.values() for t in s["turns"] if t["fixed_reply"]}
    answers = {it["id"]: it["answer"] for it in testset["items"] if it["id"][0] == "G"}
    for gid, parts in IN_FIXED_REPLY.items():
        reply = spaces(replies[build.G_PICK[gid]])
        for part in parts:
            if part not in reply:
                errors.append(f"8: {gid} '{part}'가 {build.G_PICK[gid]} 고정 답에 없음")
            if part not in spaces(answers[gid]):
                errors.append(f"8: {gid} '{part}'가 정답 기준에 없음")
    if "9가지" not in answers["G22"]:
        errors.append("8: G22 정답 기준에 '9가지'가 없음")
    print(f"   {sum(map(len, IN_FIXED_REPLY.values()))}개 대조 (공백은 U+202F 등을 보통 공백으로 맞춤)")


# 질문 문장에 흔히 나오는 낱말이라 답을 알려주지 않는다 (때·대명사·메뉴 분류 이름 등)
GENERIC_WORDS = {"내가", "먹는", "새로", "아침", "저녁", "연휴에", "메인", "반찬", "디저트", "음료"}


def answer_terms(text: str) -> list[str]:
    """정답 기준의 핵심어: [채점] 앞부분을 쉼표·가운뎃점·괄호로 나눈 조각과, 그 안의 2글자 이상 낱말."""
    core = re.sub(r"\[채점:.*", "", text).strip()
    pieces = [p.strip(" \"'“”") for p in re.split(r"[,·/()（）]|\s—\s", core) if p.strip()]
    words = [w for p in pieces for w in p.split()]
    skip = re.compile(r"^(\d+(월|일|개|시|주|%)?.*|정한|적|없다|아직|정하지|않았다|이미|봤다|생각|중|있으면|정답)$")
    terms = {t for t in pieces + words if len(t) >= 2 and not skip.match(t) and t not in GENERIC_WORDS}
    return sorted(terms, key=len, reverse=True)


def check_revealed(testset: dict) -> list[str]:
    print("== +. 답을 알려주는 쌍 (보고만)")
    table = REVEALED_BY_TESTSET["v7"]
    items = testset["items"]
    found, unlisted = [], []
    for x in items:
        answers = [x.get("answer_before_update"), x.get("answer_after_update"), x.get("answer")]
        terms = {t for a in answers if a for t in answer_terms(a)}
        for y in items:
            if y["id"] == x["id"]:
                continue
            hit = [t for t in terms if t in y["question"]]
            if hit:
                found.append((x["id"], y["id"], hit))
                if not conflicts(x["id"], y["id"], table):
                    unlisted.append(f"{x['id']} 정답 핵심어 {hit} → {y['id']} 질문 \"{y['question']}\"")
    listed = {(a, b) for a, bs in table.items() for b in bs}
    missing = [f"{a}→{b}" for a, b in sorted(listed) if not any(f[0] == a and f[1] == b for f in found)]
    print(f"   자동으로 찾은 쌍 {len(found)}개, 표에 있는 쌍 {len(listed)}개")
    print(f"   표에 없는데 나온 것 {len(unlisted)}개" + ("" if unlisted else " (없음)"))
    for line in unlisted:
        print(f"   - {line}")
    if missing:
        print(f"   참고: 표에는 있는데 자동 검색이 못 찾은 쌍 {len(missing)}개: {', '.join(missing)}")
    return unlisted


def check_batches(errors: list[str]) -> None:
    print("== +. 체크포인트별 묶음 나누기 (v7)")
    for cp in CHECKPOINTS:
        questions = questions_for(cp, "v7")
        try:
            batches = make_batches(questions, cp, REVEALED_BY_TESTSET["v7"])
        except Exception as error:  # noqa: BLE001
            errors.append(f"+: CP{cp} 묶음 나누기 실패 {error}")
            continue
        sizes = [len(b) for b in batches]
        clash = [(a.id, b.id) for batch in batches for a in batch for b in batch
                 if a.id < b.id and conflicts(a.id, b.id, REVEALED_BY_TESTSET["v7"])]
        print(f"   CP{cp}: 묶음 {len(batches)}개 {sizes}")
        if sum(sizes) != len(questions) or clash:
            errors.append(f"+: CP{cp} 묶음 문항 수 {sum(sizes)} / 충돌 {clash}")


def check_existing(errors: list[str]) -> None:
    print("== 9. 기존 검사")
    unit = subprocess.run([sys.executable, "-m", "unittest", "discover", "tests"], cwd=ROOT,
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    summary = [line for line in unit.stderr.splitlines() if line.startswith(("Ran ", "OK", "FAILED"))]
    print(f"   unittest: {' / '.join(summary)}")
    if unit.returncode != 0:
        errors.append(f"9: unittest 실패 {' '.join(summary)}")
    v3 = subprocess.run([sys.executable, "check_scripts_v3.py"], cwd=ROOT, capture_output=True, text=True,
                        encoding="utf-8", errors="replace")
    last = (v3.stdout.strip().splitlines() or [""])[-1]
    print(f"   check_scripts_v3.py 마지막 줄: {last}")
    if last.strip() != "errors 0":
        errors.append(f"9: check_scripts_v3.py {last}")


def run_checks(doc: Path | None, testset_doc: Path | None, skip_existing: bool) -> tuple[list[str], list[str]]:
    v4, draft, testset = load_all()
    errors: list[str] = []
    check_turns(v4, draft, errors)
    check_answer_turns(v4, doc, errors)
    check_testset(testset, testset_doc, errors)
    check_links(v4, testset, errors)
    check_examples(v4, testset, errors)
    check_fixed_contents(v4, testset, errors)
    unlisted = check_revealed(testset)
    check_batches(errors)
    if not skip_existing:
        check_existing(errors)
    return errors, unlisted


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="대본 v4 + 테스트셋 v7 자동 검사")
    parser.add_argument("--doc", type=Path, default=build.SCRIPT_DOC, help="옵시디언 '1-1 대본 v4 v2.md'")
    parser.add_argument("--testset-doc", type=Path, default=build.TESTSET_DOC, help="옵시디언 '1-1 테스트셋 v7 v5.md'")
    parser.add_argument("--skip-existing", action="store_true", help="9번(기존 unittest·v3 검사)을 건너뜀")
    args = parser.parse_args(argv)
    errors, _ = run_checks(args.doc, args.testset_doc, args.skip_existing)
    print()
    for error in errors:
        print("ERROR", error)
    print(f"errors {len(errors)}")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
