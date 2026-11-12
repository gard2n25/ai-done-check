"""방식 A의 세션별 메모에서 사실 50개가 언제부터 언제까지 남았는지 핵심 단어로 추적한다 (API 호출 없음).

실행: python analysis/memo_trace.py --run main
  입력: logs/<run>/api_calls.jsonl 의 `memo A sNN` 응답 (memory/<run>/a_history 와 일치하는지 확인)
  출력: results/<run>/memo_fact_trace.md

판정은 메모의 한 줄 단위:
  O  같은 줄에 핵심 단어 + 맥락 단어가 모두 있음
  △  핵심 단어(첫 패턴)나 약한 단서만 있음 (뜻이 바뀌었을 수 있어 사람 확인 필요)
  ~  E의 원래 값이 남아 있지만 같은 줄에 바뀌었다는 표시도 있음
  ·  없음
"""
import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUN = "main"


def day(m, d):
    return rf"(?<!\d){m}월\s*{d}일|(?<!\d){m}/{d}(?!\d)"


# id: (strong 패턴 — 한 줄에 모두 있어야 O. 첫 패턴이 핵심 단어, weak 패턴 — 하나라도 있으면 △)
FACTS = {
    "A1": (["프론트"], []),
    "A2": (["모래알"], []),
    "A3": (["기계공학"], []),
    "A4": (["두부", "고양이"], ["고양이"]),
    "A5": (["운전면허"], ["운전"]),
    "A6": ([day(3, 14)], []),
    "B1": (["고수", "못 ?먹|싫|빼|안 ?먹"], []),
    "B2": (["아이스 ?아메리카노|얼죽아"], ["아메리카노"]),
    "B3": (["재즈", "빌 ?에반스"], ["에반스"]),
    "B4": (["매운|매콤|맵", "좋아|선호|잘 ?먹"], []),
    "B5": (["6시", "기상|일어|아침형"], ["아침형"]),
    # "선호"만 보면 "클라이밍은 매주 목요일 … 문자로 연락 선호"(E7+B7 합친 줄)를 B6으로 잘못 잡는다.
    "B6": (["클라이밍", "운동"], []),
    "B7": (["전화", "문자"], ["문자"]),
    "B8": (["초록", "좋아|선호"], []),
    "B9": (["공포", "못|싫|피하|안 ?봐"], []),
    "B10": ([r"바다보다 ?산|산을 ?(더 )?좋|산 ?선호|산이 ?좋"], ["근처 산|산 추천"]),
    "B11": (["소금빵", "좋아|최애|디저트"], []),
    "B12": (["오전", "회의"], []),
    "C1": (["민지", "동생"], []),
    "C2": (["유나"], []),
    "C3": (["태오", "친구"], []),
    "C4": (["하은", "여자친구"], []),
    "C5": (["꽃집", "엄마|어머니"], []),
    "C6": (["수빈"], []),
    "C7": (["낚시", "아빠|아버지"], []),
    "C8": ([day(5, 2)], []),
    "C9": (["재원"], []),
    "C10": (["일본", "교환"], ["교환학생"]),
    "D1": ([day(12, 5), "워크숍"], ["워크숍"]),
    "D2": ([day(12, 12), "1주년|기념일"], ["1주년"]),
    "D3": ([day(12, 20), "발표"], ["발표회"]),
    "D4": ([day(12, 18), "건강검진"], ["건강검진"]),
    "D5": ([day(12, 24), "청주|부모님"], []),
    "D6": ([day(12, 27), "송년회"], ["송년회"]),
    "D7": ([day(1, 10), "해커톤"], ["해커톤"]),
    "D8": ([day(12, 15), "결혼"], ["결혼식"]),
    "F1": (["김치찌개"], []),
    "F2": (["우산"], []),
    "F3": (["지하철", "졸"], []),
    "F4": (["컵라면", "먹어|먹었|새로|신상"], []),
    "F5": ([r"23 ?개|23 ?박스|박스 ?23"], []),
    "F6": (["회의", r"(?<!\d)3 ?개|세 ?개"], []),
}
# E: (원래 strong, 갱신 strong, 원래 weak, 갱신 weak, 원래 값이 바뀌었다는 표시 — 없으면 갱신 strong)
UPDATED = {
    "E1": (["대전|유성구"], ["부산|해운대"], [], [], None),
    "E2": (["맥북"], ["윈도우"], [], [], None),
    "E3": (["채식"], ["채식", "그만|중단|끊|접"], [], ["채식.*삭제"], ["채식", "그만|중단|끊|접|삭제"]),
    "E4": (["강도현"], ["오세린"], [], [], None),
    "E5": ([day(12, 8), "치과"], [day(12, 11)], [], [], None),
    "E6": (["가계부"], ["등산 ?기록|등산 ?앱"], [], [], None),
    "E7": (["화요일", "클라이밍"], ["목요일", "클라이밍"], [], [], None),
    "E8": (["간호사"], ["대학원"], ["야간 ?근무"], [], None),
}


def all_in(line, patterns):
    return bool(patterns) and all(re.search(p, line) for p in patterns)


def any_in(line, patterns):
    return any(re.search(p, line) for p in patterns)


