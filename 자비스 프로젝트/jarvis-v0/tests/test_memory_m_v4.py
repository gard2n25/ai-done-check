"""기억 M v4 (M1b·M2b) 오프라인 테스트. API 호출 없음 (가짜 클라이언트).

기준: 옵시디언 `1단계/1-1 메모 지시문 v7.md` (지시문 글은 v4)의 코드 블록 7개, 6-1절 고르는 말 표, 6-3·7-2·7-3절 확인.
볼트가 이 컴퓨터에 없으면 문서 대조만 건너뛴다.
"""
import json
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

CODE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(CODE))

import memory_m
from config import Run, Settings, run_arg_parser, settings_overrides
from groq_client import GroqClient
from jarvis import make_memory
from memory_m import Store, StructuredMemory, pick_candidates, pick_hits, render, rules_for
from test_memory_m import DOC_FORMAT, DOC_REQUEST, DOC_SYSTEM, TURNS, add, dated_line, doc_rules
from test_offline import Workspace, ok

DOC_V7 = Path("C:/[나의 뇌구조] obsidian/나의 뇌구조/01-PROJECTS/사업/자비스 프로젝트/1단계/1-1 메모 지시문 v7.md")
NO_PICK_TURNS = [TURNS[0], TURNS[2]]  # 두 턴 모두 고르는 말이 없다
M1B = ["--memory-type", "M", "--m-variant", "M1", "--m-prompt", "v4", "--m-show-date", "--m-pick-pass", "--m-missing-pass"]
M2B = ["--memory-type", "M", "--m-variant", "M2", "--m-prompt", "v4", "--m-show-date", "--m-pick-pass", "--m-missing-pass",
       "--m-jarvis-only-warn"]


def display_block_v4() -> str:
    rows = [memory_m.DISPLAY_TITLE]
    for kind in memory_m.KINDS:
        rows += [memory_m.GROUP_TITLES[kind], "- {내용}"]
    return "\n".join(rows + ["{M2b만} " + memory_m.JARVIS_ONLY_TITLE_V4, "- {내용}"])


class DocumentBlocks(unittest.TestCase):
    @unittest.skipUnless(DOC_V7.exists(), "옵시디언 볼트 없음")
    def test_seven_blocks_equal_v4_constants(self):
        text = DOC_V7.read_text(encoding="utf-8")
        blocks = re.findall(r"```text\n(.*?)\n```", text, re.S)
        self.assertEqual(blocks, [memory_m.SYSTEM, DOC_REQUEST, memory_m.RULES_V4, memory_m.OUTPUT_FORMAT,
                                  display_block_v4(), memory_m.PICK_REQUEST_V4, memory_m.MISSING_REQUEST_V4])

    @unittest.skipUnless(DOC_V7.exists(), "옵시디언 볼트 없음")
    def test_example_words_equal_section_7_3(self):
        section = DOC_V7.read_text(encoding="utf-8").split("### 7-3.")[1].split(chr(10) + "## ")[0]
        line = re.search(r"- 단어: (.*)", section).group(1)
        self.assertEqual(tuple(w.strip() for w in line.split(",")), memory_m.EXAMPLE_WORDS)
        self.assertIn('(이유: "지시문 예시 값")', section)
        self.assertEqual(memory_m.EXAMPLE_REASON, "지시문 예시 값")

    @unittest.skipUnless(DOC_V7.exists(), "옵시디언 볼트 없음")
    def test_pick_words_equal_table(self):
        table = re.search(r"\| 묶음 \| 말 \|\n\|---\|---\|\n(.*?)\n\n", DOC_V7.read_text(encoding="utf-8"), re.S).group(1)
        rows = dict(tuple(c.strip() for c in line.strip("|").split("|")) for line in table.splitlines())
        self.assertEqual(list(rows), ["가리키는 말", "번호", "정하는 말", "좋다는 말"])
        for group, words in memory_m.PICK_WORDS.items():
            self.assertEqual(tuple(w.strip() for w in rows[group].split(",")), words)
        self.assertIn('숫자 뒤에 "번"', rows["번호"])

    def test_v3_constants_unchanged_and_shared_blocks(self):
        self.assertEqual(memory_m.SYSTEM, DOC_SYSTEM)
        self.assertEqual(memory_m.OUTPUT_FORMAT, DOC_FORMAT)
        for variant in ("M1", "M2"):
            self.assertEqual(rules_for(variant), doc_rules(variant))
            self.assertEqual(rules_for(variant, "v3"), doc_rules(variant))

    def test_v4_rules_add_only_rule_1_and_3_paragraphs(self):
        for variant in ("M1", "M2"):
            old, new = rules_for(variant).splitlines(), rules_for(variant, "v4").splitlines()
            self.assertEqual(len(new), len(old) + 3)
            self.assertEqual(set(old) - set(new), {l for l in old if l.startswith("3. ")})
            self.assertFalse(any(l.startswith("{M") for l in new))
        diff = set(rules_for("M1", "v4").splitlines()) ^ set(rules_for("M2", "v4").splitlines())
        self.assertEqual(len(diff), 2)  # 규칙 5 한 줄만 다르다


