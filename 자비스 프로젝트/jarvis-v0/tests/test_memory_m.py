"""기억 M 오프라인 테스트 (1단계 설계 v4 2-7절 6번 (가)~(사)와 v3·v4 추가). API 호출 없음.

지시문 기준: 옵시디언 `1단계/1-1 메모 지시문 v3.md` 1~5절의 코드 블록을 글자 그대로 옮긴 DOC_* 상수.
옵시디언 볼트가 이 컴퓨터에 있으면 문서와 DOC_*가 같은지도 확인한다.
"""
import json
import random
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

CODE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(CODE))

import memory_m
from config import Run, write_json
from groq_client import GroqClient
from jarvis import Jarvis, make_memory, system_prompt
from memory_a import SummaryNoteMemory
from memory_m import Store, StructuredMemory, normalize, render
from test_offline import Workspace, ok
from test_plus_stage import logged_request, main_turns

DOC_PATH = Path("C:/[나의 뇌구조] obsidian/나의 뇌구조/01-PROJECTS/사업/자비스 프로젝트/1단계/1-1 메모 지시문 v3.md")

# 1-1 메모 지시문 v3 1~5절 코드 블록 (글자 그대로)
DOC_SYSTEM = '너는 개인 비서의 장기 기억을 관리한다. 기억은 지우지 않고, 필요한 작업만 JSON으로 낸다.'
DOC_REQUEST = '오늘 대화를 보고, 사용자에 대한 기억 목록에 할 작업을 JSON으로만 출력해줘.\n\n오늘 날짜: {오늘 날짜, 예: 2026년 12월 3일 목요일}\n\n[지금 기억 목록]\n{지금(current) 줄을 한 줄에 하나씩: id | 종류 | 출처 | 내용. 없으면 "(아직 없음)"}\n\n[오늘 대화]\n{[t1 사용자] … / [t1 자비스] … 형식으로 턴마다}\n\n{3절 작업 종류와 규칙}\n\n{4절 출력 형식}'
DOC_RULES = '작업 종류:\n- add: 새 사실을 더한다.\n- update: 지금 기억 중 바뀐 것을 새 내용으로 바꾼다. target에 바꿀 줄의 id를 쓴다.\n- retire: 더 이상 맞지 않는 기억을 \'예전\'으로 표시한다. 기록은 남고, 대화 때는 보이지 않는다. target에 그 줄의 id를 쓴다.\n기억을 지우는 작업은 없다.\n\n종류(kind): 프로필, 선호, 사람, 일정, 계획, 고름, 거절, 기타 중 하나.\n출처(source): user_said, user_chose, jarvis_only 중 하나.\n\n가장 중요한 규칙:\n1. 사용자가 자기 자신, 주변 사람, 일정, 사는 곳, 하는 일, 취향, 바뀐 상황에 대해 말한 사실은 모두 적는다. 부탁이나 질문 속에 섞여 있어도 적고, 사용자가 아무것도 고르지 않았어도 적는다. source는 "user_said"다.\n   예: "나 인천 연수구 사는데 맛집 추천해줘" → add, kind "프로필", text "인천 연수구에 산다"\n   예: "4월 6일에 이모 댁에 가기로 했어. 뭐 사 가지?" → add, kind "일정", text "4월 6일에 이모 댁에 간다"\n2. 오늘 대화를 첫 턴부터 마지막 턴까지 모두 읽고, 턴마다 규칙 1에 맞는 사실이 있는지 본다. 마지막 턴만 보고 판단하지 않는다.\n\n그 밖의 규칙:\n3. 사용자가 자비스의 추천이나 제안 중에서 고르거나 받아들이면 kind "고름", source "user_chose"로 적는다. 무엇을 골랐는지 내용에 구체적으로 적는다. 사용자가 "그걸로", "너가 말한 것들"처럼 말하면 자비스 말을 보고 그게 무엇인지 풀어서 적는다. chosen_from에 그 추천을 한 자비스 턴 번호를 쓴다.\n4. 사용자가 자비스의 추천을 거절하면 kind "거절", source "user_said"로 적는다. 무엇을 거절했고, 대신 무엇을 원한다고 했는지 적는다.\n{M1} 5. 자비스가 추천만 하고 사용자가 고르지도 거절하지도 않은 추천 내용은 적지 않는다. 적지 않는 것은 자비스의 추천 내용뿐이다. 같은 턴에서 사용자가 말한 사실은 규칙 1대로 적는다.\n{M2} 5. 자비스가 추천만 하고 사용자가 고르지도 거절하지도 않은 추천 내용은 kind "기타", source "jarvis_only"로 "자비스가 ~를 추천함 (사용자는 정하지 않음)"이라고 적는다. evidence에는 그 추천을 부탁한 사용자 턴을 쓰고, 부탁 없이 자비스가 먼저 추천했으면 그 추천 바로 앞의 사용자 턴을 쓴다. 같은 턴에서 사용자가 말한 사실은 규칙 1대로 따로 적는다.\n6. 모든 작업에는 evidence를 붙인다. evidence.turn은 근거가 되는 사용자 턴 번호이고, evidence.quote는 그 사용자 말에서 글자 그대로 옮긴 문구다. 여러 문장을 옮길 때는 순서를 바꾸지 않는다. 자비스 말은 quote로 쓸 수 없다.\n7. 사용자가 "하겠다", "해볼게"처럼 앞으로 할 일로 말한 것은 kind "계획"으로 적는다. 이미 했다고 적지 않는다.\n8. text는 그 줄만 읽어도 뜻이 통하는 문장으로 쓴다. 날짜·이름·장소·물건은 사용자가 쓴 표현 그대로 쓴다. "오케이 한번 해볼게", "그걸로 할게"처럼 사용자 말을 그대로 베끼지 말고, 무엇을 하는지 풀어서 쓴다.\n   예: 자비스가 우쿨렐레와 칼림바를 추천했고 사용자가 "오케이 첫 번째 걸로 할게"라고 하면 → kind "고름", text "새 취미 악기로 우쿨렐레를 고름"\n9. 사용자의 질문이나 부탁 자체("어떻게 연습해야 할까?", "~ 알려줘")는 사실이 아니므로 적지 않는다. 그 안에 들어 있는 사실만 규칙 1대로 적는다.\n10. 한 줄에는 사실 하나만 적는다. 지금 기억에 이미 같은 내용이 있으면 다시 적지 않는다.\n11. 사용자가 말하지 않은 내용과 자비스의 설명·조언은 적지 않는다.\n12. 오늘 새로 할 작업이 없으면 빈 목록을 낸다.'
DOC_FORMAT = 'JSON만 출력한다. 설명은 쓰지 않는다.\n{"ops": [\n  {"op": "add", "kind": "...", "source": "...", "text": "...", "evidence": {"turn": 번호, "quote": "..."}, "chosen_from": {"turn": 번호}},\n  {"op": "update", "target": "id", "kind": "...", "source": "...", "text": "...", "evidence": {"turn": 번호, "quote": "..."}},\n  {"op": "retire", "target": "id", "evidence": {"turn": 번호, "quote": "..."}}\n]}\nchosen_from은 source가 user_chose일 때만 쓴다.'
DOC_DISPLAY = '사용자에 대한 기억 (지금 기준):\n[프로필]\n- {내용}\n[선호]\n- {내용}\n[사람]\n- {내용}\n[일정]\n- {내용}\n[계획]\n- {내용}\n[사용자가 고른 것]\n- {내용}\n[사용자가 거절한 것]\n- {내용}\n[기타]\n- {내용}\n{M2만} [자비스가 추천했지만 사용자가 정하지 않은 것]\n- {내용}'

