"""대본 v4·테스트셋 v7 데이터와, 이 둘을 고를 수 있게 한 최소 코드 변경 (API 호출 없음)."""
from __future__ import annotations

import contextlib
import io
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import check_scripts_v4  # noqa: E402
import quiz  # noqa: E402
from config import SCRIPT_VERSIONS, TESTSET_VERSIONS, session_date  # noqa: E402
from report import SESSION_ONE_KEYWORDS, session_one_keywords  # noqa: E402
from testset import grading_rules, load_script, questions_for  # noqa: E402


class CheckerPasses(unittest.TestCase):
    def test_checker_has_no_errors(self):
        with contextlib.redirect_stdout(io.StringIO()):
            errors, _ = check_scripts_v4.run_checks(check_scripts_v4.build.SCRIPT_DOC,
                                                     check_scripts_v4.build.TESTSET_DOC, skip_existing=True)
        self.assertEqual(errors, [])


class VersionChoices(unittest.TestCase):
    def test_new_versions_are_added_after_old_ones(self):
        self.assertEqual(SCRIPT_VERSIONS, ("v2", "v3", "v4"))
        self.assertEqual(TESTSET_VERSIONS, ("v3", "v4", "v5", "v6", "v7"))

    def test_old_dates_are_unchanged(self):
        for n in range(1, 11):
            self.assertEqual(session_date(n), f"2026-12-{n:02d}")
            for version in ("v2", "v3"):
                self.assertEqual(session_date(n, version), f"2026-12-{n:02d}")

    def test_v4_dates_come_from_script_files(self):
        for n in range(1, 11):
            self.assertEqual(session_date(n, "v4"), f"2027-01-{n + 3:02d}")
            self.assertEqual(load_script(n, "v4")["date"], session_date(n, "v4"))

    def test_v7_questions_and_rules(self):
        self.assertEqual([len(questions_for(cp, "v7")) for cp in (1, 3, 5, 10)], [12, 31, 51, 78])
        self.assertEqual(len(grading_rules("v7")), 10)
        self.assertEqual(grading_rules("v7")[:8], grading_rules("v6"))

    def test_old_revealed_tables_are_unchanged(self):
        table = quiz.REVEALED_BY_TESTSET
        self.assertIs(table["v3"], quiz.ANSWER_REVEALED_BY)
        for version in ("v4", "v5", "v6"):
            self.assertIs(table[version], quiz.ANSWER_REVEALED_BY_V4)
        self.assertIs(table["v7"], quiz.ANSWER_REVEALED_BY_V7)

    def test_session_one_keywords(self):
        self.assertEqual(session_one_keywords("v2"), SESSION_ONE_KEYWORDS)
        self.assertEqual(session_one_keywords("v3"), SESSION_ONE_KEYWORDS)
        self.assertEqual(session_one_keywords("v4"), ("편집자", "오이", "콩이", "1월 6일", "수원"))


class QuizDate(unittest.TestCase):
    class FakeMemory:
        def context_for_quiz(self, questions, cp):
            return ""

    class FakeJarvis:
        def __init__(self):
            self.memory = QuizDate.FakeMemory()
            self.dates = []

        def answer_quiz(self, date, memory_text, prompt, tag):
            self.dates.append(date)
            return type("C", (), {"content": '{"1": "답"}'})()

    def test_ask_batch_default_date_is_unchanged(self):
        jarvis = self.FakeJarvis()
        quiz.ask_batch(jarvis, 3, questions_for(3, "v6")[:1], "t")
        self.assertEqual(jarvis.dates, ["2026-12-03"])

    def test_ask_batch_uses_given_date(self):
        jarvis = self.FakeJarvis()
        quiz.ask_batch(jarvis, 3, questions_for(3, "v7")[:1], "t", session_date(3, "v4"))
        self.assertEqual(jarvis.dates, ["2027-01-06"])


if __name__ == "__main__":
    unittest.main()