class FakeRun:
    memory_dir = Path("없는-경로")

    def __init__(self, **settings):
        self.settings = Settings(memory_type="M", **settings)


class Requests(unittest.TestCase):
    def test_v4_main_request_differs_only_in_rules(self):
        for variant in ("M1", "M2"):
            v3 = StructuredMemory(FakeRun(m_variant=variant), None).request_messages(3, "2026-12-03", TURNS)
            v4 = StructuredMemory(FakeRun(m_variant=variant, m_prompt="v4"), None).request_messages(3, "2026-12-03", TURNS)
            self.assertEqual(v4[0], v3[0])
            self.assertEqual(v4[1]["content"], v3[1]["content"].replace(rules_for(variant), rules_for(variant, "v4")))

    def test_pick_request_fills_three_braces(self):
        turns = TURNS + [{"user": "둘 다 좋다", "assistant": "네"}]
        messages = StructuredMemory(FakeRun(), None).pick_messages("2026-12-03", turns, [2, 4])
        shown = (f"[t1 사용자] {TURNS[0]['user']}\n[t1 자비스] {TURNS[0]['assistant']}\n[t2 사용자] {TURNS[1]['user']}\n\n"
                 f"[t3 사용자] {TURNS[2]['user']}\n[t3 자비스] {TURNS[2]['assistant']}\n[t4 사용자] 둘 다 좋다")
        expected = (memory_m.PICK_REQUEST_V4.replace("{오늘 날짜}", "2026년 12월 3일 목요일")
                    .replace("{후보 턴마다: [t{N-1} 사용자] … / [t{N-1} 자비스] … / [t{N} 사용자] …}", shown)
                    .replace("{4절 출력 형식}", DOC_FORMAT))
        self.assertEqual(messages, [{"role": "system", "content": DOC_SYSTEM}, {"role": "user", "content": expected}])
        self.assertNotIn("{", expected.split("[살펴볼 턴]")[1].split("규칙:")[0])

    def test_missing_request_uses_lines_after_previous_passes(self):
        lines = [dated_line("m001", "대전 유성구에 산다", "프로필"), dated_line("m002", "지난 줄 내용", status="past")]
        for variant in ("M1", "M2"):
            content = StructuredMemory(FakeRun(m_variant=variant), None).missing_messages("2026-12-03", TURNS, lines)[1]["content"]
            self.assertIn("[지금 기억 목록]\nm001 | 프로필 | user_said | 대전 유성구에 산다\n\n[오늘 대화]\n", content)
            self.assertNotIn("지난 줄 내용", content)
            self.assertIn(memory_m.dialogue_text(TURNS), content)
            self.assertIn(rules_for(variant, "v4"), content)  # m_prompt가 v3여도 v4 규칙
            self.assertTrue(content.endswith("이번에는 add만 낸다. 지금 기억 목록에 이미 있는 내용은 다시 적지 않는다. "
                                             "더 적을 것이 없으면 빈 목록을 낸다.\n\n" + DOC_FORMAT))


class Candidates(unittest.TestCase):
    def test_each_word_group_hits(self):
        examples = {
            "가리키는 말": "앞에 두 개로 갈래",
            "번호": "3 번 괜찮을 듯",
            "정하는 말": "닭가슴살로 할래",
            "좋다는 말": "그 색 마음에 들어",
        }
        for group, text in examples.items():
            turns = [{"user": "추천해줘", "assistant": "1. 가 2. 나"}, {"user": text, "assistant": "네"}]
            self.assertEqual([c["turn"] for c in pick_candidates(turns)], [2], group)
        self.assertEqual(pick_hits("2번이랑 10번"), ["2번", "10번"])
        self.assertEqual(pick_hits("3 번"), ["3 번"])
        self.assertEqual(pick_hits("셋이 다 좋아"), [])  # 공백을 그대로 두고 본다: "셋 다"가 아님
        self.assertEqual(pick_hits("그걸로 할게"), ["그걸로", "로 할게", "할게"])

    def test_first_turn_is_never_a_candidate(self):
        turns = [{"user": "그걸로 할게", "assistant": "네"}, {"user": "날씨 어때?", "assistant": "맑아요"}]
        self.assertEqual(pick_candidates(turns), [])
        self.assertEqual(pick_candidates(TURNS), [{"turn": 2, "words": ["이걸로"]}])


PICK_TURNS = [
    {"user": "조카 생일 선물 뭐가 좋을까?", "assistant": "1. 무선 이어폰 2. 머그컵"},
    {"user": "이어폰 좋다 그걸로 할게", "assistant": "좋아요."},
    {"user": "나 요즘 수영 다녀", "assistant": "멋져요."},
]


