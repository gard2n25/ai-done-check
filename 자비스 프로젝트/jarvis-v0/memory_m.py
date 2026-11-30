"""기억 M (1단계 설계 v4 2-2절): 한 줄 = 한 사실. 메모를 통째로 다시 쓰지 않는다.

세션이 끝나면 메모 AI는 작업 목록(add·update·retire)만 JSON으로 내고, 코드가 근거를 확인한 뒤 적용한다.
지우는 작업은 없으므로 current + past 줄 수는 줄지 않는다.

- 기억 목록: memory/<run>/m_store.json (최신), 세션별 스냅숏 memory/<run>/m_history/session_NN.json
- 작업 적용 기록 (통과·버림·이유, JSON 시도): logs/<run>/m_ops.jsonl
- 지시문은 옵시디언 `1단계/1-1 메모 지시문 v3.md` 1~5절과 글자 그대로 같아야 한다 (tests/test_memory_m.py가 확인).
- 방식은 m_variant: M1 (jarvis_only 저장 안 함) / M2 (저장하고 따로 묶어 보여줌). 지시문은 규칙 5만 다르다.
- 근거 검사 (설계 v4 2-2절 코드 확인 1번): 인용이 통째로 없으면 문장 조각마다 같은 턴 사용자 말에 있는지 본다.
- 자비스 단어 검사 (설계 v5 2-2절 코드 확인 6번): user_said 줄의 text에 자비스 말에서만 온 단어가 있으면 버린다.
- M1b·M2b (설계 v7 2-10절): 옵시디언 `1단계/1-1 메모 지시문 v7.md` (지시문 글은 v4, v5·v6과 같음)의 코드 블록 7개와 글자 그대로 같다
  (tests/test_memory_m_v4.py가 확인). 설정 m_prompt="v4"면 첫 번째 묻기의 3절 규칙이 v4 것이 되고,
  m_pick_pass면 6절 고르는 턴 따로 묻기, m_missing_pass면 7절 빠진 것 다시 묻기를 차례로 더 하며 같은 기억 목록에 적용한다.
  m_jarvis_only_warn이면 M2 마지막 묶음을 5절 경고 제목으로 보여주고 그 묶음 줄에는 날짜를 붙이지 않는다.
  지시문 v6 7-3절(새 설정이 켜져 있을 때만): 지시문 예시 값 검사, 메모 AI 출력 {}는 작업 0개 (다시 묻지 않음).
  새 설정이 모두 꺼져 있으면 요청 글·적용·스냅숏·기록이 v3 때와 같다.
- M1c·M2c (지시문 v7 5-1절, 설정 m_chose_context): user_chose 줄에 chosen_from 턴의 사용자 말을 request로 저장하고,
  자비스에게 보여줄 때 줄 끝에 (부탁: "…")를 붙인다 (150자 넘으면 자름). 메모 AI 요청 글은 바뀌지 않는다.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import unicodedata

from config import Run, korean_date, read_json, write_json
from groq_client import GroqClient

MAX_TOKENS = 4096
JSON_ATTEMPTS = 3  # 처음 1번 + 같은 요청 최대 2번 더 (설계 2-2절 4번)

# 1-1 메모 지시문 v3 · 1절
SYSTEM = "너는 개인 비서의 장기 기억을 관리한다. 기억은 지우지 않고, 필요한 작업만 JSON으로 낸다."

# 2절 요청 본문 틀. {…}만 코드가 채운다.
REQUEST_HEAD = "오늘 대화를 보고, 사용자에 대한 기억 목록에 할 작업을 JSON으로만 출력해줘."

# 3절 작업 종류와 규칙 (지시문 v3. 규칙 5만 M1·M2가 다름)
RULES_HEAD = """작업 종류:
- add: 새 사실을 더한다.
- update: 지금 기억 중 바뀐 것을 새 내용으로 바꾼다. target에 바꿀 줄의 id를 쓴다.
- retire: 더 이상 맞지 않는 기억을 '예전'으로 표시한다. 기록은 남고, 대화 때는 보이지 않는다. target에 그 줄의 id를 쓴다.
기억을 지우는 작업은 없다.

종류(kind): 프로필, 선호, 사람, 일정, 계획, 고름, 거절, 기타 중 하나.
출처(source): user_said, user_chose, jarvis_only 중 하나.

가장 중요한 규칙:
1. 사용자가 자기 자신, 주변 사람, 일정, 사는 곳, 하는 일, 취향, 바뀐 상황에 대해 말한 사실은 모두 적는다. 부탁이나 질문 속에 섞여 있어도 적고, 사용자가 아무것도 고르지 않았어도 적는다. source는 "user_said"다.
   예: "나 인천 연수구 사는데 맛집 추천해줘" → add, kind "프로필", text "인천 연수구에 산다"
   예: "4월 6일에 이모 댁에 가기로 했어. 뭐 사 가지?" → add, kind "일정", text "4월 6일에 이모 댁에 간다"
2. 오늘 대화를 첫 턴부터 마지막 턴까지 모두 읽고, 턴마다 규칙 1에 맞는 사실이 있는지 본다. 마지막 턴만 보고 판단하지 않는다.

그 밖의 규칙:
3. 사용자가 자비스의 추천이나 제안 중에서 고르거나 받아들이면 kind "고름", source "user_chose"로 적는다. 무엇을 골랐는지 내용에 구체적으로 적는다. 사용자가 "그걸로", "너가 말한 것들"처럼 말하면 자비스 말을 보고 그게 무엇인지 풀어서 적는다. chosen_from에 그 추천을 한 자비스 턴 번호를 쓴다.
4. 사용자가 자비스의 추천을 거절하면 kind "거절", source "user_said"로 적는다. 무엇을 거절했고, 대신 무엇을 원한다고 했는지 적는다."""
RULE_5 = {
    "M1": '5. 자비스가 추천만 하고 사용자가 고르지도 거절하지도 않은 추천 내용은 적지 않는다. 적지 않는 것은 자비스의 추천 내용뿐이다. 같은 턴에서 사용자가 말한 사실은 규칙 1대로 적는다.',
    "M2": '5. 자비스가 추천만 하고 사용자가 고르지도 거절하지도 않은 추천 내용은 kind "기타", source "jarvis_only"로 "자비스가 ~를 추천함 (사용자는 정하지 않음)"이라고 적는다. evidence에는 그 추천을 부탁한 사용자 턴을 쓰고, 부탁 없이 자비스가 먼저 추천했으면 그 추천 바로 앞의 사용자 턴을 쓴다. 같은 턴에서 사용자가 말한 사실은 규칙 1대로 따로 적는다.',
}
RULES_TAIL = """6. 모든 작업에는 evidence를 붙인다. evidence.turn은 근거가 되는 사용자 턴 번호이고, evidence.quote는 그 사용자 말에서 글자 그대로 옮긴 문구다. 여러 문장을 옮길 때는 순서를 바꾸지 않는다. 자비스 말은 quote로 쓸 수 없다.
7. 사용자가 "하겠다", "해볼게"처럼 앞으로 할 일로 말한 것은 kind "계획"으로 적는다. 이미 했다고 적지 않는다.
8. text는 그 줄만 읽어도 뜻이 통하는 문장으로 쓴다. 날짜·이름·장소·물건은 사용자가 쓴 표현 그대로 쓴다. "오케이 한번 해볼게", "그걸로 할게"처럼 사용자 말을 그대로 베끼지 말고, 무엇을 하는지 풀어서 쓴다.
   예: 자비스가 우쿨렐레와 칼림바를 추천했고 사용자가 "오케이 첫 번째 걸로 할게"라고 하면 → kind "고름", text "새 취미 악기로 우쿨렐레를 고름"