TURNS = [  # 설계 2-2절 예시처럼: 자비스 t1이 추천, 사용자 t2가 고름
    {"user": "요즘 저녁은 채식으로 먹고 있거든. 맵게 먹을 수 있는 채식 저녁 메뉴 있을까?",
     "assistant": "1. 매운 두부 스테이크 2. 스파이시 콩나물 비빔밥"},
    {"user": "매운 두부 스테이크 맛있겠다 이걸로 먹어야겠어", "assistant": "좋아요! 레시피는 이렇습니다."},
    {"user": "나 대전 유성구 사는데, 산책 코스 골라줘.", "assistant": "유성천 따라 걷기를 추천해요."},
]


def store(variant="M1", lines=None, turns=TURNS):
    return Store(lines or [], len(lines or []), variant, 3, "2026-12-03", turns)


def add(quote, turn=1, source="user_said", kind="선호", text="사실", **extra):
    return {"op": "add", "kind": kind, "source": source, "text": text, "evidence": {"turn": turn, "quote": quote}, **extra}


def doc_rules(variant: str) -> str:
    keep, drop = ("{M1} ", "{M2} ") if variant == "M1" else ("{M2} ", "{M1} ")
    return "\n".join(l.replace(keep, "") for l in DOC_RULES.splitlines() if not l.startswith(drop))


class InstructionText(unittest.TestCase):
    """메모 AI 지시문과 보여주기 형식이 문서와 글자 그대로 같다."""

    @unittest.skipUnless(DOC_PATH.exists(), "옵시디언 볼트 없음")
    def test_constants_match_obsidian_document(self):
        blocks = re.findall(r"```text\n(.*?)\n```", DOC_PATH.read_text(encoding="utf-8"), re.S)
        self.assertEqual(blocks, [DOC_SYSTEM, DOC_REQUEST, DOC_RULES, DOC_FORMAT, DOC_DISPLAY])

    def test_system_rules_and_format(self):
        self.assertEqual(memory_m.SYSTEM, DOC_SYSTEM)
        self.assertEqual(memory_m.OUTPUT_FORMAT, DOC_FORMAT)
        for variant in ("M1", "M2"):
            self.assertEqual(memory_m.rules_for(variant), doc_rules(variant))
        self.assertNotEqual(memory_m.rules_for("M1"), memory_m.rules_for("M2"))
        diff = set(memory_m.rules_for("M1").splitlines()) ^ set(memory_m.rules_for("M2").splitlines())
        self.assertEqual(len(diff), 2)  # 규칙 4 한 줄만 다르다

    def test_request_body_fills_only_the_braces(self):
        class FakeRun:
            class settings:
                m_variant = "M2"
            memory_dir = Path("없는-경로")
        memory = StructuredMemory(FakeRun, None)
        messages = memory.request_messages(3, "2026-12-03", TURNS)
        self.assertEqual(messages[0], {"role": "system", "content": DOC_SYSTEM})
        dialogue = "\n".join(f"[t{i} 사용자] {t['user']}\n[t{i} 자비스] {t['assistant']}" for i, t in enumerate(TURNS, 1))
        expected = (DOC_REQUEST
                    .replace("{오늘 날짜, 예: 2026년 12월 3일 목요일}", "2026년 12월 3일 목요일")
                    .replace('{지금(current) 줄을 한 줄에 하나씩: id | 종류 | 출처 | 내용. 없으면 "(아직 없음)"}', "(아직 없음)")
                    .replace("{[t1 사용자] … / [t1 자비스] … 형식으로 턴마다}", dialogue)
                    .replace("{3절 작업 종류와 규칙}", doc_rules("M2"))
                    .replace("{4절 출력 형식}", DOC_FORMAT))
        self.assertEqual(messages[1], {"role": "user", "content": expected})

    def test_display_format(self):
        kinds = ["프로필", "선호", "사람", "일정", "계획", "고름", "거절", "기타"]
        lines = [{"id": f"m{i:03d}", "text": f"내용{i}", "kind": k, "source": "user_said", "status": "current"}
                 for i, k in enumerate(kinds, 1)]
        lines.append({"id": "m009", "text": "내용9", "kind": "기타", "source": "jarvis_only", "status": "current"})
        lines.append({"id": "m010", "text": "예전 내용", "kind": "프로필", "source": "user_said", "status": "past"})
        filled = iter(f"- 내용{i}" for i in range(1, 10))
        doc = [next(filled) if l == "- {내용}" else l for l in DOC_DISPLAY.splitlines()]
        m2 = "\n".join(l.replace("{M2만} ", "") for l in doc)
        m1 = "\n".join(l for l in doc[:-2])
        self.assertEqual(render(lines, "M2"), m2)
        self.assertEqual(render(lines, "M1"), m1)
        self.assertEqual(render([], "M1"), "")  # 기억이 없으면 기억 부분을 넣지 않는다

    def test_dialogue_has_turn_numbers(self):
        self.assertEqual(memory_m.dialogue_text(TURNS[:1]),
                         "[t1 사용자] " + TURNS[0]["user"] + "\n[t1 자비스] " + TURNS[0]["assistant"])