def chose(turn=2, chosen=1, quote="그걸로 할게", **extra):
    return add(quote, turn=turn, source="user_chose", kind="고름", text="조카 생일 선물로 무선 이어폰을 고름",
               chosen_from={"turn": chosen}, **extra)


class PickChecks(unittest.TestCase):
    def store(self, lines=None):
        return Store(lines or [], len(lines or []), "M1", 3, "2026-12-03", PICK_TURNS)

    def test_only_user_chose_add(self):
        s = self.store()
        self.assertEqual(s.apply_pick(add("수영 다녀", turn=3), [2], set())[:2], (False, "고르는 턴 묻기는 user_chose add만"))
        self.assertEqual(s.apply_pick({"op": "update", "target": "m001", "source": "user_chose"}, [2], set())[:2],
                         (False, "고르는 턴 묻기는 user_chose add만"))
        self.assertEqual(s.lines, [])

    def test_turn_must_be_candidate_and_chosen_from_just_before(self):
        s = self.store()
        self.assertEqual(s.apply_pick(chose(turn=3, chosen=2, quote="수영 다녀"), [2], set())[:2],
                         (False, memory_m.PICK_TURN_REASON))
        turns = PICK_TURNS + [{"user": "그걸로 할게", "assistant": "네"}]
        s = Store([], 0, "M1", 3, "2026-12-03", turns)
        self.assertEqual(s.apply_pick(chose(turn=4, chosen=2), [4], set())[:2], (False, memory_m.PICK_CHOSEN_REASON))  # 두 턴 앞
        self.assertEqual(s.lines, [])

    def test_same_turn_pick_only_against_main_pass(self):
        """지시문 v6 6-3절: 첫 번째 묻기에서 적은 같은 턴 고름만 막는다."""
        s = self.store()
        self.assertTrue(s.apply(chose())[0])  # 첫 번째 묻기에서 적음
        self.assertEqual(s.apply_pick(chose(quote="이어폰 좋다"), [2], {2})[:2], (False, "같은 턴의 고름이 이미 있음"))

    def test_two_picks_in_one_turn_within_pick_pass_both_kept(self):
        turns = [{"user": "신년회 게임 추천해줘", "assistant": "1. 팀 퀴즈 2. 보드게임 토너먼트"},
                 {"user": "둘 다 괜찮네 단톡방에 둘 다 올려봐야겠다", "assistant": "좋아요"}]
        s = Store([], 0, "M1", 3, "2026-12-03", turns)
        both = [add("둘 다 괜찮네", turn=2, source="user_chose", kind="고름", text=f"신년회 게임으로 {name}를 고름",
                    chosen_from={"turn": 1}) for name in ("팀 퀴즈", "보드게임 토너먼트")]
        self.assertTrue(s.apply_pick(both[0], [2], set())[0])
        self.assertTrue(s.apply_pick(both[1], [2], set())[0])
        self.assertEqual(len(s.lines), 2)

    def test_passes_through_normal_checks(self):
        s = self.store()
        self.assertEqual(s.apply_pick(chose(quote="무선 이어폰"), [2], set())[:2],
                         (False, "근거 문구가 사용자 말에 없음 (자비스 말에만 있음)"))
        self.assertEqual(s.apply_pick({k: v for k, v in chose().items() if k != "chosen_from"}, [2], set())[:2],
                         (False, "user_chose인데 chosen_from 없음"))
        applied, _, ids = s.apply_pick(chose(), [2], set())
        self.assertTrue(applied)
        self.assertEqual(s.lines[0]["chosen_from"], {"session": 3, "turn": 1})


class MissingChecks(unittest.TestCase):
    def test_only_add(self):
        s = Store([], 0, "M1", 3, "2026-12-03", PICK_TURNS)
        s.apply(add("수영 다녀", turn=3, text="요즘 수영을 다닌다"))
        update = {"op": "update", "target": "m001", "kind": "선호", "source": "user_said", "text": "수영",
                  "evidence": {"turn": 3, "quote": "수영 다녀"}}
        self.assertEqual(s.apply_missing(update)[:2], (False, "빠진 것 묻기는 add만"))
        self.assertEqual(s.apply_missing({"op": "retire", "target": "m001"})[:2], (False, "빠진 것 묻기는 add만"))
        self.assertEqual(s.lines[0]["status"], "current")

    def test_same_evidence_already_written_today(self):
        s = Store([], 0, "M1", 3, "2026-12-03", PICK_TURNS)
        s.apply(add("수영 다녀", turn=3, text="요즘 수영을 다닌다"))
        self.assertEqual(s.apply_missing(add("수영, 다녀!", turn=3, text="수영을 다닌다"))[:2],
                         (False, "같은 근거의 줄이 이미 있음"))  # 정규화하면 같은 인용
        self.assertTrue(s.apply_missing(add("요즘 수영", turn=3, text="요즘 수영을 한다"))[0])  # 인용이 다르면 받는다

    def test_other_checks_same_as_main(self):
        s = Store([], 0, "M1", 3, "2026-12-03", PICK_TURNS)
        self.assertEqual(s.apply_missing(add("머그컵", turn=1))[:2], (False, "근거 문구가 사용자 말에 없음 (자비스 말에만 있음)"))
        jarvis_only = add("조카 생일 선물", turn=1, source="jarvis_only", kind="기타", text="자비스가 머그컵을 추천함")
        self.assertEqual(s.apply_missing(jarvis_only)[:2], (False, "M1은 jarvis_only를 저장하지 않음"))