9. 사용자의 질문이나 부탁 자체("어떻게 연습해야 할까?", "~ 알려줘")는 사실이 아니므로 적지 않는다. 그 안에 들어 있는 사실만 규칙 1대로 적는다.
10. 한 줄에는 사실 하나만 적는다. 지금 기억에 이미 같은 내용이 있으면 다시 적지 않는다.
11. 사용자가 말하지 않은 내용과 자비스의 설명·조언은 적지 않는다.
12. 오늘 새로 할 작업이 없으면 빈 목록을 낸다."""

# 4절 출력 형식
OUTPUT_FORMAT = """JSON만 출력한다. 설명은 쓰지 않는다.
{"ops": [
  {"op": "add", "kind": "...", "source": "...", "text": "...", "evidence": {"turn": 번호, "quote": "..."}, "chosen_from": {"turn": 번호}},
  {"op": "update", "target": "id", "kind": "...", "source": "...", "text": "...", "evidence": {"turn": 번호, "quote": "..."}},
  {"op": "retire", "target": "id", "evidence": {"turn": 번호, "quote": "..."}}
]}
chosen_from은 source가 user_chose일 때만 쓴다."""

# 5절 보여주기
DISPLAY_TITLE = "사용자에 대한 기억 (지금 기준):"
KINDS = ("프로필", "선호", "사람", "일정", "계획", "고름", "거절", "기타")
GROUP_TITLES = {"프로필": "[프로필]", "선호": "[선호]", "사람": "[사람]", "일정": "[일정]", "계획": "[계획]",
                "고름": "[사용자가 고른 것]", "거절": "[사용자가 거절한 것]", "기타": "[기타]"}
JARVIS_ONLY_TITLE = "[자비스가 추천했지만 사용자가 정하지 않은 것]"
CHOSEN_MARK = " (사용자가 고름)"  # 설계 2-2절: user_chose 줄에 붙인다
MERGED_CHOSEN_MARK = " (사용자가 고름, 같은 부탁에서 함께 고름)"  # 기억 진단 v1 A (설정 m_merge_chose)
REQUEST_STYLES = ("v1", "v2")  # 기억 진단 v1 B (설정 m_request_style)
REQUEST_LIMIT = 150  # 지시문 v7 5-1절: 부탁이 이보다 길면 잘라서 "…"를 붙인다
SOURCES = ("user_said", "user_chose", "jarvis_only")
VARIANTS = ("M1", "M2")
USER_ROLES = {"user", "사용자"}
# 설계 v4 2-2절 코드 확인 1번: 인용을 문장 단위(. ? ! ~ 줄바꿈)로 나눈다
QUOTE_SPLIT = re.compile(r"[.?!~\n]")
# 설계 v5 2-2절 코드 확인 6번 (자비스 단어 검사)
WORD_SPLIT = re.compile(r"[^\w]|_")  # 공백·문장부호·→·/·· 등 글자와 숫자가 아닌 것에서 자른다
PARTICLES = sorted("을 를 이 가 은 는 에 에서 으로 로 와 과 도 의 랑 이랑 하고 에게 한테 까지 부터".split(), key=len, reverse=True)
JARVIS_WORD_REASON = "자비스 말에서 온 단어"
# 기준: 자비스에게서 온 단어가 3글자 이상 1개 이상, 또는 2글자 2개 이상이면 버린다 (미리 돌려 보기에서만 한 번 조정 가능)
JARVIS_WORD_LONG = 3
JARVIS_WORD_SHORT_COUNT = 2

# ---------- 1-1 메모 지시문 v5 (지시문 글은 v4, 설계 v7 2-10절) ----------
# 1절 system, 2절 요청 틀, 4절 출력 형식은 v3와 같다 (SYSTEM·REQUEST_HEAD·OUTPUT_FORMAT을 그대로 쓴다).
# 3절 작업 종류와 규칙 (v4). {M1}·{M2}로 시작하는 줄은 그 방식에서만 쓰고, 표시는 떼고 넣는다.
RULES_V4 = """작업 종류:
- add: 새 사실을 더한다.
- update: 지금 기억 중 바뀐 것을 새 내용으로 바꾼다. target에 바꿀 줄의 id를 쓴다.
- retire: 더 이상 맞지 않는 기억을 '예전'으로 표시한다. 기록은 남고, 대화 때는 보이지 않는다. target에 그 줄의 id를 쓴다.
기억을 지우는 작업은 없다.

종류(kind): 프로필, 선호, 사람, 일정, 계획, 고름, 거절, 기타 중 하나.
출처(source): user_said, user_chose, jarvis_only 중 하나.

가장 중요한 규칙:
1. 사용자가 자기 자신, 주변 사람, 일정, 사는 곳, 하는 일, 취향, 바뀐 상황에 대해 말한 사실은 모두 적는다. 부탁이나 질문 속에 섞여 있어도 적고, 사용자가 아무것도 고르지 않았어도 적는다. source는 "user_said"다.
   예: "나 인천 연수구 사는데 맛집 추천해줘" → add, kind "프로필", text "인천 연수구에 산다"
   예: "4월 6일에 이모 댁에 가기로 했어. 뭐 사 가지?" → add, kind "일정", text "4월 6일에 이모 댁에 간다"
   사용자가 그날 한 일(먹었다, 다녀왔다, 샀다)은 한 일로 적는다. 좋아한다·하고 싶다로 바꾸지 않는다. 언제 한 일인지(아침·점심·저녁·밤, 날짜)를 사용자가 말했으면 그대로 적는다.
   예: "오늘 아침에 토스트 먹었는데 별로였어" → add, kind "기타", text "오늘 아침에 토스트를 먹었고 별로였다"
2. 오늘 대화를 첫 턴부터 마지막 턴까지 모두 읽고, 턴마다 규칙 1에 맞는 사실이 있는지 본다. 마지막 턴만 보고 판단하지 않는다.