class Evidence(unittest.TestCase):
    """(가) 근거 문구가 사용자 말에 없으면 버린다. 자비스 말에만 있어도 버린다."""

    def test_quote_missing_or_only_in_jarvis_is_dropped(self):
        s = store()
        applied, why, _ = s.apply(add("고기를 좋아한다"))
        self.assertEqual((applied, why), (False, "근거 문구가 사용자 말에 없음"))
        applied, why, _ = s.apply(add("스파이시 콩나물 비빔밥", turn=1))
        self.assertEqual((applied, why), (False, "근거 문구가 사용자 말에 없음 (자비스 말에만 있음)"))
        applied, why, _ = s.apply(add("매운 두부 스테이크 맛있겠다", turn=1))  # 다른 턴의 사용자 말
        self.assertFalse(applied)
        self.assertEqual(s.lines, [])

    def test_spaces_and_punctuation_are_ignored(self):
        s = store()
        applied, why, ids = s.apply(add("요즘 저녁은 채식으로먹고 있거든!!", turn=1))
        self.assertTrue(applied, why)
        self.assertEqual(s.lines[0]["evidence"], {"session": 3, "turn": 1, "quote": "요즘 저녁은 채식으로먹고 있거든!!"})
        self.assertEqual(normalize("12월 24일, 크리스마스이브!"), "12월24일크리스마스이브")

    def test_bad_turn_or_empty_quote_is_dropped(self):
        s = store()
        for op, why in [(add("채식", turn=9), "evidence.turn이 오늘 대화의 턴이 아님"),
                        (add("...", turn=1), "evidence.quote 없음"),
                        ({"op": "add", "kind": "선호", "source": "user_said", "text": "x"}, "evidence 없음"),
                        (add("채식", kind="취미"), "kind가 목록에 없음"),
                        ({"op": "delete", "target": "m001"}, "op가 add·update·retire가 아님")]:
            self.assertEqual(s.apply(op)[:2], (False, why))


SPA_TURNS = [  # 점검 실행 m1-r1-attempt1 세션 2처럼: 사용자 턴이 두 문장, 인용은 두 문장 순서를 바꿈
    {"user": "기념일 선물 고민 중이야", "assistant": "1. 향수 2. 스파/마사지 쿠폰"},
    {"user": "스파/마사지 쿠폰 좋다 이걸로 해야겠다\n스파/마사지는 여자친구랑 같이 할 수 있지?",
     "assistant": "네, 커플 코스도 있어요."},
]