class Render(unittest.TestCase):
    LINES = [dated_line("m001", "대전 유성구에 산다", "프로필", date="2026-12-01"),
             dated_line("m002", "자비스가 유성천 걷기를 추천함 (사용자는 정하지 않음)", "기타", "jarvis_only", date="2026-12-02")]

    def test_m2_warn_title_and_no_date_on_jarvis_only(self):
        self.assertEqual(render(self.LINES, "M2", True, True), "\n".join([
            "사용자에 대한 기억 (지금 기준):", "[프로필]", "- (12월 1일) 대전 유성구에 산다",
            memory_m.JARVIS_ONLY_TITLE_V4, "- 자비스가 유성천 걷기를 추천함 (사용자는 정하지 않음)"]))
        self.assertIn(memory_m.JARVIS_ONLY_TITLE, render(self.LINES, "M2", True))  # 끄면 v3 그대로
        self.assertIn("- (12월 2일) 자비스가", render(self.LINES, "M2", True))
        self.assertEqual(render(self.LINES, "M1", True, True), render(self.LINES, "M1", True))

    def test_setting_reaches_context(self):
        memory = StructuredMemory(FakeRun(m_variant="M2", m_show_date=True, m_jarvis_only_warn=True), None)
        with mock.patch.object(memory, "_lines_after", return_value=self.LINES):
            self.assertEqual(memory.context_for_turn("", 3), render(self.LINES, "M2", True, True))
            self.assertEqual(memory.context_for_quiz([], 3), render(self.LINES, "M2", True, True))


class Settings_(unittest.TestCase):
    def test_defaults_off(self):
        s = Settings()
        self.assertEqual((s.m_prompt, s.m_pick_pass, s.m_missing_pass, s.m_jarvis_only_warn), ("v3", False, False, False))
        self.assertFalse(StructuredMemory(FakeRun(m_show_date=True), None).extended())

    def test_cli_options(self):
        for argv, variant, warn in ((M1B, "M1", None), (M2B, "M2", True)):
            args = run_arg_parser("t", with_settings=True).parse_args(["--run", "x", *argv])
            o = settings_overrides(args)
            self.assertEqual((o["m_variant"], o["m_prompt"], o["m_show_date"], o["m_pick_pass"], o["m_missing_pass"],
                              o["m_jarvis_only_warn"]), (variant, "v4", True, True, True, warn))
        o = settings_overrides(run_arg_parser("t", with_versions=True).parse_args(["--run", "x"]))
        self.assertTrue(all(o[k] is None for k in ("m_show_date", "m_prompt", "m_pick_pass", "m_missing_pass",
                                                   "m_jarvis_only_warn")))


class PassRun(Workspace):
    """세 묻기 실행을 가짜 클라이언트로 돌리는 도우미 (시험 없음)."""

    def open(self, **settings):
        self.run_ = Run.open("m", {"memory_type": "M", "script_version": "v3", "testset_version": "v6", **settings})
        self.memory = make_memory("A", self.run_, GroqClient(self.run_))

    def play(self, session, replies, turns):
        sent = []

        def post(url, headers=None, json=None, timeout=None):
            sent.append(json)
            return ok(replies[len(sent) - 1])

        with mock.patch("groq_client.requests.post", post):
            self.memory.end_session(session, f"2026-12-{session:02d}", turns)
        return sent

    def snapshot(self, session):
        return json.loads((self.run_.memory_dir / "m_history" / f"session_{session:02d}.json").read_text(encoding="utf-8"))

    def log(self):
        return [json.loads(l) for l in (self.run_.logs_dir / "m_ops.jsonl").read_text(encoding="utf-8").splitlines()]

    def tags(self):
        return [json.loads(l)["tag"] for l in self.run_.api_log_path.read_text(encoding="utf-8").splitlines()]


