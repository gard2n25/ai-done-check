"""네트워크 없이 가짜 Groq로 전체 흐름을 검증한다. 실행: python -m unittest discover tests"""
import csv
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import judge
import quiz
import report
import run_sessions
from config import Run
from groq_client import GroqClient
from memory_b import TranscriptSearchMemory, bm25_scores, tokenize
from testset import CHECKPOINTS, questions_for

SECRET_REASONING = "내부추론비밀문장"


class FakeResponse:
    def __init__(self, body, status=200, headers=None):
        self.status_code = status
        self.headers = headers or {}
        self._body = body

    def json(self):
        return self._body


def ok(content, finish="stop", reasoning=SECRET_REASONING):
    return FakeResponse({
        "choices": [{"message": {"content": content, "reasoning": reasoning}, "finish_reason": finish}],
        "usage": {"prompt_tokens": 100, "completion_tokens": 40},
    })


class FakeGroq:
    """요청 내용을 보고 역할에 맞는 답을 돌려주며, 받은 요청을 기록한다."""

    def __init__(self):
        self.requests = []
        self.fail_at = None

    def __call__(self, url, headers=None, json=None, timeout=None):
        self.requests.append(json)
        if self.fail_at == len(self.requests):
            return FakeResponse({"error": {"message": "limit"}}, 429, {"retry-after": "9999"})
        last = json["messages"][-1]["content"]
        if json["model"].startswith("qwen"):
            return ok('{"label": "정답", "reason": "기준과 같음"}', reasoning=None)
        if last.startswith("아래 질문에"):
            numbers = re.findall(r"^(\d+)\. ", last, re.M)
            import json as json_module
            return ok(json_module.dumps({n: f"답{n}" for n in numbers}, ensure_ascii=False))
        if "장기 기억" in json["messages"][0]["content"]:
            session = len([r for r in self.requests if "장기 기억" in r["messages"][0]["content"]])
            return ok(f"메모{session}: 프론트엔드, 민지, 12월 5일")
        return ok("네, 알겠어요.")