class EvidencePieces(unittest.TestCase):
    """설계 v4 2-2절 코드 확인 1번: 통째로 없으면 문장 조각(. ? ! ~ 줄바꿈)마다 같은 턴 사용자 말에 있는지 본다."""

    def test_reordered_two_sentences_pass_by_pieces(self):
        s = store(turns=SPA_TURNS)
        quote = "스파/마사지는 여자친구랑 같이 할 수 있지? 스파/마사지 쿠폰 좋다 이걸로 해야겠다"
        applied, why, _ = s.apply(add(quote, turn=2, source="user_chose", kind="고름",
                                      text="기념일 선물로 스파/마사지 쿠폰을 고름", chosen_from={"turn": 1}))
        self.assertTrue(applied, why)
        self.assertEqual(s.match, "pieces")
        self.assertEqual(s.lines[0]["evidence"], {"session": 3, "turn": 2, "quote": quote})  # 인용은 받은 그대로 남긴다

    def test_whole_quote_is_counted_as_whole(self):
        s = store(turns=SPA_TURNS)
        self.assertTrue(s.apply(add("스파/마사지 쿠폰 좋다 이걸로 해야겠다", turn=2))[0])
        self.assertEqual(s.match, "whole")

    def test_one_missing_piece_drops(self):
        s = store(turns=SPA_TURNS)
        for quote in ["스파/마사지 쿠폰 좋다. 향수도 살래!",            # 둘째 조각이 사용자 말에 없음
                      "향수 2. 스파/마사지 쿠폰 좋다 이걸로 해야겠다",  # 첫 조각이 자비스 말
                      "스파/마사지는 여자친구랑 같이 할 수 있지? 기념일 선물 고민 중이야"]:  # 다른 턴의 사용자 말
            applied, why, _ = s.apply(add(quote, turn=2))
            self.assertFalse(applied, quote)
            self.assertTrue(why.startswith("근거 문구가 사용자 말에 없음"), why)
            self.assertIsNone(s.match)
        self.assertEqual(s.lines, [])

    def test_split_marks(self):
        s = store(turns=[{"user": "A안 좋아~ B안은 별로야! 그래서 C안으로 갈게. 정말?\n응", "assistant": "네"}])
        self.assertTrue(s.apply(add("응\n정말? 그래서 C안으로 갈게~ B안은 별로야. A안 좋아!"))[0])
        self.assertEqual(s.match, "pieces")

WALK_TURNS = [  # 점검 실행 m1-r1-attempt2 세션 1 m010처럼: 사용자는 고르라고만 했고 코스는 자비스가 냈다
    {"user": "나 대전 유성구 사는데 퇴근하고 산책하고 싶어서 그런데 산책 코스 골라줘",
     "assistant": "유성온천역 → 유성온천공원 → 유성천 따라 걷기를 추천해요."},
    {"user": "고마워", "assistant": "즐거운 산책 되세요!"},
]


class JarvisWordCheck(unittest.TestCase):
    """설계 v5 2-2절 코드 확인 6번 (자비스 단어 검사)과 2-7절 v5 추가의 테스트 4개."""

    WALK = dict(quote="산책 코스 골라줘", turn=1, kind="계획", text="유성온천공원 코스를 산책할 계획")

    def test_jarvis_course_as_user_said_is_dropped(self):
        s = store(turns=WALK_TURNS)
        applied, why, _ = s.apply(add(**self.WALK))
        self.assertEqual((applied, why), (False, "자비스 말에서 온 단어"))
        self.assertEqual(s.words, [{"word": "유성온천공원", "turns": [1]}])
        self.assertEqual(s.lines, [])

    def test_same_text_as_user_chose_passes(self):
        s = store(turns=WALK_TURNS)
        op = add(**{**self.WALK, "quote": "고마워", "turn": 2}, source="user_chose", chosen_from={"turn": 1})
        applied, why, _ = s.apply(op)
        self.assertTrue(applied, why)
        self.assertEqual(s.words, [])

    def test_text_with_only_user_words_passes(self):
        s = store(turns=WALK_TURNS)
        applied, why, _ = s.apply(add("나 대전 유성구 사는데", turn=1, kind="프로필", text="대전 유성구에 산다"))
        self.assertTrue(applied, why)
        applied, why, _ = s.apply(add("퇴근하고 산책하고 싶어서", turn=1, kind="계획", text="퇴근하고 산책하고 싶어 한다"))
        self.assertTrue(applied, why)

    def test_words_in_current_memory_pass(self):
        known = {"id": "m001", "text": "주말마다 유성온천공원을 걷는다", "kind": "선호", "source": "user_said",
                 "evidence": {"session": 1, "turn": 1, "quote": "x"}, "chosen_from": None, "status": "current",
                 "replaced_by": None, "date": "2026-12-01"}
        s = store(lines=[known], turns=WALK_TURNS)
        applied, why, _ = s.apply(add(**self.WALK))
        self.assertTrue(applied, why)
        # '예전' 줄에만 있는 단어는 지금 기억이 아니므로 걸린다
        s = store(lines=[{**known, "status": "past"}], turns=WALK_TURNS)
        self.assertFalse(s.apply(add(**self.WALK))[0])

    def test_particles_are_stripped_even_from_two_letter_words(self):
        self.assertEqual(memory_m.text_words("역을 놓칠 뻔했다"), ["역", "놓칠", "뻔했다"])
        self.assertEqual(memory_m.text_words("유성온천역 → 유성온천공원/유성천·걷기"), ["유성온천역", "유성온천공원", "유성천", "걷기"])
        self.assertEqual(memory_m.text_words("하은이에게 민지랑 부산으로"), ["하은이", "민지", "부산"])
        self.assertEqual(memory_m.text_words("이 가"), ["이", "가"])  # 조사만 남는 말은 그대로

    def test_threshold_two_letter_words_need_two(self):
        turns = [{"user": "저녁 메뉴 골라줘", "assistant": "두부 김밥 어때요? 국수도 좋아요."}]
        s = store(turns=turns)
        self.assertTrue(s.apply(add("저녁 메뉴 골라줘", text="저녁 메뉴로 두부"))[0])  # 2글자 1개는 통과
        s = store(turns=turns)
        applied, why, _ = s.apply(add("저녁 메뉴 골라줘", text="저녁 메뉴로 두부랑 김밥"))
        self.assertEqual((applied, why), (False, "자비스 말에서 온 단어"))
        self.assertEqual([w["word"] for w in s.words], ["두부", "김밥"])