class EndSessionPasses(PassRun):
    def test_default_is_unchanged(self):
        self.open(m_variant="M1")
        reply = json.dumps({"ops": [add("채식으로 먹고 있거든", turn=1, text="요즘 저녁은 채식으로 먹는다")]}, ensure_ascii=False)
        sent = self.play(1, [reply], TURNS)
        self.assertEqual(len(sent), 1)  # 고르는 턴 후보(t2)가 있어도 묻지 않는다
        self.assertEqual(sent[0]["messages"], self.memory.request_messages(1, "2026-12-01", TURNS))
        self.assertIn(rules_for("M1"), sent[0]["messages"][1]["content"])
        self.assertEqual(set(self.snapshot(1)), {"session", "date", "variant", "next_id", "lines", "json_attempts",
                                                 "json_failed", "json_format", "ops_total", "ops_applied", "ops_dropped",
                                                 "ops_by_pieces", "tokens", "tokens_source"})
        self.assertTrue(all("pass" not in e for e in self.log()))
        self.assertEqual(self.tags(), ["memo M1 s01"])

    @unittest.skipUnless((CODE / "logs" / "m2-r3" / "api_calls.jsonl").exists(), "본 실행 기록 없음")
    def test_default_request_equals_main_run_logs(self):
        """기본값으로 다시 만든 메모 AI 요청이 m1-r1·m2-r3에서 실제로 보낸 것과 글자까지 같다 (세션 2~10)."""
        for name, variant in (("m1-r1", "M1"), ("m2-r3", "M2")):
            class Real:
                memory_dir = CODE / "memory" / name
                settings = Settings(memory_type="M", m_variant=variant)

            memory = StructuredMemory(Real, None)
            sent = {}
            for line in (CODE / "logs" / name / "api_calls.jsonl").read_text(encoding="utf-8").splitlines():
                record = json.loads(line)
                if record["attempt"] == 1:
                    sent.setdefault(record["tag"], record["request"]["messages"])
            for session in range(2, 11):
                conv = json.loads((CODE / "results" / name / "conversations" / "A" / f"session_{session:02d}.json")
                                  .read_text(encoding="utf-8"))
                self.assertEqual(memory.request_messages(session, conv["date"], conv["turns"]),
                                 sent[f"memo {variant} s{session:02d}"], f"{name} s{session}")

    def test_no_candidate_means_no_pick_call(self):
        self.open(m_variant="M1", m_prompt="v4", m_pick_pass=True, m_missing_pass=True)
        sent = self.play(1, ['{"ops": []}', '{"ops": []}'], NO_PICK_TURNS)
        self.assertEqual(len(sent), 2)
        self.assertEqual(self.tags(), ["memo M1 s01", "memo M1 s01 missing"])
        passes = self.snapshot(1)["passes"]
        self.assertEqual(passes["pick"], {"asked": False, "candidates": [], "attempts": 0, "json_failed": False,
                                          "ops_total": 0, "ops_applied": 0, "ops_dropped": {}, "tokens": 0})
        self.assertTrue(passes["missing"]["asked"])

    def test_three_passes_in_order_on_one_store(self):
        self.open(m_variant="M1", m_prompt="v4", m_pick_pass=True, m_missing_pass=True)
        main = {"ops": [add("수영 다녀", turn=3, kind="프로필", text="요즘 수영을 다닌다")]}
        pick = {"ops": [chose(), add("수영 다녀", turn=3)]}  # 둘째는 user_said → 버림
        missing = {"ops": [add("수영 다녀", turn=3, text="수영을 다닌다"),  # 첫째 묻기와 같은 근거 → 버림
                           add("조카 생일 선물", turn=1, kind="계획", text="조카 생일 선물을 준비한다")]}
        replies = [json.dumps(r, ensure_ascii=False) for r in (main, "틀림", pick, missing)]
        replies[1] = "JSON 아님"
        sent = self.play(1, replies, PICK_TURNS)
        self.assertEqual(self.tags(), ["memo M1 s01", "memo M1 s01 pick", "memo M1 s01 pick try2", "memo M1 s01 missing"])
        self.assertIn(rules_for("M1", "v4"), sent[0]["messages"][1]["content"])
        self.assertTrue(sent[1]["messages"][1]["content"].startswith("아래는 오늘 대화 중"))
        self.assertEqual(sent[1], sent[2])
        self.assertIn("[지금 기억 목록]\nm001 | 프로필 | user_said | 요즘 수영을 다닌다\nm002 | 고름 | user_chose | "
                      "조카 생일 선물로 무선 이어폰을 고름\n", sent[3]["messages"][1]["content"])
        snap = self.snapshot(1)
        self.assertEqual([l["text"] for l in snap["lines"]],
                         ["요즘 수영을 다닌다", "조카 생일 선물로 무선 이어폰을 고름", "조카 생일 선물을 준비한다"])
        self.assertEqual((snap["ops_total"], snap["ops_applied"]), (5, 3))
        self.assertEqual(snap["ops_dropped"], {"고르는 턴 묻기는 user_chose add만": 1, "같은 근거의 줄이 이미 있음": 1})
        self.assertEqual(snap["passes"]["pick"]["candidates"], [2])
        self.assertEqual({k: snap["passes"][k]["attempts"] for k in ("main", "pick", "missing")},
                         {"main": 1, "pick": 2, "missing": 1})
        self.assertEqual([snap["passes"][k]["ops_applied"] for k in ("main", "pick", "missing")], [1, 1, 1])
        ops = [e for e in self.log() if e["event"] == "op"]
        self.assertEqual([e["pass"] for e in ops], ["main", "pick", "pick", "missing", "missing"])
        self.assertTrue(all("pass" in e for e in self.log()))

        # tools/m_metrics_v4.py가 같은 실행을 센다
        sys.path.insert(0, str(CODE / "tools"))
        import m_metrics_v4
        with mock.patch("sys.stdout"):
            self.assertEqual(m_metrics_v4.main(["--run", "m"]), 0)
        m = json.loads((self.run_.results_dir / "m_metrics.json").read_text(encoding="utf-8"))
        row = m["sessions"][0]
        self.assertEqual([row[k]["ops_total"] for k in ("main", "pick", "missing")], [1, 2, 2])
        self.assertEqual(row["pick"]["dropped_by_reason"], {"고르는 턴 묻기는 user_chose add만": 1})
        self.assertEqual((row["pick"]["candidates"], row["pick_lines_added"], row["missing_lines_added"]), ([2], 1, 1))
        self.assertTrue(row["snapshot_matches_log"])
        self.assertEqual((m["current_lines"], m["current_by_source"]),
                         (3, {"user_said": 2, "user_chose": 1, "jarvis_only": 0}))
        self.assertEqual((m["ops_total"], m["ops_dropped"], m["drop_ratio"], m["stop"]), (5, 2, 0.4, True))

    def test_only_prompt_v4_adds_passes_without_extra_calls(self):
        self.open(m_variant="M2", m_prompt="v4")
        sent = self.play(1, ['{"ops": []}'], PICK_TURNS)
        self.assertEqual(len(sent), 1)
        self.assertEqual({k: v["asked"] for k, v in self.snapshot(1)["passes"].items()},
                         {"main": True, "pick": False, "missing": False})



