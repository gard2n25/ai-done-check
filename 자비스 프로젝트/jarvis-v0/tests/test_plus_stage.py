"""0+단계 (설계 0+ v2 8절) 오프라인 테스트. API 호출 없음. 실행: python -m unittest discover tests"""
import copy
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

CODE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(CODE))
sys.path.insert(0, str(CODE / "analysis"))

import check_scripts
import check_scripts_v3
import judge
import quiz
import report
import run_sessions
from config import Run
from groq_client import GroqClient
from memory_a import RULES, SummaryNoteMemory, dialogue_for, instructions_for
from testset import CHECKPOINTS, load_script, questions_for
from test_offline import FakeGroq, Workspace

MAIN_LOG = CODE / "logs" / "main" / "api_calls.jsonl"


def logged_request(tag: str) -> dict:
    for line in MAIN_LOG.read_text(encoding="utf-8").splitlines():
        record = json.loads(line)
        if record["tag"] == tag and record["attempt"] == 1:
            return record["request"]
    raise AssertionError(f"{tag} 없음")


def main_turns(session: int) -> list[dict]:
    return json.loads((CODE / f"results/main/conversations/A/session_{session:02d}.json").read_text(encoding="utf-8"))["turns"]


# 설계 0+ v2 3절 원문 (글자 그대로 옮김)
DOC_BASE = """기존 메모와 오늘 대화를 합쳐 사용자에 대한 메모 전체를 다시 써줘.

규칙:
- 앞으로 사용자를 돕는 데 필요한 사실을 짧은 항목으로 적는다.
- 기존 메모에서 여전히 유효한 내용은 유지한다.
- 오늘 대화에서 바뀐 사실은 새 값으로 고친다.
- 사용자가 말하지 않은 내용은 추가하지 않는다.
- 설명 없이 메모 본문만 출력한다."""
DOC_RULES = {
    "R1": "- 자비스가 제안·추천·작성한 내용은 사용자가 고르거나 동의한 것만 사용자가 정한 사실로 적는다. 사용자가 고르지 않은 제안은 적지 않는다.",
    "R2": "- 사용자가 부탁이나 질문을 하면서 함께 말한 사실(좋아하거나 싫어하는 것, 주변 사람, 하고 있는 일, 예정된 일)도 빠짐없이 적는다.",
    "R3": "- 날짜·이름·장소·물건은 사용자가 쓴 표현을 살려 적는다. 다른 말로 바꾸거나 줄이지 않는다.",
}
DOC_A2 = """기존 메모와 오늘 대화를 합쳐 사용자에 대한 메모 전체를 다시 써줘.

규칙:
- 앞으로 사용자를 돕는 데 필요한 사실을 짧은 항목으로 적는다.
- 기존 메모에서 여전히 유효한 내용은 유지한다.
- 오늘 대화에서 바뀐 사실은 새 값으로 고친다.
- 사용자가 말하지 않은 내용은 추가하지 않는다.
- 자비스가 제안·추천·작성한 내용은 사용자가 고르거나 동의한 것만 사용자가 정한 사실로 적는다. 사용자가 고르지 않은 제안은 적지 않는다.
- 사용자가 부탁이나 질문을 하면서 함께 말한 사실(좋아하거나 싫어하는 것, 주변 사람, 하고 있는 일, 예정된 일)도 빠짐없이 적는다.
- 날짜·이름·장소·물건은 사용자가 쓴 표현을 살려 적는다. 다른 말로 바꾸거나 줄이지 않는다.
- 설명 없이 메모 본문만 출력한다."""
VARIANT_RULES = {"A": [], "A1": [], "A-R1": ["R1"], "A-R2": ["R2"], "A-R3": ["R3"],
                 "A2": ["R1", "R2", "R3"], "A3": ["R1", "R2", "R3"]}
V3_ARGS = ["--script-version", "v3", "--testset-version", "v4"]