class ChosenFrom(unittest.TestCase):
    """(나) user_chose인데 chosen_from이 사용자 턴이거나 뒤 턴이면 버린다."""

    def chose(self, chosen):
        return add("매운 두부 스테이크 맛있겠다 이걸로 먹어야겠어", turn=2, source="user_chose", kind="고름",
                   text="매운 두부 스테이크를 먹기로 함", chosen_from=chosen)

    def test_user_turn_same_or_later_turn_dropped(self):
        s = store()
        self.assertEqual(s.apply(self.chose({"turn": 2}))[:2], (False, "chosen_from이 고른 사용자 턴보다 앞이 아님"))
        self.assertEqual(s.apply(self.chose({"turn": 3}))[:2], (False, "chosen_from이 고른 사용자 턴보다 앞이 아님"))
        self.assertEqual(s.apply(self.chose({"turn": 1, "role": "사용자"}))[:2], (False, "chosen_from이 사용자 턴"))
        self.assertEqual(s.apply(self.chose(None))[:2], (False, "user_chose인데 chosen_from 없음"))
        self.assertEqual(s.lines, [])

    def test_earlier_jarvis_turn_applied(self):
        s = store()
        applied, why, _ = s.apply(self.chose({"turn": 1}))
        self.assertTrue(applied, why)
        self.assertEqual(s.lines[0]["chosen_from"], {"session": 3, "turn": 1})
        self.assertEqual(render(s.lines, "M1"), "사용자에 대한 기억 (지금 기준):\n[사용자가 고른 것]\n- 매운 두부 스테이크를 먹기로 함 (사용자가 고름)")


class Update(unittest.TestCase):
    """(다) update하면 옛 줄은 past, 새 줄은 current가 되고 replaced_by가 이어진다."""

    def test_update_marks_old_past_and_links(self):
        s = store()
        s.apply(add("나 대전 유성구 사는데", turn=3, kind="프로필", text="대전 유성구에 산다"))
        moved = [{"user": "드디어 부산 해운대로 이사 왔어!", "assistant": "축하해요"}]
        s2 = Store(s.lines, s.next_id, "M1", 7, "2026-12-07", moved)
        applied, why, ids = s2.apply({"op": "update", "target": "m001", "kind": "프로필", "source": "user_said",
                                      "text": "부산 해운대에 산다", "evidence": {"turn": 1, "quote": "부산 해운대로 이사 왔어"}})
        self.assertTrue(applied, why)
        old, new = s2.lines
        self.assertEqual((old["status"], old["replaced_by"], new["status"], new["id"]), ("past", "m002", "current", "m002"))
        self.assertEqual(old["text"], "대전 유성구에 산다")  # 지우지 않는다
        self.assertEqual(render(s2.lines, "M1"), "사용자에 대한 기억 (지금 기준):\n[프로필]\n- 부산 해운대에 산다")
        # 이미 past인 줄은 다시 고칠 수 없다
        again = s2.apply({"op": "retire", "target": "m001", "evidence": {"turn": 1, "quote": "이사 왔어"}})
        self.assertEqual(again[:2], (False, "target이 current 줄이 아님"))

    def test_retire_keeps_line_as_past(self):
        s = store()
        s.apply(add("맵게 먹을 수 있는 채식 저녁 메뉴", turn=1, text="채식 저녁을 먹는다"))
        applied, _, _ = s.apply({"op": "retire", "target": "m001", "evidence": {"turn": 1, "quote": "채식"}})
        self.assertTrue(applied)
        self.assertEqual([(l["id"], l["status"], l["replaced_by"]) for l in s.lines], [("m001", "past", None)])
        self.assertEqual(render(s.lines, "M1"), "")


class NeverShrinks(unittest.TestCase):
    """(라) 어떤 입력에도 current와 past를 합친 줄 수가 줄지 않는다."""

    def test_random_ops(self):
        rng = random.Random(7)
        quotes = ["채식", "두부 스테이크", "대전 유성구", "없는 말", "", "유성천 따라 걷기"]
        lines, next_id = [], 0
        for step in range(300):
            s = Store(lines, next_id, rng.choice(["M1", "M2"]), 1, "2026-12-01", TURNS)
            before = len(s.lines)
            for _ in range(rng.randint(0, 6)):
                op = rng.choice([
                    add(rng.choice(quotes), turn=rng.randint(0, 4), source=rng.choice(memory_m.SOURCES + ("x",)),
                        kind=rng.choice(memory_m.KINDS), chosen_from={"turn": rng.randint(0, 4)}),
                    {"op": rng.choice(["update", "retire", "delete", "add"]), "target": f"m{rng.randint(1, 40):03d}",
                     "text": "새 값", "evidence": {"turn": rng.randint(1, 3), "quote": rng.choice(quotes)}},
                    rng.choice([None, "문자열", 3, [], {"op": "update"}]),
                ])
                s.apply(op)
                self.assertGreaterEqual(len(s.lines), before)
            lines, next_id = s.lines, s.next_id
        ids = [l["id"] for l in lines]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(lines)