class Workspace(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.groq = FakeGroq()
        patches = [
            mock.patch.dict(os.environ, {"JARVIS_DATA_ROOT": self.temp.name, "GROQ_API_KEY": "test-key"}),
            mock.patch("groq_client.requests.post", self.groq),
            mock.patch("groq_client.time.sleep"),
            mock.patch("groq_client.load_dotenv"),
        ]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addCleanup(self.temp.cleanup)

    def chat_requests(self):
        return [r for r in self.groq.requests if r["messages"][0]["content"].startswith("너는 사용자의")]


class TestsetScope(unittest.TestCase):
    def test_question_counts_match_testset_document(self):
        self.assertEqual([len(questions_for(cp)) for cp in CHECKPOINTS], [6, 19, 31, 50])

    def test_updated_fact_switches_answer_after_update_session(self):
        before = {q.id: q for q in questions_for(5)}["E2"]
        after = {q.id: q for q in questions_for(10)}["E2"]
        self.assertEqual((before.criterion, before.outdated_answer), ("맥북", None))
        self.assertEqual((after.criterion, after.outdated_answer), ("윈도우 노트북", "맥북"))


class Batching(unittest.TestCase):
    def test_batches_are_complete_and_never_leak_answers(self):
        for cp in CHECKPOINTS:
            questions = questions_for(cp)
            batches = quiz.make_batches(questions, cp)
            self.assertEqual(sorted(q.id for b in batches for q in b), sorted(q.id for q in questions))
            self.assertTrue(all(len(b) <= 10 for b in batches))
            for batch in batches:
                for first in batch:
                    self.assertFalse(any(quiz.conflicts(first.id, q.id) for q in batch))

    def test_every_answer_name_inside_another_question_is_registered(self):
        answers = {"C4": "하은", "C1": "민지", "C3": "태오", "B6": "클라이밍"}
        for answer_id, word in answers.items():
            revealing = {q.id for q in questions_for(10) if word in q.question}
            self.assertEqual(revealing, quiz.ANSWER_REVEALED_BY[answer_id])


class Parsing(unittest.TestCase):
    def test_answers_are_read_from_fenced_json(self):
        self.assertEqual(quiz.parse_answers('```json\n{"1": "가", "2": "나"}\n```', 2), ["가", "나"])

    def test_missing_answer_is_a_format_error(self):
        self.assertIsNone(quiz.parse_answers('{"1": "가"}', 2))
        self.assertIsNone(quiz.parse_answers("JSON 아님", 1))


class Search(unittest.TestCase):
    def test_particle_attached_name_matches(self):
        self.assertIn("민지", tokenize("민지가"))
        scores = bm25_scores("민지 어디 간대", ["민지가 일본에 간대", "오늘 점심은 김치찌개"])
        self.assertGreater(scores[0], scores[1])

    def test_store_is_idempotent(self):
        with tempfile.TemporaryDirectory() as root, mock.patch.dict(os.environ, {"JARVIS_DATA_ROOT": root}):
            memory = TranscriptSearchMemory(Run.open("r"))
            turns = [{"user": "민지가 왔어", "assistant": "네"}]
            memory.end_session(1, "2026-12-01", turns)
            memory.end_session(1, "2026-12-01", turns)
            self.assertEqual(memory.context_for_turn("민지", 2).count("민지가 왔어"), 1)
            self.assertEqual(memory.context_for_turn("민지", 1), "")


class Pipeline(Workspace):
    def run_all(self):
        self.assertEqual(run_sessions.main(["--run", "t", "--until", "3"]), 0)
        self.assertEqual(quiz.main(["--run", "t", "--cp", "1", "3"]), 0)
        self.assertEqual(judge.main(["--run", "t", "--cp", "1", "3"]), 0)
        self.assertEqual(report.main(["--run", "t"]), 0)
        return Run.open("t")

    def test_full_flow_produces_report_and_respects_design_rules(self):
        run = self.run_all()
        chats = self.chat_requests()
        first_chat = chats[0]
        self.assertIn("2026년 12월 1일 화요일", first_chat["messages"][0]["content"])
        self.assertEqual(first_chat["model"], "openai/gpt-oss-20b")
        self.assertEqual(first_chat["reasoning_effort"], "low")
        self.assertEqual(first_chat["temperature"], 0.3)

        conversation = run.conversation_path("A", 1).read_text(encoding="utf-8")
        self.assertNotIn(SECRET_REASONING, conversation)
        self.assertFalse(any(SECRET_REASONING in json.dumps(r, ensure_ascii=False) for r in self.groq.requests))
        log = run.api_log_path.read_text(encoding="utf-8")
        self.assertIn(SECRET_REASONING, log)
        self.assertIn('"prompt_tokens": 100', log)
        self.assertNotIn("test-key", log)

        self.assertTrue((run.results_dir / "report.md").exists())
        self.assertIn("<svg", (run.results_dir / "retention.svg").read_text(encoding="utf-8"))

    def test_judge_uses_qwen_without_reasoning_at_temperature_zero(self):
        self.run_all()
        judge_calls = [r for r in self.groq.requests if r["model"] == "qwen/qwen3.8-27b"]
        self.assertEqual(len(judge_calls), 3 * (6 + 19))
        for call in judge_calls:
            self.assertEqual(call["temperature"], 0.0)
            self.assertEqual(call["reasoning_effort"], "none")
            self.assertEqual(call["reasoning_format"], "parsed")
            self.assertEqual(call["response_format"], {"type": "json_object"})

    def test_judge_switch_is_recorded_and_refused_after_judging(self):
        self.assertEqual(run_sessions.main(["--run", "t", "--until", "1"]), 0)
        config = Run.open("t").config_path
        saved = json.loads(config.read_text(encoding="utf-8"))
        saved["settings"]["judge_model"] = "llama-3.3-70b-versatile"
        config.write_text(json.dumps(saved), encoding="utf-8")
        self.assertEqual(quiz.main(["--run", "t", "--cp", "1"]), 0)

        self.assertEqual(judge.main(["--run", "t", "--cp", "1", "--judge-model", "qwen/qwen3.8-27b",
                                     "--reason", "llama 404"]), 0)
        run = Run.open("t")
        self.assertEqual(run.settings.judge_model, "qwen/qwen3.8-27b")
        self.assertEqual(run.changes[0]["from"], "llama-3.3-70b-versatile")
        self.assertIn("llama 404", (report.main(["--run", "t"]), run.results_dir.joinpath("report.md")
                                    .read_text(encoding="utf-8"))[1])
        with self.assertRaises(SystemExit):
            judge.main(["--run", "t", "--judge-model", "openai/gpt-oss-120b", "--reason", "x"])

    def test_every_call_saves_its_exact_system_prompt(self):
        run = self.run_all()
        lines = run.system_prompt_log_path.read_text(encoding="utf-8").splitlines()
        records = [json.loads(line) for line in lines]
        self.assertEqual(len(records), len(self.groq.requests))
        self.assertEqual(records[0]["tag"], "chat A s01 t0")
        for record, request in zip(records, self.groq.requests):
            self.assertEqual(record["system_prompt"], request["messages"][0]["content"])
            self.assertEqual(record["model"], request["model"])

    def test_quiz_sees_only_memory_as_of_checkpoint(self):
        self.run_all()
        quizzes = [r for r in self.groq.requests if r["messages"][-1]["content"].startswith("아래 질문에")]
        self.assertTrue(all(len(r["messages"]) == 2 for r in quizzes))
        cp1 = [r for r in quizzes if "2026년 12월 1일" in r["messages"][0]["content"]]
        systems = [r["messages"][0]["content"] for r in cp1]
        self.assertTrue(any("[" not in s for s in systems), "방식 0에는 기억 블록이 없어야 한다")
        self.assertTrue(any("메모1" in s for s in systems), "CP1은 세션 1 메모를 써야 한다")
        self.assertFalse(any("메모2" in s or "메모3" in s or "(2026-12-02)" in s for s in systems))

    def test_resumes_after_rate_limit_without_repeating_turns(self):
        self.groq.fail_at = 4
        self.assertEqual(run_sessions.main(["--run", "t", "--until", "1", "--methods", "A"]), 1)
        run = Run.open("t")
        self.assertEqual(len(json.loads(run.conversation_path("A", 1).read_text(encoding="utf-8"))["turns"]), 3)
        self.groq.fail_at = None
        self.assertEqual(run_sessions.main(["--run", "t", "--until", "1", "--methods", "A"]), 0)
        saved = json.loads(run.conversation_path("A", 1).read_text(encoding="utf-8"))
        self.assertEqual(len(saved["turns"]), 6)
        self.assertTrue(saved["memory_saved"])
        self.assertEqual(len(self.chat_requests()), 7)  # 성공 6번 + 429 1번

    def test_human_labels_override_llm_and_survive_rejudging(self):
        run = self.run_all()
        with run.review_path.open(encoding="utf-8-sig", newline="") as file:
            rows = list(csv.DictReader(file))
        self.assertTrue(rows)
        rows[0]["human_label"] = "오답"
        with run.review_path.open("w", encoding="utf-8-sig", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=judge.REVIEW_FIELDS)
            writer.writeheader()
            writer.writerows(rows)

        judge.write_review_sheet(run)
        self.assertEqual(judge.read_human_labels(run)[rows[0]["key"]], "오답")
        final = {r["key"]: r for r in report.final_rows(run)}
        self.assertEqual(final[rows[0]["key"]]["label"], "오답")
        self.assertIn("채점 일치율 0.0%", report.agreement(list(final.values()), run))

    def test_review_sheet_keeps_every_dont_know_from_memory_methods(self):
        run = Run.open("t")
        rows = [
            {"key": f"k-{method}-{label}-{i}", "method": method, "llm_label": label}
            for method in ("0", "A", "B") for label in ("모름", "정답") for i in range(10)
        ]
        with mock.patch("judge.collect_rows", return_value=rows):
            judge.write_review_sheet(run)
        with run.review_path.open(encoding="utf-8-sig", newline="") as file:
            keys = {row["key"] for row in csv.DictReader(file)}
        for method in ("A", "B"):
            self.assertTrue(all(f"k-{method}-모름-{i}" in keys for i in range(10)))
        sampled = [k for k in keys if "-0-모름-" in k or "-정답-" in k]
        self.assertEqual(len(sampled), 8)  # 나머지 40개의 20%

    def test_judge_uses_testset_grading_rules_verbatim(self):
        rules = json.loads((Path(__file__).resolve().parent.parent / "data/testset.json")
                           .read_text(encoding="utf-8"))["grading_rules"]
        self.assertEqual(len(rules), 4)
        for number, rule in enumerate(rules, 1):
            self.assertIn(f"{number}. {rule}", judge.SYSTEM)
        self.assertNotIn("괄호", judge.SYSTEM)

    def test_criteria_keep_grading_instructions(self):
        criteria = {q.id: q.criterion for q in questions_for(10)}
        self.assertEqual(criteria["A1"], "프론트엔드 개발자")
        self.assertIn("[채점:", criteria["B3"])
        self.assertIn("[채점:", criteria["E8"])

    def test_review_sheet_takes_twenty_percent_of_correct_answers(self):
        run = self.run_all()
        total = len(judge.collect_rows(run))
        with run.review_path.open(encoding="utf-8-sig", newline="") as file:
            self.assertEqual(len(list(csv.DictReader(file))), -(-total // 5))


class ClientBehavior(Workspace):
    def client(self):
        return GroqClient(Run.open("c"))

    def call(self, client):
        return client.complete("t", "m", [{"role": "user", "content": "x"}], 0.3, 100, "low")

    def test_short_rate_limit_is_waited_out(self):
        responses = [FakeResponse({}, 429, {"retry-after": "1"}), ok("답")]
        with mock.patch("groq_client.requests.post", side_effect=responses):
            self.assertEqual(self.call(self.client()).content, "답")

    def test_truncated_answer_retries_with_larger_budget(self):
        sizes = []

        def post(url, headers=None, json=None, timeout=None):
            sizes.append(json["max_completion_tokens"])
            return ok("", finish="length") if len(sizes) == 1 else ok("완성")

        with mock.patch("groq_client.requests.post", post):
            self.assertEqual(self.call(self.client()).content, "완성")
        self.assertEqual(sizes, [100, 200])

    def test_changing_settings_on_existing_run_is_refused(self):
        Run.open("c", {"jarvis_temperature": 0.3})
        with self.assertRaises(SystemExit):
            Run.open("c", {"jarvis_temperature": 1.0})


if __name__ == "__main__":
    unittest.main()