그 밖의 규칙:
3. 사용자가 자비스의 추천이나 제안 중에서 고르거나 받아들이면 kind "고름", source "user_chose"로 적는다. 무엇을 골랐는지 내용에 구체적으로 적는다. 사용자가 "그걸로", "너가 말한 것들"처럼 말하면 자비스 말을 보고 그게 무엇인지 풀어서 적는다. chosen_from에 그 추천을 한 자비스 턴 번호를 쓴다. 고른 것을 적을 때는 무엇을 고르던 중이었는지(사용자의 질문이나 부탁)를 함께 적는다.
   예: 자비스가 조카 생일 선물로 무선 이어폰과 머그컵을 추천했고 사용자가 "이어폰 좋다 그걸로 할게"라고 하면 → kind "고름", text "조카 생일 선물로 무선 이어폰을 고름"
4. 사용자가 자비스의 추천을 거절하면 kind "거절", source "user_said"로 적는다. 무엇을 거절했고, 대신 무엇을 원한다고 했는지 적는다.
{M1} 5. 자비스가 추천만 하고 사용자가 고르지도 거절하지도 않은 추천 내용은 적지 않는다. 적지 않는 것은 자비스의 추천 내용뿐이다. 같은 턴에서 사용자가 말한 사실은 규칙 1대로 적는다.
{M2} 5. 자비스가 추천만 하고 사용자가 고르지도 거절하지도 않은 추천 내용은 kind "기타", source "jarvis_only"로 "자비스가 ~를 추천함 (사용자는 정하지 않음)"이라고 적는다. evidence에는 그 추천을 부탁한 사용자 턴을 쓰고, 부탁 없이 자비스가 먼저 추천했으면 그 추천 바로 앞의 사용자 턴을 쓴다. 같은 턴에서 사용자가 말한 사실은 규칙 1대로 따로 적는다.
6. 모든 작업에는 evidence를 붙인다. evidence.turn은 근거가 되는 사용자 턴 번호이고, evidence.quote는 그 사용자 말에서 글자 그대로 옮긴 문구다. 여러 문장을 옮길 때는 순서를 바꾸지 않는다. 자비스 말은 quote로 쓸 수 없다.
7. 사용자가 "하겠다", "해볼게"처럼 앞으로 할 일로 말한 것은 kind "계획"으로 적는다. 이미 했다고 적지 않는다.
8. text는 그 줄만 읽어도 뜻이 통하는 문장으로 쓴다. 날짜·이름·장소·물건은 사용자가 쓴 표현 그대로 쓴다. "오케이 한번 해볼게", "그걸로 할게"처럼 사용자 말을 그대로 베끼지 말고, 무엇을 하는지 풀어서 쓴다.
   예: 자비스가 우쿨렐레와 칼림바를 추천했고 사용자가 "오케이 첫 번째 걸로 할게"라고 하면 → kind "고름", text "새 취미 악기로 우쿨렐레를 고름"
9. 사용자의 질문이나 부탁 자체("어떻게 연습해야 할까?", "~ 알려줘")는 사실이 아니므로 적지 않는다. 그 안에 들어 있는 사실만 규칙 1대로 적는다.
10. 한 줄에는 사실 하나만 적는다. 지금 기억에 이미 같은 내용이 있으면 다시 적지 않는다.
11. 사용자가 말하지 않은 내용과 자비스의 설명·조언은 적지 않는다.
12. 오늘 새로 할 작업이 없으면 빈 목록을 낸다."""
# 5절: M2b의 마지막 묶음 제목 (m_jarvis_only_warn). 이 묶음 줄에는 날짜를 붙이지 않는다.
JARVIS_ONLY_TITLE_V4 = "[자비스가 추천만 한 것 — 사용자가 정한 것이 아님. '뭐로 정했지?'에는 '정하지 않았다'고 답할 것]"
# 6-1절 고르는 말 (문서 표 그대로. 대본에 맞춰 늘리거나 줄이지 않는다). 공백을 그대로 둔 채 들어 있는지 본다.
PICK_WORDS = {
    "가리키는 말": ("그걸로", "이걸로", "저걸로", "그거", "이거", "저거", "거기로", "여기로", "그대로", "번째", "둘 다", "셋 다", "전부", "앞에", "마지막"),
    "정하는 말": ("로 할게", "로 할래", "로 하자", "로 해야", "해야겠다", "야겠다", "해볼게", "써볼게", "할게"),
    "좋다는 말": ("좋다", "좋네", "괜찮다", "괜찮네", "마음에 들"),
}
PICK_NUMBER = re.compile(r"\d+\s*번")  # 6-1절 "번호" 묶음: 숫자 뒤에 "번" (예: 2번, 3 번)
# 6-2절 고르는 턴 요청 틀. {…}만 코드가 채운다.
PICK_REQUEST_V4 = """아래는 오늘 대화 중 사용자가 바로 앞 자비스 말에서 무언가를 골랐을 수 있는 턴들이다. 사용자가 실제로 고른 것이 있으면 기억 목록에 더할 작업을 JSON으로만 출력해줘.

오늘 날짜: {오늘 날짜}

[살펴볼 턴]
{후보 턴마다: [t{N-1} 사용자] … / [t{N-1} 자비스] … / [t{N} 사용자] …}

규칙:
1. 사용자가 바로 앞 자비스 말의 추천이나 제안 중에서 고르거나 받아들였으면 add 하나를 낸다. kind "고름", source "user_chose"다.
2. text에는 무엇을 골랐는지와 무엇을 고르던 중이었는지(사용자의 질문이나 부탁)를 함께 쓴다. 그 줄만 읽어도 뜻이 통하게 쓴다. 사용자가 "그걸로", "2번", "앞에 두 개"처럼 말했으면 자비스 말을 보고 그게 무엇인지 이름으로 풀어 적는다.
   예: 자비스가 조카 생일 선물로 무선 이어폰과 머그컵을 추천했고 사용자가 "이어폰 좋다 그걸로 할게"라고 하면 → text "조카 생일 선물로 무선 이어폰을 고름"
3. evidence.turn은 고른 사용자 턴 번호이고, evidence.quote는 그 사용자 말에서 글자 그대로 옮긴 문구다. chosen_from.turn은 그 추천을 한 자비스 턴 번호다.
4. 사용자가 고르지 않았거나(거절, 질문, 새 부탁) 무엇을 골랐는지 분명하지 않으면 그 턴에는 아무것도 내지 않는다.
5. 사용자가 고르지 않은 자비스 추천은 적지 않는다.
6. 새로 할 작업이 없으면 빈 목록을 낸다.

{4절 출력 형식}"""
# 7-1절 빠진 것 요청 틀
MISSING_REQUEST_V4 = """오늘 대화에서 기억 목록에 적어야 하는데 아직 안 적은 사용자 사실이 있는지 한 번 더 찾아서, 더할 작업을 JSON으로만 출력해줘.

오늘 날짜: {오늘 날짜}

[지금 기억 목록]
{앞의 묻기를 적용한 뒤의 current 줄. 형식은 2절과 같음}

[오늘 대화]
{2절과 같음}

{3절 작업 종류와 규칙}

이번에는 add만 낸다. 지금 기억 목록에 이미 있는 내용은 다시 적지 않는다. 더 적을 것이 없으면 빈 목록을 낸다.

