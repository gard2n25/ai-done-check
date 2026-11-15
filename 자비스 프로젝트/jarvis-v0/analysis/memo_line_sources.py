"""세션 N 메모(방식 A)의 각 줄이 사용자 발화와 자비스 답 중 어디서 왔는지 단어 대조로 분류한다 (API 호출 없음).

실행: python analysis/memo_line_sources.py --run main --session 10
  입력: logs/<run>/api_calls.jsonl 의 `chat A sNN tK` (요청의 마지막 user 메시지 = 사용자 발화, 응답 = 자비스 답)
        과 `memo A sNN` 응답 (해당 세션 직후 메모)
  출력: results/<run>/memo_s<N>_sources.md

분류 (메모 줄의 어절마다 가장 긴 접두어(2글자 이상)를 대화에서 찾는다):
  U  사용자 발화에 있는 단어 (자비스 답에도 있을 수 있음)
  A  자비스 답에만 있는 단어
  줄 분류: ① U만 · ② A만 · ③ U와 A 둘 다 · ④ 둘 다 없음(모델이 새로 쓴 표현)
흔한 단어(STOP)는 출처 판단에서 뺀다. 자동 분류이므로 사람 검토 결과는 OVERRIDES에 이유와 함께 적는다.
"""
import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

STOP = {
    "오늘", "예정", "추천", "필요", "준비", "가능", "사용", "방법", "내용", "기능", "정리", "계획", "작성",
    "아이디어", "선물", "그리고", "하고", "있음", "위해", "좋은", "같은", "시간", "요즘", "매일", "함께",
    "중", "및", "등", "또는", "이후", "전", "후", "때", "할", "것", "수", "더", "잘", "꼭", "→",
}

# 사람 판정 (run main, 세션 10 메모 기준, 2026-11-12). 단어 대조는 근거 표시용이고 분류는 이 표를 따른다.
# ① 줄의 정보가 모두 사용자 발화에 있음 (사용자가 부탁한 일 포함)
# ② 사용자 몫은 요청 주제 단어뿐이고 정보는 자비스 답에만 있음
# ③ 사용자가 말한 사실(날짜·사람·상태)에 자비스 답 내용이 덧붙음
OVERRIDES: dict[int, tuple[str, str]] = {
    1: ("①", ""), 2: ("①", "정리 계획 = 사용자의 '정리하느라 죽겠다'"), 3: ("①", ""), 4: ("①", ""),
    5: ("③", "워크숍 날짜(사용자) + 챙길 물건(자비스)"),
    6: ("①", ""),
    7: ("②", "산책 코스는 자비스 추천, 유성구 거주 사실은 빠짐"),
    8: ("①", ""),
    9: ("②", "메뉴는 자비스 추천, 고수 못 먹음·채식 사실은 빠짐"),
    10: ("①", ""), 11: ("①", ""), 12: ("①", ""), 13: ("①", ""),
    14: ("③", "맥북·배터리·윈도우 교체(사용자) + 세팅 순서(자비스)"),
    15: ("①", ""),
    16: ("③", "12월 12일 1주년(사용자) + 선물 목록(자비스)"),
    17: ("①", ""),
    18: ("②", "1:1 질문 목록은 자비스 답"),
    19: ("②", "학습 순서는 자비스 답, 기계공학 전향 사실은 빠짐"),
    20: ("②", "연주자 목록은 자비스 답, 빌 에반스 선호는 빠짐"),
    21: ("③", "여자친구 하은·야간 근무(사용자) + 간식 목록(자비스)"),
    22: ("③", "치과 날짜와 변경(사용자) + 리마인드 문구(자비스)"),
    23: ("②", "물어볼 내용은 자비스 답"),
    24: ("③", "가계부 → 등산 기록 앱 전환(사용자) + 기능 목록(자비스)"),
    25: ("②", "홍보 문구는 자비스 답, '엄마가 운영' 사실은 빠짐"),
    26: ("②", "제품 추천은 자비스 답, 새 컵라면을 먹어봤다는 사실은 빠짐"),
    27: ("②", "피드백 요령은 자비스 답, 디자이너 유나는 빠짐"),
    28: ("③", "민지 발표회 12월 20일(사용자) + 선물 목록(자비스)"),
    29: ("②", "스트레칭은 자비스 답, '제일 좋아하는 운동' 사실은 빠짐"),
    30: ("③", "12월 24일 청주 부모님 댁(사용자) + 기차 안내(자비스)"),
    31: ("③", "12월 18일 건강검진(사용자) + 주의사항(자비스)"),
    32: ("②", "영화 목록은 자비스 답, 공포를 못 본다는 사실은 빠짐"),
    33: ("②", "선물 목록은 자비스 답, 아빠 취미가 낚시라는 사실은 주제로만 남음"),
    34: ("①", ""), 35: ("①", ""), 36: ("①", ""), 37: ("①", ""), 38: ("①", ""),
    39: ("③", "오늘 간식 소금빵(사용자, '제일 좋아하는'은 빠짐) + 먹는 법(자비스)"),
    40: ("③", "앱 메인 색 짙은 초록(사용자, '내가 좋아하는'은 빠짐) + 보조 색(자비스)"),
    41: ("②", "연습법은 자비스 답, 친구 재원은 빠짐"),
    42: ("①", ""),
    43: ("③", "12월 27일 송년회(사용자) + 게임 제안(자비스)"),
    44: ("②", "오륙산은 자비스 추천, 바다보다 산을 좋아한다는 사실은 빠짐"),
    45: ("①", ""),
    46: ("③", "오늘 저녁에 해보겠다(사용자) + '포모도로'라는 이름(자비스)"),
}