def expected_instructions(variant: str) -> str:
    head, tail = DOC_BASE.rsplit("\n", 1)
    return "\n".join([head, *(DOC_RULES[r] for r in VARIANT_RULES[variant]), tail])


class MemoRequest(Workspace):
    """(가)·(나)·(다): 메모 요청 만들기."""

    def memory(self, variant: str = "A") -> SummaryNoteMemory:
        run = Run.open(f"m-{variant}", {"memo_variant": variant})
        snapshot = run.memory_dir / "a_history" / "session_01.json"
        snapshot.parent.mkdir(parents=True)
        snapshot.write_bytes((CODE / "memory/main/a_history/session_01.json").read_bytes())
        return SummaryNoteMemory(run, GroqClient(run))

    def test_ga_variant_a_request_is_identical_to_main_log(self):
        self.memory("A").end_session(2, "2026-12-02", main_turns(2))
        self.assertEqual(self.groq.requests[-1], logged_request("memo A s02"))

    def test_ga_log_tag_names_the_variant(self):
        self.memory("A-R2").end_session(2, "2026-12-02", main_turns(2))
        tags = [json.loads(l)["tag"] for l in Run.open("m-A-R2").api_log_path.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(tags, ["memo A-R2 s02"])

    def test_na_user_only_variants_have_no_jarvis_lines(self):
        for variant in ("A1", "A3"):
            prompt = self.memory(variant).rewrite_messages(2, "2026-12-02", main_turns(2))[1]["content"]
            today = prompt.split("[오늘 대화]\n", 1)[1]
            self.assertFalse(any(line.startswith("자비스:") for line in today.splitlines()), variant)
            self.assertEqual(today.count("사용자: "), 6)
        for variant in ("A", "A-R1", "A-R2", "A-R3", "A2"):
            self.assertIn("\n자비스: ", dialogue_for(variant, main_turns(2)))

    def test_da_seven_instructions_match_design_section_3(self):
        self.assertEqual(instructions_for("A"), DOC_BASE)
        self.assertEqual(instructions_for("A2"), DOC_A2)
        self.assertEqual(RULES, {k: v for k, v in DOC_RULES.items()})
        for variant in VARIANT_RULES:
            self.assertEqual(instructions_for(variant), expected_instructions(variant), variant)
            messages = self.memory(variant).rewrite_messages(1, "2026-12-01", main_turns(1))
            self.assertEqual(messages[0]["content"], "너는 개인 비서의 장기 기억 메모를 관리한다.")
            self.assertTrue(messages[1]["content"].startswith(expected_instructions(variant) + "\n\n오늘 날짜: "))


class FixedTurns(Workspace):
    """(라): 고정 답 턴에서 API를 부르지 않는다."""

    def test_ra_fixed_turns_skip_api_and_enter_history(self):
        self.assertEqual(run_sessions.main(["--run", "v", *V3_ARGS, "--methods", "A", "--until", "1"]), 0)
        script = load_script(1, "v3")
        fixed = [i for i, t in enumerate(script["turns"]) if t["fixed_reply"]]
        self.assertEqual(fixed, [1, 3, 5, 7])
        chats = self.chat_requests()
        self.assertEqual(len(chats), 8 - len(fixed))
        saved = json.loads(Run.open("v").conversation_path("A", 1).read_text(encoding="utf-8"))["turns"]
        for i, turn in enumerate(saved):
            if i in fixed:
                self.assertEqual(turn, {"user": script["turns"][i]["user"], "assistant": script["turns"][i]["fixed_reply"], "fixed": True})
            else:
                self.assertNotIn("fixed", turn)
        # 고정 답 바로 다음 턴(쌀국수)의 대화 기록에 고정 답이 자비스 답으로 들어간다
        nxt = chats[1]["messages"]
        self.assertEqual(nxt[-2], {"role": "assistant", "content": script["turns"][1]["fixed_reply"]})
        memo = [r for r in self.groq.requests if "장기 기억" in r["messages"][0]["content"]][-1]
        self.assertIn("자비스: " + script["turns"][7]["fixed_reply"], memo["messages"][1]["content"])
        log = Run.open("v").api_log_path.read_text(encoding="utf-8")
        self.assertNotIn('"chat A s01 t1"', log)


class DefaultsUnchanged(Workspace):
    """(마): 대본 v2·테스트셋 v3 기본값으로 돌리면 0단계와 같다."""

    def test_ma_first_chat_and_quiz_requests_match_main_log(self):
        self.assertEqual(run_sessions.main(["--run", "d", "--until", "1"]), 0)
        self.assertEqual(self.groq.requests[0], logged_request("chat A s01 t0"))
        b_first = next(r for r in self.groq.requests if r["messages"][-1]["content"] == self.groq.requests[0]["messages"][-1]["content"]
                       and r is not self.groq.requests[0])
        self.assertEqual(b_first, logged_request("chat B s01 t0"))
        self.assertEqual(quiz.main(["--run", "d", "--cp", "1", "--methods", "0"]), 0)
        self.assertEqual(self.groq.requests[-1], logged_request("quiz 0 cp01 b0 try1"))

    def test_ma_v3_batches_match_main_quiz_order(self):
        for cp in CHECKPOINTS:
            ids = [q.id for batch in quiz.make_batches(questions_for(cp), cp) for q in batch]
            for method in ("0", "A", "B"):
                saved = json.loads((CODE / f"results/main/quiz/cp{cp:02d}_{method}.json").read_text(encoding="utf-8"))
                self.assertEqual([a["id"] for a in saved["answers"]], ids, f"CP{cp} {method}")

    def test_ma_v3_judge_prompt_matches_main_log(self):
        logged = next(json.loads(l)["request"] for l in MAIN_LOG.read_text(encoding="utf-8").splitlines()
                      if json.loads(l)["tag"].startswith("judge "))
        self.assertEqual(logged["messages"][0]["content"], judge.system_prompt("v3"))
        self.assertEqual(judge.SYSTEM, judge.system_prompt("v3"))

    def test_ma_old_configs_read_with_defaults(self):
        with mock.patch.dict(os.environ, {"JARVIS_DATA_ROOT": str(CODE)}):
            settings = Run.open("main").settings
        self.assertEqual((settings.script_version, settings.testset_version, settings.memo_variant), ("v2", "v3", "A"))


class TestsetV4(unittest.TestCase):
    """6번: 새 분류와 채점 규칙 5~7."""

    def test_v4_question_counts(self):
        self.assertEqual([len(questions_for(cp, "v4")) for cp in CHECKPOINTS], [10, 27, 43, 73])
        cats = {q.category for q in questions_for(10, "v4")}
        self.assertTrue({"고른 것", "함정"} <= cats)
        ctx = [q.id for q in questions_for(10, "v4") if q.context_needed]
        self.assertEqual(ctx, ["G4", "G7", "G13", "G15", "G16", "G17", "G18", "G19"])

    def test_v4_judge_prompt_has_rules_1_to_7_verbatim(self):
        rules = json.loads((CODE / "data/testset_v4.json").read_text(encoding="utf-8"))["grading_rules"]
        prompt = judge.system_prompt("v4")
        self.assertEqual(len(rules), 7)
        for n, rule in enumerate(rules, 1):
            self.assertIn(f"{n}. {rule}", prompt)
        self.assertNotIn("8. ", prompt)
        self.assertNotIn("5. ", judge.system_prompt("v3"))

    def test_v4_batches_never_leak_answers(self):
        for cp in CHECKPOINTS:
            questions = questions_for(cp, "v4")
            batches = quiz.make_batches(questions, cp, quiz.ANSWER_REVEALED_BY_V4)
            self.assertEqual(sorted(q.id for b in batches for q in b), sorted(q.id for q in questions))
            self.assertTrue(all(len(b) <= 10 for b in batches))
            for batch in batches:
                for q in batch:
                    self.assertFalse(any(quiz.conflicts(q.id, o.id, quiz.ANSWER_REVEALED_BY_V4) for o in batch))

    def test_v4_reveal_map_covers_names_in_g_h_questions(self):
        gh = [q for q in questions_for(10, "v4") if q.id[0] in "GH"]
        for answer_id, word in {"C4": "하은", "C1": "민지", "C10": "일본", "E4": "오세린", "B1": "고수", "F4": "컵라면"}.items():
            revealing = {q.id for q in gh if word in q.question}
            self.assertTrue(revealing <= quiz.ANSWER_REVEALED_BY_V4[answer_id], (answer_id, revealing))


class FullV4Run(Workspace):
    """6·7·9번: 대본 v3·테스트셋 v4로 방식 A만 끝까지 (가짜 API)."""

    def setUp(self):
        super().setUp()
        self.assertEqual(run_sessions.main(["--run", "p", *V3_ARGS, "--memo-variant", "A2", "--methods", "A"]), 0)
        self.assertEqual(quiz.main(["--run", "p", *V3_ARGS, "--memo-variant", "A2", "--methods", "A"]), 0)
        self.assertEqual(judge.main(["--run", "p", *V3_ARGS, "--memo-variant", "A2"]), 0)
        self.run_ = Run.open("p")

    def test_counts_and_judge_instructions(self):
        chats = [r for r in self.chat_requests() if not r["messages"][-1]["content"].startswith("아래 질문에")]
        self.assertEqual(len(chats), 78 - 22)  # 고정 답 22턴은 API를 부르지 않는다
        quizzes = [r for r in self.chat_requests() if r["messages"][-1]["content"].startswith("아래 질문에")]
        self.assertEqual(len(quizzes), 2 + 3 + 5 + 8)  # CP1은 D1·H1 힌트 때문에 묶음 2개
        judged = [r for r in self.groq.requests if r["model"].startswith("qwen")]
        self.assertEqual(len(judged), 153)
        self.assertTrue(all(r["messages"][0]["content"] == judge.system_prompt("v4") for r in judged))
        g1 = next(r for r in judged if "12월 1일 저녁에 뭐 먹겠다고 했지?" in r["messages"][1]["content"])
        self.assertIn("[채점: 샐러드·닭가슴살·비빔밥을 먹기로 했다고 하면 오답]", g1["messages"][1]["content"])
        memos = [json.loads(l)["tag"] for l in self.run_.api_log_path.read_text(encoding="utf-8").splitlines()
                 if json.loads(l)["tag"].startswith("memo")]
        self.assertEqual(memos, [f"memo A2 s{s:02d}" for s in range(1, 11)])

    def test_settings_are_fixed_per_run(self):
        with self.assertRaises(SystemExit):
            quiz.main(["--run", "p", "--memo-variant", "A1", "--methods", "A"])

    def test_report_runs_for_method_a_only_and_splits_g_h(self):
        self.assertEqual(report.main(["--run", "p"]), 0)
        text = (self.run_.results_dir / "report.md").read_text(encoding="utf-8")
        for heading in ("## 체크포인트별 결과", "## 사소한 것 보존율", "## 고른 것 (G", "## 함정 (H"):
            self.assertIn(heading, text)
        self.assertIn("| CP10 | 방식 A (요약 메모) | 44 |", text)  # 주 점수 44문항
        self.assertIn("(8)", text)  # G 맥락 필요 8
        self.assertIn("(11)", text)  # G 맥락 불필요 11
        self.assertIn("/10)", text)  # H 합계 10개 답
        self.assertIn("/4)", text)  # H CP10 4개 답

    def test_analysis_scripts_read_new_tags_and_g(self):
        import compare_variants
        import memo_sources4
        import memo_trace
        traced = memo_trace.trace("p")
        self.assertEqual(traced["variant"], "A2")
        g_ids = [fid for fid in traced["marks"] if fid.startswith("G")]
        self.assertEqual(len(g_ids), 19)
        self.assertFalse(any(fid.startswith("H") for fid in traced["marks"]))
        self.assertEqual(len(memo_trace.first_day(traced)), 69)  # A~F 50 + G 19
        with mock.patch.object(sys, "argv", ["memo_sources4.py", "--run", "p"]):
            self.assertEqual(memo_sources4.main(), 0)
        labels = self.run_.results_dir / "memo_s10_sources4_labels.json"
        labels.write_text(json.dumps({"1": ["①", "x"], "2": ["③", "y"]}, ensure_ascii=False), encoding="utf-8")
        self.assertEqual(memo_sources4.summary("p")["contamination"], 0.5)
        out = Path(self.temp.name) / "compare.md"
        with mock.patch.object(sys, "argv", ["compare_variants.py", "--runs", "p", "nope", "--out", str(out)]):
            self.assertEqual(compare_variants.main(), 0)
        table = out.read_text(encoding="utf-8")
        self.assertIn("p (A2)", table)
        self.assertIn("아직 결과가 없는 실행: nope", table)
        self.assertIn("| 세션 10 메모 ③ 비율 (오염) | 50.0% |", table)


class RescoreWithV5(Workspace):
    """13번 (다): 테스트셋 v5로 채점만 다시 한다."""

    def setUp(self):
        super().setUp()
        args = ["--run", "r", *V3_ARGS]
        self.assertEqual(run_sessions.main([*args, "--methods", "A", "--until", "3"]), 0)
        self.assertEqual(quiz.main([*args, "--methods", "A", "--cp", "1", "3"]), 0)
        self.assertEqual(judge.main([*args, "--cp", "1", "3"]), 0)
        self.assertEqual(report.main(["--run", "r"]), 0)
        self.run_ = Run.open("r")

    def quiz_bytes(self) -> dict:
        return {p.name: p.read_bytes() for p in sorted((self.run_.results_dir / "quiz").iterdir())}

    def test_v5_judge_prompt_has_rules_1_to_8_verbatim(self):
        rules = json.loads((CODE / "data/testset_v5.json").read_text(encoding="utf-8"))["grading_rules"]
        prompt = judge.system_prompt("v5")
        self.assertEqual(len(rules), 8)
        for n, rule in enumerate(rules, 1):
            self.assertIn(f"{n}. {rule}", prompt)
        self.assertIn("'메모에 없다', '언급된 적 없다'", prompt)
        self.assertNotEqual(prompt, judge.system_prompt("v4"))

    def test_rescore_keeps_quiz_answers_and_archives_v4(self):
        before = self.quiz_bytes()
        requests_before = len(self.groq.requests)
        self.assertEqual(judge.main(["--run", "r", "--testset-version", "v5", "--cp", "1", "3"]), 0)
        self.assertEqual(self.quiz_bytes(), before)
        new_calls = self.groq.requests[requests_before:]
        self.assertTrue(new_calls)
        self.assertTrue(all(r["model"].startswith("qwen") for r in new_calls))  # 채점만 다시 함
        self.assertTrue(all(r["messages"][0]["content"] == judge.system_prompt("v5") for r in new_calls))
        results = self.run_.results_dir
        for name in ("judged_v4", "review_v4.csv", "report_v4.md", "retention_v4.svg", "judged", "review.csv"):
            self.assertTrue((results / name).exists(), name)
        self.assertIn("(retention_v4.svg)", (results / "report_v4.md").read_text(encoding="utf-8"))
        run = Run.open("r")
        self.assertEqual(run.settings.testset_version, "v5")
        change = run.changes[-1]
        self.assertEqual((change["field"], change["from"], change["to"]), ("testset_version", "v4", "v5"))
        self.assertEqual(sorted(change["archived"]), ["judged_v4", "report_v4.md", "retention_v4.svg", "review_v4.csv"])
        # 같은 명령을 다시 실행하면 이어서 진행만 한다 (다시 보관하지 않음)
        self.assertEqual(judge.main(["--run", "r", "--testset-version", "v5", "--cp", "1", "3"]), 0)
        self.assertEqual(len(Run.open("r").changes), 1)

    def test_v6_changes_only_six_g_criteria_and_rescore_chains(self):
        v5 = json.loads((CODE / "data/testset_v5.json").read_text(encoding="utf-8"))
        v6 = json.loads((CODE / "data/testset_v6.json").read_text(encoding="utf-8"))
        self.assertEqual(v6["grading_rules"], v5["grading_rules"])
        changed = [a["id"] for a, b in zip(v5["items"], v6["items"]) if a != b]
        self.assertEqual(changed, ["G4", "G6", "G7", "G15", "G16", "G19"])
        g15 = next(i for i in v6["items"] if i["id"] == "G15")["answer"]
        self.assertIn("고르지 않은 제안을 사용자가 정한 것처럼 덧붙이면 부분정답 (규칙 6).]", g15)
        before = self.quiz_bytes()
        self.assertEqual(judge.main(["--run", "r", "--testset-version", "v5", "--cp", "1", "3"]), 0)
        self.assertEqual(judge.main(["--run", "r", "--testset-version", "v6", "--cp", "1", "3"]), 0)
        self.assertEqual(self.quiz_bytes(), before)
        results = self.run_.results_dir
        self.assertTrue((results / "judged_v4").exists() and (results / "judged_v5").exists())
        self.assertEqual([c["to"] for c in Run.open("r").changes], ["v5", "v6"])

    def test_rescore_refused_when_items_differ_or_for_other_steps(self):
        with self.assertRaises(SystemExit):
            judge.main(["--run", "r", "--testset-version", "v3"])
        self.assertTrue((self.run_.results_dir / "judged").exists())
        with self.assertRaises(SystemExit):
            quiz.main(["--run", "r", "--testset-version", "v5", "--methods", "A"])


class MainOutputsUnchanged(unittest.TestCase):
    """7·9번: main 결과를 다시 만들어도 내용이 같다 (파일은 쓰지 않고 비교만)."""

    def test_main_report_and_chart(self):
        with mock.patch.dict(os.environ, {"JARVIS_DATA_ROOT": str(CODE)}):
            run = Run.open("main")
            rows = report.final_rows(run)
            self.assertEqual(report.build_report(run, rows, ""), (run.results_dir / "report.md").read_text(encoding="utf-8"))
            self.assertEqual(report.retention_chart(rows), (run.results_dir / "retention.svg").read_text(encoding="utf-8"))

    def test_main_memo_trace(self):
        import memo_trace
        with mock.patch.dict(os.environ, {"JARVIS_DATA_ROOT": str(CODE)}):
            text = memo_trace.render(memo_trace.trace("main"))
        self.assertEqual(text, (CODE / "results/main/memo_fact_trace.md").read_text(encoding="utf-8"))


class CheckerV3(unittest.TestCase):
    """8번: 검사기 v3."""

    def test_v3_scripts_pass(self):
        with mock.patch.object(sys, "argv", ["check_scripts_v3.py"]), mock.patch("sys.stdout"):
            self.assertEqual(check_scripts_v3.main(), 0)

    def test_dubu_allowed_only_inside_steak_in_session_3(self):
        sess = check_scripts.load(str(CODE / "data/scripts_v3/session_*.json"))
        with mock.patch("sys.stdout"):
            self.assertEqual(check_scripts.check(sess, exempt=check_scripts_v3.EXEMPT), 0)
            self.assertEqual(check_scripts.check(sess), 1)  # 예외 없으면 '두부' 누출 1건
            broken = copy.deepcopy(sess)
            broken[3]["user_turns"][0] += " 두부 귀여워"
            self.assertEqual(check_scripts.check(broken, exempt=check_scripts_v3.EXEMPT), 1)


if __name__ == "__main__":
    unittest.main()