class ExampleWordCheck(unittest.TestCase):
    """지시문 v6 7-3절: 예시 단어가 text에 있는데 오늘 사용자 말 어디에도 없으면 버린다 (세 묻기·출처 공통, add·update)."""

    def store(self, variant="M1", on=True, turns=NO_PICK_TURNS):
        s = Store([], 0, variant, 3, "2026-12-03", turns)
        s.example_check = on
        return s

    def test_drops_for_every_source_and_update(self):
        s = self.store()
        self.assertEqual(s.apply(add("채식으로 먹고 있거든", turn=1, text="조카와 같이 채식으로 먹는다"))[:2],
                         (False, "지시문 예시 값"))
        self.assertEqual(s.examples, ["조카"])
        self.assertEqual(s.apply(add("채식으로 먹고 있거든", turn=1, source="user_chose", kind="고름",
                                     text="저녁 메뉴로 토스트를 고름", chosen_from={"turn": 1}))[:2], (False, "지시문 예시 값"))
        m2 = self.store("M2")
        self.assertEqual(m2.apply(add("맵게 먹을 수 있는", turn=1, source="jarvis_only", kind="기타",
                                      text="자비스가 머그컵을 추천함 (사용자는 정하지 않음)"))[:2], (False, "지시문 예시 값"))
        self.assertTrue(s.apply(add("채식으로 먹고 있거든", turn=1, text="요즘 저녁은 채식으로 먹는다"))[0])
        update = {"op": "update", "target": "m001", "text": "저녁은 칼림바 연주 뒤에 먹는다",
                  "evidence": {"turn": 1, "quote": "채식으로 먹고 있거든"}}
        self.assertEqual(s.apply(update)[:2], (False, "지시문 예시 값"))
        self.assertEqual(s.lines[0]["status"], "current")

    def test_word_said_by_user_today_passes(self):
        s = self.store(turns=PICK_TURNS)  # 사용자가 "조카", "이어폰"을 말함
        self.assertTrue(s.apply(chose())[0])
        spaced = self.store(turns=[{"user": "인천연수구 살아", "assistant": "네"}])  # 공백을 빼고 비교한다
        self.assertTrue(spaced.apply(add("인천연수구 살아", turn=1, kind="프로필", text="인천 연수구에 산다"))[0])

    def test_off_by_default(self):
        s = Store([], 0, "M1", 3, "2026-12-03", NO_PICK_TURNS)
        self.assertFalse(s.example_check)
        self.assertTrue(s.apply(add("채식으로 먹고 있거든", turn=1, text="조카와 같이 채식으로 먹는다"))[0])