def words(text: str) -> list[str]:
    return re.findall(r"[0-9A-Za-z가-힣#]+(?:[.:/][0-9]+)?", text)


def source_of(word: str, user_text: str, jarvis_text: str) -> str | None:
    """접두어(2글자 이상) 중 하나라도 사용자 발화에 있으면 U, 자비스 답에만 있으면 A.
    조사가 붙은 어절("민지에게")이 자비스 답의 같은 어절에 먼저 걸리지 않게 사용자 쪽을 먼저 본다."""
    stems = [word[:end] for end in range(len(word), 1, -1)]
    if any(stem in STOP for stem in stems):
        return None
    if any(stem in user_text for stem in stems):
        return "U"
    if any(stem in jarvis_text for stem in stems):
        return "A"
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--run", default="main")
    parser.add_argument("--session", type=int, default=10)
    args = parser.parse_args()

    users, jarvis, memo = [], [], None
    for raw in (ROOT / "logs" / args.run / "api_calls.jsonl").read_text(encoding="utf-8").splitlines():
        record = json.loads(raw)
        if record["status"] != 200:
            continue
        tag = record["tag"]
        content = record["response"]["choices"][0]["message"]["content"]
        if tag.startswith("chat A s") and int(tag.split()[2][1:]) <= args.session:
            users.append(record["request"]["messages"][-1]["content"])
            jarvis.append(content)
        elif tag == f"memo A s{args.session:02d}":
            memo = content.strip()
    assert memo, f"세션 {args.session} 메모가 로그에 없습니다"
    assert len(users) == 6 * args.session, f"대화 턴 수가 맞지 않습니다: {len(users)}"
    user_text, jarvis_text = "\n".join(users), "\n".join(jarvis)

    names = {"①": "사용자 발화에서", "②": "자비스 답에서만", "③": "둘 다", "④": "어느 쪽에도 없음"}
    rows = []
    lines = [l.strip().lstrip("-").strip().strip("*") for l in memo.splitlines() if l.strip()]
    for number, line in enumerate(lines, 1):
        tagged = [(w, source_of(w, user_text, jarvis_text)) for w in words(line)]
        # 같은 위치에서 시작하는 단어("업무용으로"·"업무용")는 글자순으로 정렬해 실행마다 같은 결과가 나오게 한다.
        user_words = sorted({w for w, s in tagged if s == "U"}, key=lambda w: (line.index(w), w))
        jarvis_words = sorted({w for w, s in tagged if s == "A"}, key=lambda w: (line.index(w), w))
        auto = "③" if user_words and jarvis_words else "①" if user_words else "②" if jarvis_words else "④"
        kind, note = OVERRIDES.get(number, (auto, "사람 판정 없음 (자동 분류)"))
        rows.append([number, kind, auto, line.replace("|", "/"), ", ".join(user_words), ", ".join(jarvis_words), note])

    counts = {k: sum(r[1] == k for r in rows) for k in names}
    out = [f"# 세션 {args.session} 메모 줄의 출처 (run {args.run}, 방식 A)", "",
           f"생성: `python analysis/memo_line_sources.py --run {args.run} --session {args.session}` · API 호출 없음", "",
           "| 분류 | 줄 수 |", "|---|---|"]
    out += [f"| {k} {names[k]} | {counts[k]} |" for k in names]
    agree = sum(r[1] == r[2] for r in rows)
    out += [f"| 합계 | {len(rows)} |", "",
            f"분류는 사람 판정(OVERRIDES), '자동'은 단어 대조 결과다. 둘이 같은 줄: {agree}/{len(rows)}", "",
            "| 줄 | 분류 | 자동 | 메모 줄 | 사용자 발화 단어 | 자비스 답에만 있는 단어 | 판정 이유 |", "|---|---|---|---|---|---|---|"]
    out += ["| " + " | ".join(map(str, r)) + " |" for r in rows]
    path = ROOT / "results" / args.run / f"memo_s{args.session:02d}_sources.md"
    path.write_text("\n".join(out) + "\n", encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    print("\n".join(out))


if __name__ == "__main__":
    main()