class JarvisOnly(unittest.TestCase):
    """(마) M1은 jarvis_only를 저장하지 않고, M2는 저장하고 따로 묶어 보여준다."""

    OP = add("산책 코스 골라줘", turn=3, source="jarvis_only", kind="기타",
             text="자비스가 유성천 따라 걷기를 추천함 (사용자는 정하지 않음)")

    def test_m1_drops(self):
        s = store("M1")
        self.assertEqual(s.apply(dict(self.OP))[:2], (False, "M1은 jarvis_only를 저장하지 않음"))
        self.assertEqual(s.lines, [])

    def test_m2_stores_and_groups_separately(self):
        s = store("M2")
        s.apply(add("나 대전 유성구 사는데", turn=3, kind="프로필", text="대전 유성구에 산다"))
        s.apply(add("산책 코스 골라줘", turn=3, kind="기타", text="퇴근 후 산책하고 싶어 한다"))
        self.assertTrue(s.apply(dict(self.OP))[0])
        self.assertEqual(render(s.lines, "M2"), "\n".join([
            "사용자에 대한 기억 (지금 기준):", "[프로필]", "- 대전 유성구에 산다", "[기타]", "- 퇴근 후 산책하고 싶어 한다",
            "[자비스가 추천했지만 사용자가 정하지 않은 것]", "- 자비스가 유성천 따라 걷기를 추천함 (사용자는 정하지 않음)"]))
        self.assertNotIn("유성천", render(s.lines, "M1"))  # M1 보여주기에는 나오지 않는다