class EmptyObjectAndExamplesInEndSession(PassRun):
    def test_empty_object_is_no_ops_without_retry(self):
        self.open(m_variant="M1", m_prompt="v4", m_pick_pass=True, m_missing_pass=True)
        sent = self.play(1, ["{}", " {} ", "{}"], PICK_TURNS)
        self.assertEqual(len(sent), 3)  # main·pick·missing 한 번씩
        snap = self.snapshot(1)
        self.assertEqual((snap["json_attempts"], snap["json_failed"], snap["json_format"]), (1, False, "empty"))
        self.assertEqual([snap["passes"][k]["json_failed"] for k in ("main", "pick", "missing")], [False] * 3)
        self.assertEqual([e["format"] for e in self.log() if e["event"] == "json"], ["empty"] * 3)

    def test_default_still_retries_empty_object(self):
        self.open(m_variant="M1")
        sent = self.play(1, ["{}", "{}", "{}"], PICK_TURNS)
        self.assertEqual(len(sent), 3)
        self.assertEqual(self.tags(), ["memo M1 s01", "memo M1 s01 try2", "memo M1 s01 try3"])
        self.assertTrue(self.snapshot(1)["json_failed"])

    def test_example_value_dropped_in_pick_and_logged(self):
        self.open(m_variant="M1", m_prompt="v4", m_pick_pass=True)
        turns = [{"user": "저녁 뭐 먹지?", "assistant": "1. 닭가슴살 샐러드 2. 두부 스테이크"},
                 {"user": "닭가슴살 샐러드 좋네 오늘 저녁은 닭가슴살 샐러드로 가야겠다", "assistant": "좋아요"}]
        example = add("닭가슴살 샐러드 좋네", turn=2, source="user_chose", kind="고름",
                      text="조카 생일 선물로 무선 이어폰을 고름", chosen_from={"turn": 1})
        self.play(1, ['{"ops": []}', json.dumps({"ops": [example]}, ensure_ascii=False)], turns)
        snap = self.snapshot(1)
        self.assertEqual((snap["lines"], snap["ops_dropped"]), ([], {"지시문 예시 값": 1}))
        op = [e for e in self.log() if e["event"] == "op"][0]
        self.assertEqual((op["pass"], op["reason"], op["example_words"]), ("pick", "지시문 예시 값", ["이어폰", "조카"]))

    def test_default_has_no_example_check_or_log_key(self):
        self.open(m_variant="M1")
        reply = json.dumps({"ops": [add("채식으로 먹고 있거든", turn=1, text="조카와 같이 채식으로 먹는다")]}, ensure_ascii=False)
        self.play(1, [reply], NO_PICK_TURNS)
        self.assertEqual(len(self.snapshot(1)["lines"]), 1)
        self.assertTrue(all("example_words" not in e for e in self.log()))

    def test_report_counts_three_passes(self):
        import report
        self.open(m_variant="M1", m_prompt="v4", m_pick_pass=True, m_missing_pass=True)
        main = {"ops": [chose()]}
        pick = {"ops": [chose(quote="이어폰 좋다")]}  # 첫 번째 묻기와 같은 턴 → 버림
        self.play(1, [json.dumps(main, ensure_ascii=False), json.dumps(pick, ensure_ascii=False), "틀림", "틀림", "틀림"],
                  PICK_TURNS)
        stats = report.m_stats(self.run_)
        self.assertEqual((stats["json_retries"], stats["json_failed_sessions"]), (2, ["1 missing"]))
        self.assertEqual(stats["pass_dropped"]["같은 턴의 고름이 이미 있음"], 1)
        self.assertEqual(stats["evidence_dropped"], 0)
        text = report.m_section(self.run_)
        self.assertIn("| JSON 3번 실패로 작업이 없던 묻기 (세션 묻기) | 세션 1 missing |", text)
        self.assertIn("| 세션 1 | 1 | 0 | 1 | 0 | 1 | 0 | 1/2 | 1/1/3 |", text)


class OldReportsUnchanged(unittest.TestCase):
    @unittest.skipUnless((CODE / "results" / "m2-r3" / "report.md").exists(), "본 실행 결과 없음")
    def test_build_report_equals_saved_reports(self):
        """passes가 없는 지난 실행: 메모리에서 다시 만든 보고 글이 저장된 report.md와 글자까지 같다 (파일에 쓰지 않음)."""
        import report
        with mock.patch.dict("os.environ", {"JARVIS_DATA_ROOT": str(CODE)}):
            for name in ("m1-r1", "m1-r2", "m1-r3", "m2-r1", "m2-r2", "m2-r3"):
                run = Run.open(name)
                text = report.build_report(run, report.final_rows(run), "")
                self.assertEqual(text, (CODE / "results" / name / "report.md").read_text(encoding="utf-8"), name)



