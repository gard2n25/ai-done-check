"""대본 v3 자동 검사 (0단계 대본 v3 문서 4-2절).

실행: python check_scripts_v3.py [--doc "<옵시디언>/0단계 대본 v3.md"]  → 마지막 줄 errors 0 이어야 함

검사 항목
1. v2 검사 전부 (check_scripts.py). 예외: "두부"는 세션 3에서 "두부 스테이크"로만 허용
2. 세션별 턴 수 8, 7, 9, 7, 9, 7, 7, 9, 9, 6 (합계 78)
3. 원래 사용자 말 60개가 대본 v2와 글자 하나까지 같은지
4. 고정 답 22개가 results/main/conversations/A 의 해당 턴과 글자 하나까지 같은지
5. 새 턴 18개가 작업 명세(tools/build_v3_data.py SPEC)와 같은지. --doc 을 주면 문서 표와도 대조
6. G·H 문항이 배정된 턴에 연결되어 있는지 (G: 새 턴, H: 넘어간 고정 답 턴)
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "tools"))

import check_scripts  # noqa: E402
from build_v3_data import SPEC  # noqa: E402

TURNS_PER_SESSION = [8, 7, 9, 7, 9, 7, 7, 9, 9, 6]
EXEMPT = {("두부", 3): "두부 스테이크"}


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def doc_new_turns(doc_path: Path) -> dict[tuple[int, int], str]:
    """문서 2절 표에서 '추가' 턴: (세션, 턴 번호) → 사용자 발화 (⏎ = 줄바꿈)."""
    found, session = {}, None
    for line in doc_path.read_text(encoding="utf-8").splitlines():
        m = re.match(r"### 세션 (\d+) ", line)
        if m:
            session = int(m.group(1))
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if session and len(cells) >= 5 and cells[0].isdigit() and cells[1] == "추가":
            found[(session, int(cells[0]))] = cells[2].replace("⏎", "\n")
    return found


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="대본 v3 자동 검사")
    parser.add_argument("--doc", type=Path, help="옵시디언 '0단계 대본 v3.md' 경로 (주면 새 턴을 문서 표와도 대조)")
    args = parser.parse_args()

    v3 = check_scripts.load(str(ROOT / "data/scripts_v3/session_*.json"))
    v2 = check_scripts.load(str(ROOT / "data/scripts/session_*.json"))
    testset = {it["id"]: it for it in read(ROOT / "data/testset_v4.json")["items"]}
    errors = []

    print("== 1. v2 검사 (예외: 세션 3 '두부 스테이크')")
    v2_errors = check_scripts.check(v3, exempt=EXEMPT)
    if v2_errors:
        errors.append(f"v2 검사 오류 {v2_errors}건")

    counts = [len(v3[s]["turns"]) for s in range(1, 11)]
    if counts != TURNS_PER_SESSION:
        errors.append(f"턴 수 {counts} != {TURNS_PER_SESSION}")
    for s in range(1, 11):
        if v3[s]["user_turns"] != [t["user"] for t in v3[s]["turns"]]:
            errors.append(f"s{s}: user_turns와 turns[].user가 다름")

    original = fixed = added = 0
    spec = {(s, t): (w, text, choice, ids) for s, t, w, text, choice, ids in SPEC}
    added_by_spec, links = {}, {}
    for s in range(1, 11):
        main = read(ROOT / f"results/main/conversations/A/session_{s:02d}.json")["turns"]
        turns = v3[s]["turns"]
        for i, turn in enumerate(turns):
            if turn["origin"].startswith("v2 t"):
                t = int(turn["origin"][4:])
                original += 1
                if turn["user"] != v2[s]["user_turns"][t - 1]:
                    errors.append(f"s{s} 턴{i + 1}: 원래 사용자 말이 v2 t{t}와 다름")
                want = spec.get((s, t))
                if want:
                    fixed += 1
                    if turn["fixed_reply"] != main[t - 1]["assistant"]:
                        errors.append(f"s{s} 턴{i + 1}: 고정 답이 main 대화 t{t}와 다름")
                    w, text, choice, ids = want
                    if text is None:
                        for fid in ids:
                            links[fid] = (s, i)
                    else:
                        nxt = turns[i + 1] if i + 1 < len(turns) else {}
                        if nxt.get("origin") != "added":
                            errors.append(f"s{s} 턴{i + 1}: 고정 답 뒤에 새 턴이 없음 (작업표 {w})")
                        else:
                            added_by_spec[(s, i + 2)] = text
                            if nxt["user"] != text:
                                errors.append(f"s{s} 턴{i + 2}: 새 턴이 명세와 다름 (작업표 {w})")
                            for fid in ids:
                                links[fid] = (s, i + 1)
                elif turn["fixed_reply"]:
                    errors.append(f"s{s} 턴{i + 1}: 명세에 없는 고정 답")
            elif turn["origin"] == "added":
                added += 1
            else:
                errors.append(f"s{s} 턴{i + 1}: 알 수 없는 origin {turn['origin']!r}")

    print(f"== 2~5. 턴 {sum(counts)} (원래 {original}, 새 {added}), 고정 답 {fixed}")
    for name, got, want in (("원래 턴", original, 60), ("새 턴", added, 18), ("고정 답", fixed, 22), ("전체 턴", sum(counts), 78)):
        if got != want:
            errors.append(f"{name} {got}개 != {want}")

    if args.doc:
        from_doc = doc_new_turns(args.doc)
        if from_doc != added_by_spec:
            for key in sorted(set(from_doc) | set(added_by_spec)):
                if from_doc.get(key) != added_by_spec.get(key):
                    errors.append(f"s{key[0]} 턴{key[1]}: 문서 {from_doc.get(key)!r} / 파일 {added_by_spec.get(key)!r}")
        print(f"   문서 표의 새 턴 {len(from_doc)}개와 대조")

    gh = sorted((fid for fid in testset if fid[0] in "GH"), key=lambda x: (x[0], int(x[1:])))
    for fid in gh:
        s, idx = links.get(fid, (None, None))
        if s is None:
            errors.append(f"{fid}: 명세에 연결된 턴 없음")
            continue
        if v3[s]["fact_turns"].get(fid) != idx:
            errors.append(f"{fid}: fact_turns {v3[s]['fact_turns'].get(fid)} != 배정된 턴 {idx} (세션 {s})")
        if testset[fid]["session"] != s:
            errors.append(f"{fid}: 테스트셋 세션 {testset[fid]['session']} != 대본 세션 {s}")
        mapped = [n for n in v3 if fid in v3[n]["fact_turns"]]
        if mapped != [s]:
            errors.append(f"{fid}: 여러 세션에 연결됨 {mapped}")
    print(f"== 6. G·H {len(gh)}개 연결 확인")

    for e in errors:
        print("ERROR", e)
    print("errors", len(errors))
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