class EndSession(Workspace):
    """세션 끝 흐름: 메모 AI 호출 → 확인 → 적용 → 스냅숏·기록."""

    def setUp(self):
        super().setUp()
        self.run_ = Run.open("m", {"memory_type": "M", "m_variant": "M1", "script_version": "v3", "testset_version": "v6"})
        self.memory = make_memory("A", self.run_, GroqClient(self.run_))

    def play(self, session, replies, turns=TURNS):
        sent = []

        def post(url, headers=None, json=None, timeout=None):
            sent.append(json)
            return ok(replies[len(sent) - 1])

        with mock.patch("groq_client.requests.post", post):
            self.memory.end_session(session, f"2026-12-{session:02d}", turns)
        return sent

    def snapshot(self, session):
        return json.loads((self.run_.memory_dir / "m_history" / f"session_{session:02d}.json").read_text(encoding="utf-8"))

    def test_make_memory_and_ops_applied(self):
        self.assertIsInstance(self.memory, StructuredMemory)
        reply = json.dumps({"ops": [
            add("채식으로 먹고 있거든", turn=1, kind="선호", text="요즘 저녁은 채식으로 먹는다"),
            add("매운 두부 스테이크 맛있겠다", turn=2, source="user_chose", kind="고름", text="매운 두부 스테이크를 먹기로 함",
                chosen_from={"turn": 1}),
            add("유성천 따라 걷기", turn=3, text="유성천을 걷는다"),  # 자비스 말 → 버림
        ]}, ensure_ascii=False)
        sent = self.play(1, ["설명: " + reply])
        self.assertEqual(len(sent), 1)
        snap = self.snapshot(1)
        self.assertEqual((snap["ops_total"], snap["ops_applied"], snap["json_attempts"], snap["json_failed"]), (3, 2, 1, False))
        self.assertEqual(snap["ops_dropped"], {"근거 문구가 사용자 말에 없음 (자비스 말에만 있음)": 1})
        log = [json.loads(l) for l in (self.run_.logs_dir / "m_ops.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual([e.get("result") for e in log if e["event"] == "op"], ["applied", "applied", "dropped"])
        store_file = json.loads((self.run_.memory_dir / "m_store.json").read_text(encoding="utf-8"))
        self.assertEqual(store_file["lines"], snap["lines"])
        self.assertEqual(set(snap["lines"][0]), {"id", "text", "kind", "source", "evidence", "chosen_from", "status",
                                                 "replaced_by", "date"})
        # 다음 세션 대화의 시스템 프롬프트에 기억 M 형식이 들어간다
        prompt = system_prompt("2026-12-02", self.memory.label, self.memory.context_for_turn("", 2))
        self.assertTrue(prompt.endswith("\n\n사용자에 대한 기억 (지금 기준):\n[선호]\n- 요즘 저녁은 채식으로 먹는다\n"
                                        "[사용자가 고른 것]\n- 매운 두부 스테이크를 먹기로 함 (사용자가 고름)"))
        self.assertIn("m001 | 선호 | user_said | 요즘 저녁은 채식으로 먹는다",
                      self.memory.request_messages(2, "2026-12-02", TURNS)[1]["content"])
        self.assertEqual(self.play(1, []), [])  # 이미 적용한 세션은 다시 부르지 않는다

    def test_json_fails_three_times_keeps_memory(self):
        """(바) JSON이 3번 틀리면 그날 작업은 없고 기억은 그대로다."""
        self.play(1, [json.dumps({"ops": [add("채식으로 먹고 있거든", turn=1, text="채식")]}, ensure_ascii=False)])
        before = self.snapshot(1)["lines"]
        sent = self.play(2, ["JSON 아님", '{"ops": "틀림"}', '{"ops": [ 깨짐'])
        self.assertEqual(len(sent), 3)
        self.assertTrue(sent[0] == sent[1] == sent[2])  # 같은 요청을 그대로
        snap = self.snapshot(2)
        self.assertEqual((snap["lines"], snap["json_attempts"], snap["json_failed"], snap["ops_total"]), (before, 3, True, 0))
        tags = [json.loads(l)["tag"] for l in self.run_.api_log_path.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(tags[-3:], ["memo M1 s02", "memo M1 s02 try2", "memo M1 s02 try3"])
        log = [json.loads(l) for l in (self.run_.logs_dir / "m_ops.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual([e["ok"] for e in log if e["event"] == "json" and e["session"] == 2], [False, False, False])

    def test_bare_array_is_accepted_and_format_logged(self):
        """점검 실행 m1-r1-attempt0: 메모 AI가 {"ops": ...} 없이 배열만 냈다. 배열도 작업 목록으로 받고 형식을 남긴다."""
        array = json.dumps([add("채식으로 먹고 있거든", turn=1, text="채식")], ensure_ascii=False)
        sent = self.play(1, ["```json\n" + array + "\n```"])
        self.assertEqual(len(sent), 1)
        snap = self.snapshot(1)
        self.assertEqual((snap["json_failed"], snap["json_format"], snap["ops_applied"]), (False, "array", 1))
        self.play(2, ['{"ops": []}'])
        self.assertEqual(self.snapshot(2)["json_format"], "object")
        log = [json.loads(l) for l in (self.run_.logs_dir / "m_ops.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual([e["format"] for e in log if e["event"] == "json"], ["array", "object"])
        import report
        self.assertEqual(report.m_stats(self.run_)["json_formats"], {"object": 1, "array": 1})
        self.assertEqual(memory_m.parse_ops('[1, 2'), (None, None))
        self.assertEqual(memory_m.parse_ops('{"ops": [{"op": "add"}]}')[1], "object")
        self.assertEqual(memory_m.parse_ops('[]'), ([], "array"))

    def test_pieces_count_in_log_snapshot_and_report(self):
        quote = "스파/마사지는 여자친구랑 같이 할 수 있지? 스파/마사지 쿠폰 좋다 이걸로 해야겠다"
        reply = json.dumps({"ops": [add(quote, turn=2, text="스파/마사지 쿠폰을 사기로 함"),
                                    add("기념일 선물 고민 중이야", turn=1, text="기념일 선물을 고민 중"),
                                    add("향수도 살래. 스파/마사지 쿠폰 좋다", turn=2, text="향수")]}, ensure_ascii=False)
        self.play(1, [reply], turns=SPA_TURNS)
        snap = self.snapshot(1)
        self.assertEqual((snap["ops_applied"], snap["ops_by_pieces"]), (2, 1))
        log = [json.loads(l) for l in (self.run_.logs_dir / "m_ops.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual([e["match"] for e in log if e["event"] == "op"], ["pieces", "whole", None])
        import report
        self.assertEqual(report.m_stats(self.run_)["ops_by_pieces"], 1)

    def test_jarvis_words_logged_and_counted_apart_from_evidence(self):
        reply = json.dumps({"ops": [add("산책 코스 골라줘", turn=1, kind="계획", text="유성온천공원 코스를 산책할 계획"),
                                    add("나 대전 유성구 사는데", turn=1, kind="프로필", text="대전 유성구에 산다")]},
                           ensure_ascii=False)
        self.play(1, [reply], turns=WALK_TURNS)
        snap = self.snapshot(1)
        self.assertEqual((snap["ops_applied"], snap["ops_dropped"]), (1, {"자비스 말에서 온 단어": 1}))
        log = [json.loads(l) for l in (self.run_.logs_dir / "m_ops.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual([e["jarvis_words"] for e in log if e["event"] == "op"],
                         [[{"word": "유성온천공원", "turns": [1]}], []])
        import report
        stats = report.m_stats(self.run_)
        self.assertEqual((stats["jarvis_word_dropped"], stats["evidence_dropped"]), (1, 0))

    def test_json_retry_then_success(self):
        sent = self.play(1, ["틀림", '{"ops": []}'])
        self.assertEqual(len(sent), 2)
        self.assertEqual((self.snapshot(1)["json_attempts"], self.snapshot(1)["json_failed"]), (2, False))


def dated_line(id_, text, kind="선호", source="user_said", status="current", date="2026-12-08"):
    return {"id": id_, "text": text, "kind": kind, "source": source, "evidence": {"session": 1, "turn": 1, "quote": "x"},
            "chosen_from": {"session": 1, "turn": 1} if source == "user_chose" else None, "status": status,
            "replaced_by": None, "date": date}


DATED = [
    dated_line("m001", "대전 유성구에 산다", kind="프로필", date="2026-12-01"),
    dated_line("m002", "채식 저녁을 먹는다", status="past", date="2026-12-03"),
    dated_line("m003", "삼겹살을 먹고 싶다"),
    dated_line("m004", "스파/마사지 쿠폰을 고름", kind="고름", source="user_chose", date="2026-12-02"),
    dated_line("m005", "자비스가 유성천 따라 걷기를 추천함 (사용자는 정하지 않음)", kind="기타", source="jarvis_only",
               date="2026-12-01"),
]


class ShowDate(unittest.TestCase):
    """1단계 설계 v6 2-9-1절 ①: m_show_date가 참이면 줄마다 적은 날 "(N월 N일) "을 붙인다."""

    def test_default_false_is_unchanged(self):
        from config import Settings
        self.assertFalse(Settings().m_show_date)
        for variant in ("M1", "M2"):
            self.assertEqual(render(DATED, variant, False), render(DATED, variant))
        self.assertEqual(render(DATED, "M2"), "\n".join([
            "사용자에 대한 기억 (지금 기준):", "[프로필]", "- 대전 유성구에 산다", "[선호]", "- 삼겹살을 먹고 싶다",
            "[사용자가 고른 것]", "- 스파/마사지 쿠폰을 고름 (사용자가 고름)",
            "[자비스가 추천했지만 사용자가 정하지 않은 것]", "- 자비스가 유성천 따라 걷기를 추천함 (사용자는 정하지 않음)"]))

    def test_true_adds_prefix_including_jarvis_only_and_hides_past(self):
        self.assertEqual(render(DATED, "M2", True), "\n".join([
            "사용자에 대한 기억 (지금 기준):", "[프로필]", "- (12월 1일) 대전 유성구에 산다", "[선호]", "- (12월 8일) 삼겹살을 먹고 싶다",
            "[사용자가 고른 것]", "- (12월 2일) 스파/마사지 쿠폰을 고름 (사용자가 고름)",
            "[자비스가 추천했지만 사용자가 정하지 않은 것]",
            "- (12월 1일) 자비스가 유성천 따라 걷기를 추천함 (사용자는 정하지 않음)"]))
        self.assertNotIn("채식", render(DATED, "M2", True))  # past 줄은 여전히 보이지 않는다
        self.assertNotIn("유성천", render(DATED, "M1", True))  # M1은 jarvis_only 묶음이 없다
        self.assertEqual(render([], "M1", True), "")

    def test_setting_reaches_chat_and_quiz(self):
        from config import Settings

        class FakeRun:
            memory_dir = Path("unused")
            settings = Settings(memory_type="M", m_variant="M2", m_show_date=True)

        memory = StructuredMemory(FakeRun, GroqClient.__new__(GroqClient))
        with mock.patch.object(memory, "_lines_after", return_value=DATED):
            self.assertEqual(memory.context_for_quiz([], 10), render(DATED, "M2", True))
            self.assertEqual(memory.context_for_turn("", 2), render(DATED, "M2", True))

    @unittest.skipUnless((CODE / "logs" / "m2-r3" / "api_calls.jsonl").exists(), "본 실행 기록 없음")
    def test_default_matches_prompts_sent_in_main_runs(self):
        """기본값(false)으로 다시 만든 대화·퀴즈 시스템 프롬프트가 본 실행(m1-r1, m2-r3)에서 실제로 보낸 것과 글자까지 같다."""
        from config import Settings
        from quiz import session_date
        style = "답은 자연스럽고 간결하게, 보통 세 문장 이내로 한다."
        for name, variant in (("m1-r1", "M1"), ("m2-r3", "M2")):
            class FakeRun:
                memory_dir = CODE / "memory" / name
                settings = Settings(memory_type="M", m_variant=variant)

            memory = StructuredMemory(FakeRun, GroqClient.__new__(GroqClient))
            sent = {}
            for line in (CODE / "logs" / name / "api_calls.jsonl").read_text(encoding="utf-8").splitlines():
                record = json.loads(line)
                if record["attempt"] == 1:
                    sent.setdefault(record["tag"], record["request"]["messages"][0]["content"])
            checked = 0
            for cp in (1, 3, 5, 10):
                expected = system_prompt(session_date(cp), memory.label, memory.context_for_quiz([], cp))
                for tag in [t for t in sent if t.startswith(f"quiz A cp{cp:02d} ")]:
                    self.assertEqual(sent[tag], expected, f"{name} {tag}")
                    checked += 1
            for session in range(2, 11):
                date = json.loads((CODE / "results" / name / "conversations" / "A" / f"session_{session:02d}.json")
                                  .read_text(encoding="utf-8"))["date"]
                expected = system_prompt(date, memory.label, memory.context_for_turn("", session), style=style)
                # 고정 답 턴은 API를 부르지 않으므로 그 세션의 대화 호출 전부를 본다 (세션 안에서 기억은 같다)
                tags = [t for t in sent if t.startswith(f"chat A s{session:02d} t")]
                self.assertTrue(tags, f"{name} s{session}")
                for tag in tags:
                    self.assertEqual(sent[tag], expected, f"{name} {tag}")
                    checked += 1
            self.assertGreater(checked, 30)


class TypeAUnchanged(Workspace):
    """(사) memory_type=A로 돌리면 기존 동작과 글자까지 같다."""

    def test_old_configs_read_as_a(self):
        with mock.patch.dict("os.environ", {"JARVIS_DATA_ROOT": str(CODE)}):
            for name in ("main", "trial", "p1-A-r1", "pg-A3", "p2-A2-r2"):
                self.assertEqual(Run.open(name).settings.memory_type, "A")

    def test_memo_request_and_chat_prompt_identical_to_main_logs(self):
        run = Run.open("a")
        memory = make_memory("A", run, GroqClient(run))
        self.assertIsInstance(memory, SummaryNoteMemory)
        snapshot = run.memory_dir / "a_history" / "session_01.json"
        snapshot.parent.mkdir(parents=True)
        snapshot.write_bytes((CODE / "memory/main/a_history/session_01.json").read_bytes())
        memory.end_session(2, "2026-12-02", main_turns(2))
        self.assertEqual(self.groq.requests[-1], logged_request("memo A s02"))
        # 대화 시스템 프롬프트 (세션 2 첫 턴): main 로그와 같다
        jarvis = Jarvis(memory, GroqClient(run), run, "A")
        jarvis.reply(2, "2026-12-02", [], main_turns(2)[0]["user"], "chat A s02 t0")
        self.assertEqual(self.groq.requests[-1]["messages"], logged_request("chat A s02 t0")["messages"])

    def test_system_prompt_with_label_unchanged(self):
        self.assertEqual(system_prompt("2026-12-02", "사용자에 대한 메모", "- 메모"),
                         "너는 사용자의 개인 비서 자비스다. 사용자와 한국어로 대화한다.\n오늘은 2026년 12월 2일 수요일이다."
                         "\n\n[사용자에 대한 메모]\n- 메모")


if __name__ == "__main__":
    unittest.main()
