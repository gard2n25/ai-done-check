"""방식 A의 세션별 메모에서 사실 50개가 언제부터 언제까지 남았는지 핵심 단어로 추적한다 (API 호출 없음).

실행: python analysis/memo_trace.py --run main
  입력: logs/<run>/api_calls.jsonl 의 `memo <방식> sNN` 응답 (memory/<run>/a_history 와 일치하는지 확인)
        방식(memo_variant)과 테스트셋 버전은 results/<run>/config.json 에서 읽는다 (없으면 A, v3)
  출력: results/<run>/memo_fact_trace.md
  테스트셋 v4이면 G(고른 것) 19개도 추적한다. H(함정)는 사실이 아니라 추적하지 않는다.
  다른 스크립트는 trace(run)으로 결과를 받아 쓴다 (analysis/compare_variants.py).

판정은 메모의 한 줄 단위:
  O  같은 줄에 핵심 단어 + 맥락 단어가 모두 있음
  △  핵심 단어(첫 패턴)나 약한 단서만 있음 (뜻이 바뀌었을 수 있어 사람 확인 필요)
  ~  E의 원래 값이 남아 있지만 같은 줄에 바뀌었다는 표시도 있음
  ·  없음
"""
import argparse
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def out_root() -> Path:
    """logs/·memory/·results/ 위치. 테스트는 JARVIS_DATA_ROOT로 바꾼다 (config.Run과 같은 규칙)."""
    return Path(os.environ.get("JARVIS_DATA_ROOT", ROOT))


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
    # G (테스트셋 v4): 사용자가 고르거나 거절한 것. 첫 패턴이 핵심 단어다.
    "G1": (["쌀국수", "먹을래|먹기로|먹겠|땡|당기|정함|결정|선택"], []),
    "G2": (["파프리카|라임", "고수"], ["파프리카|라임"]),
    "G3": (["스파|마사지", "1주년|선물|여자친구|하기로|결정|선택"], []),
    "G4": (["쿠크스|세이즈|부시|아르티크", "번갈아|들어|듣기로|듣는"], []),
    "G5": (["두부 ?스테이크", "먹기로|먹을|먹겠|결정|선택|레시피"], []),
    "G6": (["다크 ?초콜릿", "견과"], ["견과"]),
    "G7": (["이번 ?달 ?수입"], []),
    "G8": (["비빔면", "먹어 ?볼|먹기로|계획|예정|아직"], []),
    "G9": (["기억에 ?남"], ["실용"]),
    "G10": (["기차", "청주|24일|예약"], []),
    "G11": (["블레이드 ?러너", "보기로|볼|시청|결정|선택"], []),
    "G12": (["인터스텔라", "봤|본 ?적|이미"], []),
    "G13": (["생일 ?이벤트|이벤트", "거절|안 ?정|미정|아직|보류"], []),
    "G14": (["삼겹살"], []),
    "G15": (["등산", "지도|GPS|고도|피트니스|랭킹|첨부"], []),
    "G16": (["회색|베이지|청록|노랑"], []),
    "G17": (["기여|역할", "1:1|팀장|질문"], []),
    "G18": (["민지", "알아서|챙겼|챙길"], []),
    "G19": (["퀴즈", "스피드 ?토크"], ["스피드 ?토크"]),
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


def run_settings(run: str) -> tuple[str, str]:
    path = out_root() / "results" / run / "config.json"
    settings = json.loads(path.read_text(encoding="utf-8"))["settings"] if path.exists() else {}
    return settings.get("memo_variant", "A"), settings.get("testset_version", "v3")


def m_settings(run: str) -> str | None:
    """기억 M 실행이면 m_variant (M1·M2), 아니면 None."""
    path = out_root() / "results" / run / "config.json"
    settings = json.loads(path.read_text(encoding="utf-8"))["settings"] if path.exists() else {}
    return settings.get("m_variant", "M1") if settings.get("memory_type", "A") == "M" else None


def read_m_memories(run: str, variant: str):
    """기억 M의 세션별 스냅숏을 자비스에게 보여주는 형식으로 바꾼다 (본문, 메모 AI 답 토큰)."""
    sys.path.insert(0, str(ROOT))
    from memory_m import render
    memos = {}
    for s in range(1, 11):
        path = out_root() / "memory" / run / "m_history" / f"session_{s:02d}.json"
        if path.exists():
            snap = json.loads(path.read_text(encoding="utf-8"))
            memos[s] = (render(snap["lines"], variant), snap["tokens"])
    return memos