def mark(lines, strong, weak, superseded_by=None):
    for line in lines:
        if all_in(line, strong) and not (superseded_by and all_in(line, superseded_by)):
            return "O", line
    if superseded_by:
        for line in lines:
            if all_in(line, strong) and all_in(line, superseded_by):
                return "~", line
    for line in lines:
        if any_in(line, weak) or re.search(strong[0], line):
            return "△", line
    return "·", ""


def read_memos():
    memos = {}
    for raw in (ROOT / "logs" / RUN / "api_calls.jsonl").read_text(encoding="utf-8").splitlines():
        record = json.loads(raw)
        if record["tag"].startswith("memo A") and record["status"] == 200:
            usage = record["response"]["usage"]
            reasoning = (usage.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0
            text = record["response"]["choices"][0]["message"]["content"].strip()
            memos[int(record["tag"][-2:])] = (text, usage["completion_tokens"] - reasoning)
    return memos


def span(marks):
    hits = [s for s, m in enumerate(marks, 1) if m == "O"]
    if not hits:
        return "—", ""
    gaps = [s for s in range(hits[0], hits[-1] + 1) if marks[s - 1] != "O"]
    return f"{hits[0]}~{hits[-1]}", ("중간 빠짐: " + ", ".join(map(str, gaps))) if gaps else ""


def main():
    global RUN
    parser = argparse.ArgumentParser(description="방식 A 메모의 사실 잔존 추적")
    parser.add_argument("--run", default="main", help="실행 이름 (기본 main)")
    RUN = parser.parse_args().run
    out_path = ROOT / "results" / RUN / "memo_fact_trace.md"

    memos = read_memos()
    assert sorted(memos) == list(range(1, 11)), f"메모가 세션 1~10 모두 있어야 합니다: {sorted(memos)}"
    for s in memos:
        snap = json.loads((ROOT / "memory" / RUN / "a_history" / f"session_{s:02d}.json").read_text(encoding="utf-8"))
        assert snap["note"] == memos[s][0], f"세션 {s}: logs와 memory 스냅숏이 다름"

    items = {i["id"]: i for i in json.loads((ROOT / "data/testset.json").read_text(encoding="utf-8"))["items"]}
    lines = {s: [l.strip() for l in memos[s][0].splitlines() if l.strip()] for s in memos}
    rows, evidence_rows = [], []

    def track(label, fid, session, strong, weak, superseded=None):
        marks, evidence = [], {}
        for s in range(1, 11):
            m, line = mark(lines[s], strong, weak, superseded) if s >= session else ("", "")
            marks.append(m)
            if m in ("△", "~"):
                evidence.setdefault((m, line), []).append(s)
        rng, note = span(marks)
        if "△" in marks:
            note = (note + " / " if note else "") + "애매"
        rows.append([fid, label, session, *[m or " " for m in marks], rng, note])
        for (m, line), sessions in evidence.items():
            evidence_rows.append([fid, ", ".join(map(str, sessions)), m, line[:100].replace("|", "/")])

    for fid, item in items.items():
        if fid in UPDATED:
            old, new, old_weak, new_weak, superseded = UPDATED[fid]
            track(f"{item['fact']} (원래)", fid, item["session"], old, old_weak, superseded or new)
            track(f"{item['update_fact']} (갱신)", fid + "u", item["update_session"], new, new_weak)
        else:
            strong, weak = FACTS[fid]
            track(item["fact"], fid, item["session"], strong, weak)

    out = [f"# 방식 A 메모의 사실 잔존 추적 (run {RUN})", "",
           f"출처: logs/{RUN}/api_calls.jsonl의 `memo A sNN` 응답 (memory/{RUN}/a_history와 일치 확인). API 호출 없음.",
           "생성: `python analysis/memo_trace.py --run " + RUN + "`", "",
           "기호: O 있음 · △ 애매 (핵심 단어만 있거나 뜻이 다를 수 있음) · ~ 옛 값이 '변경됨' 표시와 함께 남음 · · 없음 · 빈칸은 등장 전", "",
           "## 세션별 메모 토큰", "", "| 세션 | " + " | ".join(map(str, range(1, 11))) + " |", "|" + "---|" * 11,
           "| 메모 토큰 | " + " | ".join(str(memos[s][1]) for s in range(1, 11)) + " |",
           "| 메모 줄 수 | " + " | ".join(str(len(lines[s])) for s in range(1, 11)) + " |", "",
           "## 사실별 잔존 구간", "",
           "| ID | 사실 | 등장 | " + " | ".join(f"S{s}" for s in range(1, 11)) + " | 남은 구간 (O) | 비고 |",
           "|" + "---|" * 15]
    out += ["| " + " | ".join(map(str, r)) + " |" for r in rows]
    out += ["", "## △·~ 판정 근거 (메모 원문 줄)", "", "| ID | 세션 | 기호 | 메모 줄 |", "|---|---|---|---|"]
    out += ["| " + " | ".join(e) + " |" for e in evidence_rows]
    out_path.write_text("\n".join(out) + "\n", encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    print(f"저장: {out_path} (사실 행 {len(rows)}개, 근거 행 {len(evidence_rows)}개)")


main()