class ChoseContext(unittest.TestCase):
    """지시문 v7 5-1절 (설정 m_chose_context): 고른 줄에 부탁한 사용자 말을 저장하고 보여준다."""

    def store(self, on):
        s = Store([], 0, "M1", 3, "2026-12-03", PICK_TURNS)
        s.chose_context = on
        return s

    def test_off_has_no_request_field(self):
        s = self.store(False)
        self.assertTrue(s.apply(chose())[0])
        self.assertNotIn("request", s.lines[0])
        self.assertEqual(set(s.lines[0]), {"id", "text", "kind", "source", "evidence", "chosen_from", "status",
                                           "replaced_by", "date"})

    def test_on_stores_user_words_of_chosen_from_turn(self):
        s = self.store(True)
        self.assertTrue(s.apply(chose())[0])
        self.assertTrue(s.apply(add("수영 다녀", turn=3, text="요즘 수영을 다닌다"))[0])
        self.assertEqual(s.lines[0]["request"], PICK_TURNS[0]["user"])  # chosen_from t1 → 사용자 t1 말
        self.assertNotIn("request", s.lines[1])  # user_said 줄에는 없다
        s2 = self.store(True)
        self.assertTrue(s2.apply_pick(chose(), [2], set())[0])  # 두 번째 묻기도 같다
        self.assertEqual(s2.lines[0]["request"], PICK_TURNS[0]["user"])

    def test_render_mark_truncation_and_old_lines(self):
        chosen = dict(dated_line("m001", "조카 선물로 이어폰을 고름", "고름", "user_chose", date="2026-12-01"),
                      request="조카 생일 선물 뭐가 좋을까?")
        long = dict(dated_line("m002", "긴 부탁의 고름", "고름", "user_chose", date="2026-12-02"), request="가" * 151)
        exact = dict(dated_line("m003", "딱 맞는 부탁", "고름", "user_chose", date="2026-12-02"), request="나" * 150)
        old = dated_line("m004", "예전 고름", "고름", "user_chose", date="2026-12-02")  # request 없음
        text = render([chosen, long, exact, old], "M1", True, chose_context=True)
        self.assertEqual(text.splitlines()[2:], [
            '- (12월 1일) 조카 선물로 이어폰을 고름 (사용자가 고름) (부탁: "조카 생일 선물 뭐가 좋을까?")',
            '- (12월 2일) 긴 부탁의 고름 (사용자가 고름) (부탁: "' + "가" * 150 + '…")',
            '- (12월 2일) 딱 맞는 부탁 (사용자가 고름) (부탁: "' + "나" * 150 + '")',
            "- (12월 2일) 예전 고름 (사용자가 고름)"])
        self.assertEqual(render([chosen, old], "M2", True), render([dict(chosen, request=None), old], "M2", True))
        self.assertNotIn("부탁", render([chosen, old], "M1", True))  # 꺼지면 request가 있어도 그대로

    def test_memo_request_unchanged_and_context_in_chat_and_quiz(self):
        lines = [dict(dated_line("m001", "조카 선물로 이어폰을 고름", "고름", "user_chose"), request="조카 생일 선물 뭐가 좋을까?")]
        on = StructuredMemory(FakeRun(m_variant="M1", m_prompt="v4", m_chose_context=True), None)
        off = StructuredMemory(FakeRun(m_variant="M1", m_prompt="v4"), None)
        with mock.patch.object(on, "_lines_after", return_value=lines), mock.patch.object(off, "_lines_after", return_value=lines):
            self.assertEqual(on.request_messages(3, "2026-12-03", TURNS), off.request_messages(3, "2026-12-03", TURNS))
            self.assertNotIn("(부탁:", on.request_messages(3, "2026-12-03", TURNS)[1]["content"])
            self.assertIn('(부탁: "조카 생일 선물 뭐가 좋을까?")', on.context_for_turn("", 3))
            self.assertIn('(부탁: "조카 생일 선물 뭐가 좋을까?")', on.context_for_quiz([], 3))
            self.assertNotIn("부탁", off.context_for_turn("", 3) + off.context_for_quiz([], 3))

    def test_cli_option_and_default(self):
        self.assertFalse(Settings().m_chose_context)
        args = run_arg_parser("t", with_settings=True).parse_args(["--run", "x", *M1B, "--m-chose-context"])
        self.assertTrue(settings_overrides(args)["m_chose_context"])
        self.assertIsNone(settings_overrides(run_arg_parser("t", with_versions=True).parse_args(["--run", "x"]))["m_chose_context"])


class ChoseContextEndSession(PassRun):
    def test_snapshot_line_has_request_when_on(self):
        self.open(m_variant="M1", m_prompt="v4", m_pick_pass=True, m_missing_pass=True, m_show_date=True,
                  m_chose_context=True)
        sent = self.play(1, [json.dumps({"ops": [chose()]}, ensure_ascii=False), '{"ops": []}', '{"ops": []}'], PICK_TURNS)
        self.assertEqual(len(sent), 3)
        line = self.snapshot(1)["lines"][0]
        self.assertEqual(line["request"], PICK_TURNS[0]["user"])
        self.assertIn('(사용자가 고름) (부탁: "조카 생일 선물 뭐가 좋을까?")', self.memory.context_for_turn("", 2))

    def test_snapshot_unchanged_when_off(self):
        self.open(m_variant="M1", m_prompt="v4", m_pick_pass=True, m_missing_pass=True)
        self.play(1, [json.dumps({"ops": [chose()]}, ensure_ascii=False), '{"ops": []}', '{"ops": []}'], PICK_TURNS)
        self.assertNotIn("request", self.snapshot(1)["lines"][0])
        self.assertNotIn("부탁", self.memory.context_for_turn("", 2))


if __name__ == "__main__":
    unittest.main()