def read_memos(run: str, variant: str):
    """세션별 최종 메모 (본문, 토큰). 로그의 마지막 성공 응답(붕괴 방지로 다시 요청했으면 try2·try3)을 읽고,
    memory 스냅숏과 같은지 확인한다. 3번 다 붕괴해 코드로 합친 메모는 로그에 없으므로 스냅숏을 쓴다."""
    tag = re.compile(rf"memo {re.escape(variant)} s(\d\d)(?: try\d)?$")
    memos = {}
    for raw in (out_root() / "logs" / run / "api_calls.jsonl").read_text(encoding="utf-8").splitlines():
        record = json.loads(raw)
        match = tag.match(record["tag"])
        if match and record["status"] == 200:
            usage = record["response"]["usage"]
            reasoning = (usage.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0
            text = record["response"]["choices"][0]["message"]["content"].strip()
            memos[int(match.group(1))] = (text, usage["completion_tokens"] - reasoning)
    for s in list(memos):
        snap = json.loads((out_root() / "memory" / run / "a_history" / f"session_{s:02d}.json").read_text(encoding="utf-8"))
        if (snap.get("collapse_guard") or {}).get("collapse_fallback"):
            memos[s] = (snap["note"], snap["tokens"])
    return memos


def span(marks):
    hits = [s for s, m in enumerate(marks, 1) if m == "O"]
    if not hits:
        return "—", ""
    gaps = [s for s in range(hits[0], hits[-1] + 1) if marks[s - 1] != "O"]
    return f"{hits[0]}~{hits[-1]}", ("중간 빠짐: " + ", ".join(map(str, gaps))) if gaps else ""


def trace(run: str) -> dict:
    """세션별 메모를 읽어 사실마다 세션 1~10의 기호를 매긴다.
    돌려주는 것: variant, testset_version, memos {세션: (본문, 토큰)}, lines, rows(표), evidence_rows,
    marks {ID 또는 IDu: (등장 세션, 카테고리, [S1..S10 기호])}"""
    variant, version = run_settings(run)
    m_variant = m_settings(run)
    if m_variant:  # 기억 M (1단계): 자비스가 보는 기억(current 줄을 묶은 글)을 메모 자리에 놓고 같은 기준으로 센다
        variant, memos = m_variant, read_m_memories(run, m_variant)
    else:
        memos = read_memos(run, variant)
    assert sorted(memos) == list(range(1, 11)), f"메모가 세션 1~10 모두 있어야 합니다: {sorted(memos)}"
    for s in memos if not m_variant else ():
        snap = json.loads((out_root() / "memory" / run / "a_history" / f"session_{s:02d}.json").read_text(encoding="utf-8"))
        assert snap["note"] == memos[s][0], f"세션 {s}: logs와 memory 스냅숏이 다름"

    testset_file = {"v3": "testset.json", "v4": "testset_v4.json", "v5": "testset_v5.json", "v6": "testset_v6.json"}[version]
    items = {i["id"]: i for i in json.loads((ROOT / "data" / testset_file).read_text(encoding="utf-8"))["items"]
             if i["category"] != "함정"}
    lines = {s: [l.strip() for l in memos[s][0].splitlines() if l.strip()] for s in memos}
    rows, evidence_rows, marks_by_id = [], [], {}

    def track(label, fid, session, category, strong, weak, superseded=None):
        marks, evidence = [], {}
        for s in range(1, 11):
            m, line = mark(lines[s], strong, weak, superseded) if s >= session else ("", "")
            marks.append(m)
            if m in ("△", "~"):
                evidence.setdefault((m, line), []).append(s)
        marks_by_id[fid] = (session, category, marks)
        rng, note = span(marks)
        if "△" in marks:
            note = (note + " / " if note else "") + "애매"
        rows.append([fid, label, session, *[m or " " for m in marks], rng, note])
        for (m, line), sessions in evidence.items():
            evidence_rows.append([fid, ", ".join(map(str, sessions)), m, line[:100].replace("|", "/")])

    for fid, item in items.items():
        if fid in UPDATED:
            old, new, old_weak, new_weak, superseded = UPDATED[fid]
            track(f"{item['fact']} (원래)", fid, item["session"], item["category"], old, old_weak, superseded or new)
            track(f"{item['update_fact']} (갱신)", fid + "u", item["update_session"], item["category"], new, new_weak)
        else:
            strong, weak = FACTS[fid]
            track(item["fact"], fid, item["session"], item["category"], strong, weak)
    return {"run": run, "variant": variant, "testset_version": version, "memos": memos, "lines": lines,
            "rows": rows, "evidence_rows": evidence_rows, "marks": marks_by_id}


def first_day(result: dict) -> dict[str, str]:
    """사실이 처음 나온 세션 직후 메모의 기호 (E는 원래 값 기준). 갱신 행(IDu)은 뺀다."""
    return {fid: marks[session - 1] for fid, (session, _, marks) in result["marks"].items() if not fid.endswith("u")}


def render(result: dict) -> str:
    run, memos, lines, rows, evidence_rows = (result[k] for k in ("run", "memos", "lines", "rows", "evidence_rows"))
    out = [f"# 방식 A 메모의 사실 잔존 추적 (run {run})", "",
           f"출처: logs/{run}/api_calls.jsonl의 `memo {result['variant']} sNN` 응답 (memory/{run}/a_history와 일치 확인). API 호출 없음.",
           "생성: `python analysis/memo_trace.py --run " + run + "`", "",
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
    return "\n".join(out) + "\n"


def main():
    parser = argparse.ArgumentParser(description="방식 A 메모의 사실 잔존 추적")
    parser.add_argument("--run", default="main", help="실행 이름 (기본 main)")
    run = parser.parse_args().run
    result = trace(run)
    out_path = out_root() / "results" / run / "memo_fact_trace.md"
    out_path.write_text(render(result), encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    print(f"저장: {out_path} (사실 행 {len(result['rows'])}개, 근거 행 {len(result['evidence_rows'])}개)")


if __name__ == "__main__":
    main()