{4절 출력 형식}"""
# 6-3·7-2절 버린 이유 (문서 그대로)
PICK_ONLY_REASON = "고르는 턴 묻기는 user_chose add만"
PICK_SAME_TURN_REASON = "같은 턴의 고름이 이미 있음"
MISSING_ONLY_REASON = "빠진 것 묻기는 add만"
MISSING_SAME_REASON = "같은 근거의 줄이 이미 있음"
# 지시문 v6 7-3절: 지시문 예시 값 검사. text에 이 단어가 있는데 오늘 사용자 말 어디에도 없으면 버린다 (문서 목록 그대로)
EXAMPLE_WORDS = ("인천 연수구", "이모 댁", "우쿨렐레", "칼림바", "토스트", "이어폰", "머그컵", "조카")
EXAMPLE_REASON = "지시문 예시 값"
# 6-3절의 나머지 두 확인은 문서에 이유 문구가 없어 정했다
PICK_TURN_REASON = "evidence.turn이 고르는 턴 후보가 아님"
PICK_CHOSEN_REASON = "chosen_from이 바로 앞 자비스 턴이 아님"


def text_words(text: str) -> list[str]:
    """text를 단어로 나누고 끝의 조사를 뗀다. 조사보다 긴 단어에서만 떼므로 "역을" → "역"."""
    words = []
    for raw in WORD_SPLIT.split(unicodedata.normalize("NFC", str(text))):
        word = normalize(raw)
        if not word:
            continue
        for particle in PARTICLES:
            if len(word) > len(particle) and word.endswith(particle):
                word = word[: -len(particle)]
                break
        words.append(word)
    return words


def jarvis_words(text: str, turns: list[dict], current: list[dict]) -> list[dict]:
    """자비스에게서 온 단어: 오늘 사용자 말 어디에도 없고, 오늘 자비스 말에는 있고, 지금 기억 목록에도 없다.
    돌려주는 값: [{"word", "turns": [자비스 턴 번호]}] (나온 순서, 중복 없음)"""
    user = [normalize(t["user"]) for t in turns]
    jarvis = [normalize(t["assistant"]) for t in turns]
    memory = [normalize(l["text"]) for l in current]
    found, seen = [], set()
    for word in text_words(text):
        if word in seen:
            continue
        seen.add(word)
        if any(word in u for u in user) or any(word in m for m in memory):
            continue
        at = [i for i, j in enumerate(jarvis, 1) if word in j]
        if at:
            found.append({"word": word, "turns": at})
    return found


def jarvis_words_drop(found: list[dict]) -> bool:
    lengths = [len(f["word"]) for f in found]
    return any(n >= JARVIS_WORD_LONG for n in lengths) or sum(n == 2 for n in lengths) >= JARVIS_WORD_SHORT_COUNT


def rules_for(variant: str, prompt: str = "v3") -> str:
    if prompt == "v4":  # {M1}·{M2} 줄 중 그 방식 것만 남기고 표시를 뗀다
        keep, drop = ("{M1} ", "{M2} ") if variant == "M1" else ("{M2} ", "{M1} ")
        return "\n".join(l[len(keep):] if l.startswith(keep) else l
                         for l in RULES_V4.splitlines() if not l.startswith(drop))
    return "\n".join([RULES_HEAD, RULE_5[variant], RULES_TAIL])


def pick_hits(user_text: str) -> list[str]:
    """6-1절: 사용자 말에 들어 있는 고르는 말 (공백을 그대로 둔 채 비교). 번호 묶음은 걸린 글자 그대로."""
    hits = []
    for group in ("가리키는 말", "번호", "정하는 말", "좋다는 말"):
        if group == "번호":
            hits += [m.group(0) for m in PICK_NUMBER.finditer(user_text)]
        else:
            hits += [word for word in PICK_WORDS[group] if word in user_text]
    return hits


def pick_candidates(turns: list[dict]) -> list[dict]:
    """6절 두 번째 묻기 후보: 2번째 턴부터, 사용자 말에 고르는 말이 있는 턴. [{"turn": N, "words": [...]}]"""
    found = []
    for n, turn in enumerate(turns[1:], 2):
        hits = pick_hits(str(turn["user"]))
        if hits:
            found.append({"turn": n, "words": hits})
    return found


def pick_turns_text(turns: list[dict], candidates: list[int]) -> str:
    """6-2절 [살펴볼 턴]: 후보 N마다 [t{N-1} 사용자] / [t{N-1} 자비스] / [t{N} 사용자] 세 줄, 후보 사이는 빈 줄."""
    blocks = []
    for n in candidates:
        before, now = turns[n - 2], turns[n - 1]
        blocks.append(f"[t{n - 1} 사용자] {before['user']}\n[t{n - 1} 자비스] {before['assistant']}\n[t{n} 사용자] {now['user']}")
    return "\n\n".join(blocks)


def dialogue_text(turns: list[dict]) -> str:
    """설계 2-7절 3번: [t1 사용자] … / [t1 자비스] … (고정 답도 보통 답과 똑같이)."""
    return "\n".join(f"[t{i} 사용자] {t['user']}\n[t{i} 자비스] {t['assistant']}" for i, t in enumerate(turns, 1))


def current_lines(lines: list[dict]) -> list[dict]:
    return [line for line in lines if line["status"] == "current"]


def store_text(lines: list[dict]) -> str:
    """[지금 기억 목록]: current 줄을 한 줄에 하나씩 id | 종류 | 출처 | 내용."""
    rows = [f"{l['id']} | {l['kind']} | {l['source']} | {l['text']}" for l in current_lines(lines)]
    return "\n".join(rows) or "(아직 없음)"


def normalize(text: str) -> str:
    """근거 비교용: 공백과 문장부호를 뺀 글자 (글자·숫자만 남긴다)."""
    return "".join(ch for ch in unicodedata.normalize("NFC", str(text)) if unicodedata.category(ch)[0] in "LN")


def date_prefix(date: str) -> str:
    """설계 v6 2-9-1절: 적은 날 date 기준 "(N월 N일) " 접두어."""
    day = dt.date.fromisoformat(date)
    return f"({day.month}월 {day.day}일) "


def request_mark(request: str, style: str = "v1") -> str:
    """지시문 v7 5-1절: 고른 줄 끝에 붙이는 (부탁: "…").
    style v2(기억 진단 v1 B): 끝의 물음표(?, ？)와 그 뒤 공백을 빼고 나서 자르고, 추천 중에서 골랐다는 글로 붙인다."""
    if style == "v2":
        request = re.sub(r"[?？]+\s*$", "", request)
    shown = request if len(request) <= REQUEST_LIMIT else request[:REQUEST_LIMIT] + "…"
    if style == "v2":
        return f' (이 부탁에 자비스가 추천한 것 중에서 고름: "{shown}")'
    return f' (부탁: "{shown}")'


def merge_chosen(lines: list[dict]) -> list[tuple[dict, list[dict]]]:
    """기억 진단 v1 A: current user_chose 줄 중 chosen_from (session, turn)이 같은 줄들을 처음 나온 자리에 묶는다.
    (첫 줄, 묶인 줄 전부) 목록. 묶이지 않는 줄은 (줄, [줄])."""
    out: list[tuple[dict, list[dict]]] = []
    where: dict[tuple, list[dict]] = {}
    for line in lines:
        origin = line.get("chosen_from") if line["source"] == "user_chose" else None
        if isinstance(origin, dict) and "session" in origin and "turn" in origin:
            key = (origin["session"], origin["turn"])
            if key in where:
                where[key].append(line)
                continue
            where[key] = [line]
            out.append((line, where[key]))
        else:
            out.append((line, [line]))
    return out


def render(lines: list[dict], variant: str, show_date: bool = False, jarvis_only_warn: bool = False,
           chose_context: bool = False, merge_chose: bool = False, request_style: str = "v1") -> str:
    """자비스에게 보여주는 기억. current 줄만 종류별로, 빈 묶음은 뺀다. 줄이 하나도 없으면 빈 문자열.
    show_date(설정 m_show_date)가 참이면 줄마다 적은 날을 붙인다. jarvis_only 묶음도 같다.
    jarvis_only_warn(설정 m_jarvis_only_warn)이면 M2 jarvis_only 묶음 제목이 v4 경고 제목이 되고, 그 묶음에는 날짜를 붙이지 않는다.
    merge_chose(설정 m_merge_chose)면 같은 부탁 턴에서 고른 줄들을 첫 줄 자리에 한 줄로 합친다 (날짜·부탁은 첫 줄 것).
    request_style(설정 m_request_style)은 부탁 표시 글 (v1 = 지금, v2 = request_mark 참고)."""
    groups: dict[str, list[str]] = {}
    current = current_lines(lines)
    for line, group in (merge_chosen(current) if merge_chose else [(x, [x]) for x in current]):
        prefix = date_prefix(line["date"]) if show_date else ""
        if line["source"] == "jarvis_only":
            if variant == "M2":
                groups.setdefault("jarvis_only", []).append(("" if jarvis_only_warn else prefix) + line["text"])
            continue
        if len(group) > 1:
            text = prefix + " + ".join(x["text"] for x in group) + MERGED_CHOSEN_MARK
        else:
            text = prefix + line["text"] + (CHOSEN_MARK if line["source"] == "user_chose" else "")
        # 합친 줄은 묶음 안에서 request가 있는 첫 줄의 것 (첫 줄에 있으면 첫 줄 것). request가 없는 줄(예전 줄)은 그대로
        request = next((x["request"] for x in group if x.get("request")), None)
        if chose_context and request:
            text += request_mark(request, request_style)
        groups.setdefault(line["kind"] if line["kind"] in KINDS else "기타", []).append(text)
    parts = []
    for key in (*KINDS, "jarvis_only"):
        if groups.get(key):
            parts.append(GROUP_TITLES.get(key, JARVIS_ONLY_TITLE_V4 if jarvis_only_warn else JARVIS_ONLY_TITLE))
            parts += [f"- {text}" for text in groups[key]]
    return "\n".join([DISPLAY_TITLE, *parts]) if parts else ""


def parse_ops(text: str) -> tuple[list | None, str | None]:
    """(작업 목록, 받은 형식). 형식은 "object" ({"ops": [...]}) 또는 "array" (맨 바깥이 [...]).
    점검 실행 m1-r1-attempt0에서 메모 AI가 바깥 객체 없이 배열만 내서, 배열도 작업 목록으로 받는다 (2026-11-18 혁준 결정).
    둘 다 아니면 (None, None) = 형식 오류."""
    stripped = text.strip()
    candidates = []
    starts = [i for i in (stripped.find("{"), stripped.find("[")) if i >= 0]
    if starts and stripped[min(starts)] == "[":  # 맨 바깥이 배열
        candidates.append(("array", stripped.find("["), stripped.rfind("]")))
    candidates.append(("object", stripped.find("{"), stripped.rfind("}")))
    for kind, start, end in candidates:
        if start < 0 or end <= start:
            continue
        try:
            parsed = json.loads(stripped[start : end + 1])
        except json.JSONDecodeError:
            continue
        if kind == "array" and isinstance(parsed, list):
            return parsed, "array"
        if kind == "object" and isinstance(parsed, dict) and isinstance(parsed.get("ops"), list):
            return parsed["ops"], "object"
    return None, None


def is_empty_object(text: str) -> bool:
    """지시문 v6 7-3절: 메모 AI 출력이 {} (빈 객체)인가. 앞뒤 공백만 허용한다."""
    try:
        return json.loads(text.strip()) == {}
    except json.JSONDecodeError:
        return False


def example_words_in(text: str, turns: list[dict]) -> list[str]:
    """지시문 v6 7-3절: text에 든 지시문 예시 단어 중 오늘 사용자 말 어디에도 없는 것. 공백·문장부호를 빼고 비교한다."""
    target = normalize(text)
    users = [normalize(t["user"]) for t in turns]
    return [w for w in EXAMPLE_WORDS if normalize(w) in target and not any(normalize(w) in u for u in users)]


def _turn_number(value) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().lstrip("t").isdigit():
        return int(value.strip().lstrip("t"))
    return None


def _words2_match(quote: str, user: str) -> bool:
    """근거 검사 C2 ① 낱말 규칙 v2: 인용을 공백으로 나눠 normalize하고 길이 1 이하 낱말은 버린다.
    남은 낱말이 2개 이상이고 모두 (normalize한) 사용자 말에 있으면 통과. 순서는 보지 않는다."""
    words = [w for w in (normalize(word) for word in quote.split()) if len(w) >= 2]
    return len(words) >= 2 and all(w in user for w in words)


def _quote_in_user(quote: str, user: str) -> bool:
    """C2 ②에서 다른 턴에 쓰는 비교: whole → pieces → 낱말 규칙 v2."""
    if normalize(quote) in user:
        return True
    pieces = [p for p in (normalize(piece) for piece in QUOTE_SPLIT.split(quote)) if p]
    if len(pieces) >= 2 and all(p in user for p in pieces):
        return True
    return _words2_match(quote, user)


class Store:
    """작업을 하나씩 확인하고 적용한다. 통과 못 한 작업은 버리고 이유를 돌려준다."""

    def __init__(self, lines: list[dict], next_id: int, variant: str, session: int, date: str, turns: list[dict]):
        self.lines = lines
        self.next_id = next_id
        self.variant = variant
        self.session = session
        self.date = date
        self.turns = turns
        self.match = None  # 마지막 apply의 근거 비교 결과: "whole" (통째로 있음) / "pieces" (조각마다 있음) / "words" / None
        self.words = []  # 마지막 apply에서 버린 이유가 된 자비스 단어 (설계 v5 2-2절 6번)
        self.word_check = True  # 미리 돌려 보기(analysis/replay_jarvis_word_check.py)만 끈다
        self.example_check = False  # 지시문 v6 7-3절 예시 값 검사. 새 설정이 켜져 있을 때만 참
        self.examples = []  # 마지막 apply에서 버린 이유가 된 예시 단어
        self.chose_context = False  # 지시문 v7 5-1절: 참이면 user_chose 줄에 request(부탁한 사용자 말)를 저장
        self.quote_words = False  # 설정 m_quote_words: 두 길이 실패하면 낱말 순서를 무시하는 세 번째 길
        self.evidence_v2 = False  # 설정 m_evidence_v2 (근거 검사 C2): 1글자 낱말을 뺀 낱말 규칙 + 다른 턴에서 찾아 바로잡기

    def _new_id(self) -> str:
        self.next_id += 1
        return f"m{self.next_id:03d}"

    def _evidence(self, op: dict) -> tuple[dict | None, str]:
        evidence = op.get("evidence")
        if not isinstance(evidence, dict):
            return None, "evidence 없음"
        turn = _turn_number(evidence.get("turn"))
        if turn is None or not 1 <= turn <= len(self.turns):
            quote = evidence.get("quote")
            if self.evidence_v2 and turn is not None and isinstance(quote, str) and normalize(quote):
                found = self._other_turn(quote, turn)  # C2 ②: 범위 밖 턴도 다른 턴에서 찾는다
                if found is not None:
                    return found
            return None, "evidence.turn이 오늘 대화의 턴이 아님"
        quote = evidence.get("quote")
        if not isinstance(quote, str) or not normalize(quote):
            return None, "evidence.quote 없음"
        user = normalize(self.turns[turn - 1]["user"])
        if normalize(quote) in user:
            self.match = "whole"
        else:
            pieces = [p for p in (normalize(piece) for piece in QUOTE_SPLIT.split(quote)) if p]
            if len(pieces) >= 2 and all(p in user for p in pieces):
                self.match = "pieces"
            elif self._quote_words_match(quote, user):  # 두 길이 모두 실패했을 때만 (꺼져 있으면 늘 False)
                self.match = "words"
            elif self.evidence_v2 and _words2_match(quote, user):  # C2 ①
                self.match = "words2"
            elif self.evidence_v2 and self._other_turn(quote, turn) is not None:  # C2 ②
                return self._other_turn(quote, turn)
            else:
                in_jarvis = any(normalize(quote) in normalize(t["assistant"]) for t in self.turns)
                return None, "근거 문구가 사용자 말에 없음" + (" (자비스 말에만 있음)" if in_jarvis else "")
        return {"session": self.session, "turn": turn, "quote": quote}, ""

    def _other_turn(self, quote: str, turn: int) -> tuple[dict, str] | None:
        """C2 ②: 같은 세션의 다른 사용자 턴마다 whole → pieces → 낱말 규칙 v2로 다시 본다.
        통과하는 턴이 여럿이면 원래 번호에 가장 가까운 턴, 같으면 앞 턴. evidence.turn을 그 턴으로 바로잡는다."""
        hits = [t for t in range(1, len(self.turns) + 1)
                if t != turn and _quote_in_user(quote, normalize(self.turns[t - 1]["user"]))]
        if not hits:
            return None
        new = min(hits, key=lambda t: (abs(t - turn), t))
        self.match = f"moved:{turn}→{new}"
        return {"session": self.session, "turn": new, "quote": quote}, ""

    def _quote_words_match(self, quote: str, user: str) -> bool:
        """세 번째 길 (설정 m_quote_words): 인용을 공백으로 나눈 낱말이 2개 이상, 모두 2글자 이상이고,
        모두 (normalize한) 그 턴 사용자 말에 들어 있으면 통과. 순서는 보지 않는다."""
        if not self.quote_words:
            return False
        words = [w for w in (normalize(word) for word in quote.split()) if w]
        return len(words) >= 2 and all(len(w) >= 2 for w in words) and all(w in user for w in words)

    def _chosen_from(self, op: dict, evidence_turn: int) -> tuple[dict | None, str]:
        chosen = op.get("chosen_from")
        if not isinstance(chosen, dict):
            return None, "user_chose인데 chosen_from 없음"
        if str(chosen.get("role", chosen.get("speaker", ""))).strip().lower() in USER_ROLES:
            return None, "chosen_from이 사용자 턴"
        turn = _turn_number(chosen.get("turn"))
        if turn is None or not 1 <= turn <= len(self.turns):
            return None, "chosen_from.turn이 오늘 대화의 턴이 아님"
        # 자비스 tN 답은 사용자 tN 말 뒤, 사용자 t(N+1) 말 앞에 온다. 그래서 사용자 턴보다 앞인 자비스 턴은 N < evidence.turn
        if turn >= evidence_turn:
            return None, "chosen_from이 고른 사용자 턴보다 앞이 아님"
        if not str(self.turns[turn - 1].get("assistant", "")).strip():
            return None, "chosen_from 턴에 자비스 말이 없음"
        return {"session": self.session, "turn": turn}, ""

    def _target(self, op: dict) -> tuple[dict | None, str]:
        target = op.get("target")
        line = next((l for l in self.lines if l["id"] == target), None)
        if line is None:
            return None, "target이 없는 줄"
        if line["status"] != "current":
            return None, "target이 current 줄이 아님"
        return line, ""

    def _content(self, op: dict, base: dict | None) -> tuple[dict | None, str]:
        kind = op.get("kind", base["kind"] if base else None)
        source = op.get("source", base["source"] if base else None)
        text = op.get("text")
        if kind not in KINDS:
            return None, "kind가 목록에 없음"
        if source not in SOURCES:
            return None, "source가 목록에 없음"
        if not isinstance(text, str) or not text.strip():
            return None, "text 없음"
        if source == "jarvis_only" and self.variant == "M1":
            return None, "M1은 jarvis_only를 저장하지 않음"
        return {"kind": kind, "source": source, "text": text.strip()}, ""

    def apply(self, op) -> tuple[bool, str, list[str]]:
        """(적용했는가, 버린 이유, 바뀐 줄 id들)"""
        self.match = None
        self.words = []
        self.examples = []
        if not isinstance(op, dict) or op.get("op") not in ("add", "update", "retire"):
            return False, "op가 add·update·retire가 아님", []
        kind = op["op"]
        target = None
        if kind in ("update", "retire"):
            target, why = self._target(op)
            if target is None:
                return False, why, []
        evidence, why = self._evidence(op)
        if evidence is None:
            return False, why, []
        if kind == "retire":
            target["status"] = "past"
            return True, "", [target["id"]]
        content, why = self._content(op, target)
        if content is None:
            return False, why, []
        if self.example_check:  # add·update만 여기 온다. 출처는 가리지 않는다
            found = example_words_in(content["text"], self.turns)
            if found:
                self.examples = found
                return False, EXAMPLE_REASON, []
        if self.word_check and content["source"] == "user_said":  # add·update만 여기 온다. user_chose·jarvis_only는 제외
            found = jarvis_words(content["text"], self.turns, current_lines(self.lines))
            if jarvis_words_drop(found):
                self.words = found
                return False, JARVIS_WORD_REASON, []
        chosen = None
        if content["source"] == "user_chose":
            chosen, why = self._chosen_from(op, evidence["turn"])
            if chosen is None:
                return False, why, []
        line = {"id": self._new_id(), "text": content["text"], "kind": content["kind"], "source": content["source"],
                "evidence": evidence, "chosen_from": chosen, "status": "current", "replaced_by": None, "date": self.date}
        if self.chose_context and chosen is not None:  # 사용자 tN 말 → 자비스 tN 답. 자비스 tN이 답한 부탁은 사용자 tN 말
            line["request"] = self.turns[chosen["turn"] - 1]["user"]
        self.lines.append(line)
        if target is not None:  # update: 옛 줄은 지우지 않고 '예전'으로 표시하고 새 줄로 잇는다
            target["status"] = "past"
            target["replaced_by"] = line["id"]
            return True, "", [target["id"], line["id"]]
        return True, "", [line["id"]]


    # --- 두 번째·세 번째 묻기 (메모 지시문 v5 6-3·7-2절): 먼저 그 묻기만의 확인, 나머지는 apply와 같다 ---
    def _today(self) -> list[dict]:
        return [l for l in self.lines if l["evidence"]["session"] == self.session]

    def apply_pick(self, op, candidates: list[int], main_chose_turns: set[int]) -> tuple[bool, str, list[str]]:
        """main_chose_turns: 첫 번째 묻기에서 오늘 적은 user_chose 줄의 evidence.turn (지시문 v6 6-3절).
        같은 두 번째 묻기 안에서 한 턴에 여러 개 고른 것("둘 다")은 받는다."""
        self.match = None
        self.words = []
        self.examples = []
        if not isinstance(op, dict) or op.get("op") != "add" or op.get("source") != "user_chose":
            return False, PICK_ONLY_REASON, []
        evidence, chosen = op.get("evidence"), op.get("chosen_from")
        turn = _turn_number(evidence.get("turn")) if isinstance(evidence, dict) else None
        chosen_turn = _turn_number(chosen.get("turn")) if isinstance(chosen, dict) else None
        if turn is not None and self.evidence_v2:  # C2 ③: 바로잡은 턴으로 고르는 턴 검사를 한다
            fixed, _ = self._evidence(op)
            if fixed is not None:
                turn = fixed["turn"]
            self.match = None
        if turn is not None:  # turn이 없거나 숫자가 아니면 apply가 그 이유로 버린다
            if turn not in candidates:
                return False, PICK_TURN_REASON, []
            if chosen_turn is not None and chosen_turn != turn - 1:
                return False, PICK_CHOSEN_REASON, []
            if turn in main_chose_turns:
                return False, PICK_SAME_TURN_REASON, []
        return self.apply(op)

    def apply_missing(self, op) -> tuple[bool, str, list[str]]:
        self.match = None
        self.words = []
        self.examples = []
        if not isinstance(op, dict) or op.get("op") != "add":
            return False, MISSING_ONLY_REASON, []
        evidence = op.get("evidence")
        if isinstance(evidence, dict):
            turn, quote = _turn_number(evidence.get("turn")), evidence.get("quote")
            if turn is not None and self.evidence_v2:  # C2: 턴을 먼저 바로잡고 그 턴으로 같은 근거를 본다 (2026-11-30)
                fixed, _ = self._evidence(op)
                if fixed is not None:
                    turn = fixed["turn"]
                self.match = None
            if turn is not None and isinstance(quote, str) and normalize(quote) and any(
                    l["evidence"]["turn"] == turn and normalize(l["evidence"]["quote"]) == normalize(quote)
                    for l in self._today()):
                return False, MISSING_SAME_REASON, []
        return self.apply(op)


class StructuredMemory:
    label = ""  # 보여주기 형식이 제목("사용자에 대한 기억 (지금 기준):")을 직접 갖는다

    def __init__(self, run: Run, client: GroqClient):
        self._run = run
        self._client = client
        self.variant = run.settings.m_variant

    # --- 자비스에게 보여주기 ---
    def context_for_turn(self, user_text: str, session: int) -> str:
        return self._render(self._lines_after(session - 1))

    def context_for_quiz(self, questions: list[str], cp: int) -> str:
        return self._render(self._lines_after(cp))

    def _render(self, lines: list[dict]) -> str:
        settings = self._run.settings
        return render(lines, self.variant, settings.m_show_date, getattr(settings, "m_jarvis_only_warn", False),
                      getattr(settings, "m_chose_context", False),
                      getattr(settings, "m_merge_chose", False), getattr(settings, "m_request_style", "v1"))

    def _setting(self, name: str, default):
        return getattr(self._run.settings, name, default)

    def extended(self) -> bool:
        """새 설정(메모 지시문 v5) 중 하나라도 켜져 있는가. 꺼져 있으면 기록·스냅숏이 v3 때와 같다."""
        return (self._setting("m_prompt", "v3") != "v3" or self._setting("m_pick_pass", False)
                or self._setting("m_missing_pass", False) or self._setting("m_jarvis_only_warn", False))

    def is_ready_for(self, cp: int) -> bool:
        return self._snapshot_path(cp).exists()

    # --- 메모 AI ---
    def request_messages(self, session: int, date: str, turns: list[dict]) -> list[dict]:
        prompt = (
            f"{REQUEST_HEAD}\n\n오늘 날짜: {korean_date(date)}\n\n"
            f"[지금 기억 목록]\n{store_text(self._lines_after(session - 1))}\n\n"
            f"[오늘 대화]\n{dialogue_text(turns)}\n\n{rules_for(self.variant, self._setting('m_prompt', 'v3'))}\n\n{OUTPUT_FORMAT}"
        )
        return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}]

    def pick_messages(self, date: str, turns: list[dict], candidates: list[int]) -> list[dict]:
        """6-2절 틀: {…} 세 곳만 채운다."""
        prompt = (PICK_REQUEST_V4.replace("{오늘 날짜}", korean_date(date))
                  .replace("{후보 턴마다: [t{N-1} 사용자] … / [t{N-1} 자비스] … / [t{N} 사용자] …}",
                           pick_turns_text(turns, candidates))
                  .replace("{4절 출력 형식}", OUTPUT_FORMAT))
        return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}]

    def missing_messages(self, date: str, turns: list[dict], lines: list[dict]) -> list[dict]:
        """7-1절 틀: 지금 기억 목록은 앞의 묻기를 적용한 뒤의 current 줄, 규칙은 그 방식의 v4 규칙."""
        prompt = (MISSING_REQUEST_V4.replace("{오늘 날짜}", korean_date(date))
                  .replace("{앞의 묻기를 적용한 뒤의 current 줄. 형식은 2절과 같음}", store_text(lines))
                  .replace("{2절과 같음}", dialogue_text(turns))
                  .replace("{3절 작업 종류와 규칙}", rules_for(self.variant, "v4"))
                  .replace("{4절 출력 형식}", OUTPUT_FORMAT))
        return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}]

    def _ask(self, session: int, messages: list[dict], tag: str, mark: dict, empty_ok: bool = False):
        """JSON 다시 묻기 최대 3번 (같은 요청 그대로). (작업 목록 또는 None, 시도 수, 마지막 응답, 받은 형식)"""
        settings = self._run.settings
        ops, attempts, completion, received = None, 0, None, None
        for attempt in range(1, JSON_ATTEMPTS + 1):
            attempts = attempt
            completion = self._client.complete(
                tag=tag if attempt == 1 else f"{tag} try{attempt}",  # 같은 요청을 그대로 다시 보낸다
                model=getattr(settings, "memo_model", None) or settings.jarvis_model,  # memo_model이 없으면 자비스 두뇌
                messages=messages,
                temperature=settings.jarvis_temperature,
                max_tokens=MAX_TOKENS,
                reasoning_effort=settings.reasoning_effort,
            )
            ops, received = parse_ops(completion.content)
            if ops is None and empty_ok and is_empty_object(completion.content):  # 지시문 v6 7-3절: {} = 할 일 없음
                ops, received = [], "empty"
            self._log({"session": session, **mark, "event": "json", "try": attempt, "ok": ops is not None,
                       "format": received})
            if ops is not None:
                break
        return ops, attempts, completion, received

    def _apply_all(self, session: int, store: "Store", ops, check, mark: dict) -> list[dict]:
        results = []
        for index, op in enumerate(ops or []):
            applied, reason, ids = check(op)
            match = store.match if applied else None
            results.append({"applied": applied, "reason": reason, "match": match})
            entry = {"session": session, **mark, "event": "op", "index": index, "op": op,
                     "result": "applied" if applied else "dropped", "reason": reason, "ids": ids, "match": match,
                     "jarvis_words": store.words}
            if store.example_check:
                entry["example_words"] = store.examples
            self._log(entry)
        return results

    def end_session(self, session: int, date: str, turns: list[dict]) -> None:
        """첫 번째 묻기(2절) 적용 → (m_pick_pass) 두 번째 묻기(6절) → (m_missing_pass) 세 번째 묻기(7절). 같은 Store에 차례로."""
        if self._snapshot_path(session).exists():  # 이미 적용한 세션 (이어서 실행)
            return
        extended = self.extended()
        base_tag = f"memo {self.variant} s{session:02d}"
        mark = (lambda name: {"pass": name}) if extended else (lambda name: {})
        previous = self._snapshot(session - 1)
        store = Store([dict(l) for l in previous["lines"]], previous["next_id"], self.variant, session, date, turns)
        store.example_check = extended
        store.chose_context = self._setting("m_chose_context", False)
        store.quote_words = self._setting("m_quote_words", False)
        store.evidence_v2 = self._setting("m_evidence_v2", False)
        before = len(store.lines)

        ops, attempts, completion, received = self._ask(session, self.request_messages(session, date, turns),
                                                        base_tag, mark("main"), empty_ok=extended)
        results = self._apply_all(session, store, ops, store.apply, mark("main"))
        passes = {"main": self._pass_summary(True, attempts, ops is None, results, completion)}

        if extended:
            candidates = [c["turn"] for c in pick_candidates(turns)] if self._setting("m_pick_pass", False) else []
            pick = {"asked": False, "candidates": candidates}
            main_chose = {l["evidence"]["turn"] for l in store._today() if l["source"] == "user_chose"}
            if candidates:  # 후보가 없으면 묻지 않는다 (호출 0번)
                p_ops, p_attempts, p_completion, _ = self._ask(
                    session, self.pick_messages(date, turns, candidates), f"{base_tag} pick", mark("pick"), True)
                p_results = self._apply_all(session, store, p_ops,
                                            lambda op: store.apply_pick(op, candidates, main_chose), mark("pick"))
                pick.update(self._pass_summary(True, p_attempts, p_ops is None, p_results, p_completion))
            else:
                pick.update(self._pass_summary(False, 0, False, [], None))
            passes["pick"] = pick
            if self._setting("m_missing_pass", False):
                m_ops, m_attempts, m_completion, _ = self._ask(
                    session, self.missing_messages(date, turns, store.lines), f"{base_tag} missing", mark("missing"),
                    True)
                m_results = self._apply_all(session, store, m_ops, store.apply_missing, mark("missing"))
                passes["missing"] = self._pass_summary(True, m_attempts, m_ops is None, m_results, m_completion)
            else:
                passes["missing"] = self._pass_summary(False, 0, False, [], None)

        assert len(store.lines) >= before, "기억 줄 수가 줄었다 (지우는 길은 없어야 한다)"
        all_results = results + [r for name in ("pick", "missing") if name in passes for r in passes[name].pop("_results")]
        passes["main"].pop("_results")
        dropped: dict[str, int] = {}
        for r in all_results:
            if not r["applied"]:
                dropped[r["reason"]] = dropped.get(r["reason"], 0) + 1
        tokens, source = completion.answer_tokens
        snapshot = {
            "session": session, "date": date, "variant": self.variant, "next_id": store.next_id, "lines": store.lines,
            "json_attempts": attempts, "json_failed": ops is None, "json_format": received, "ops_total": len(all_results),
            "ops_applied": sum(r["applied"] for r in all_results), "ops_dropped": dropped,
            "ops_by_pieces": sum(r["match"] == "pieces" for r in all_results),
            "tokens": tokens, "tokens_source": source,
        }
        if extended:
            snapshot["passes"] = passes
        write_json(self._snapshot_path(session), snapshot)
        write_json(self._run.memory_dir / "m_store.json", {"next_id": store.next_id, "lines": store.lines})

    @staticmethod
    def _pass_summary(asked: bool, attempts: int, failed: bool, results: list[dict], completion) -> dict:
        dropped: dict[str, int] = {}
        for r in results:
            if not r["applied"]:
                dropped[r["reason"]] = dropped.get(r["reason"], 0) + 1
        return {"asked": asked, "attempts": attempts, "json_failed": failed, "ops_total": len(results),
                "ops_applied": sum(r["applied"] for r in results), "ops_dropped": dropped,
                "tokens": completion.answer_tokens[0] if completion is not None else 0, "_results": results}

    # --- 저장 ---
    def _log(self, entry: dict) -> None:
        path = self._run.logs_dir / "m_ops.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as log:
            log.write(json.dumps({"time": dt.datetime.now().isoformat(timespec="seconds"), "variant": self.variant,
                                  **entry}, ensure_ascii=False) + "\n")

    def _snapshot(self, session: int) -> dict:
        path = self._snapshot_path(session)
        return read_json(path) if path.exists() else {"lines": [], "next_id": 0}

    def _lines_after(self, session: int) -> list[dict]:
        return self._snapshot(session)["lines"]

    def _snapshot_path(self, session: int):
        return self._run.memory_dir / "m_history" / f"session_{session:02d}.json"
