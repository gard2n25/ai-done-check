"""기억 진단 v1 보여주기 설정 (2026-11-28). API 호출 없음.

- m_merge_chose (A): current user_chose 줄 중 chosen_from (session, turn)이 같은 줄들을 첫 줄 자리에 한 줄로
- m_request_style (B): v2면 부탁 표시 글을 바꾸고 끝 물음표를 뺀다 (150자 자르기는 그대로)
- 둘 다 꺼져 있으면 보여주기 글이 지금과 같다 (v4-m2c-r1 CP10 퀴즈 요청과 글자까지 비교)
"""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

CODE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(CODE))

from config import Run, read_json, run_arg_parser, settings_overrides  # noqa: E402
from jarvis import system_prompt  # noqa: E402
from memory_m import REQUEST_LIMIT, StructuredMemory, render  # noqa: E402

M2C = {"script_version": "v4", "testset_version": "v7", "memory_type": "M", "m_variant": "M2", "m_prompt": "v4",
       "m_show_date": True, "m_pick_pass": True, "m_missing_pass": True, "m_jarvis_only_warn": True,
       "m_chose_context": True}


def line(i, text, source="user_chose", origin=(1, 2), status="current", kind="선호", date="2027-01-04",
         request="점심 뭐 먹지?"):
    out = {"id": f"m{i:03d}", "text": text, "kind": kind, "source": source, "status": status, "date": date,
           "evidence": {"session": 1, "turn": 3, "quote": text}, "replaced_by": None}
    if source == "user_chose":
        out["chosen_from"] = {"session": origin[0], "turn": origin[1]}
        if request is not None:
            out["request"] = request
    return out


def body(text):
    """보여주기 글에서 '- ' 줄만."""
    return [x[2:] for x in text.splitlines() if x.startswith("- ")]


class MergeChose(unittest.TestCase):
    def test_two_lines(self):
        lines = [line(1, "국밥"), line(2, "산책", source="user_said", request=None),
                 line(3, "냉면", date="2027-01-05", request="다른 부탁")]
        merged = body(render(lines, "M2", show_date=True, chose_context=True, merge_chose=True))
        self.assertEqual(merged, ['(1월 4일) 국밥 + 냉면 (사용자가 고름, 같은 부탁에서 함께 고름) (부탁: "점심 뭐 먹지?")',
                                  "(1월 4일) 산책"])

    def test_three_lines_and_other_origin(self):
        lines = [line(1, "가"), line(2, "나", origin=(1, 4)), line(3, "다"), line(4, "라")]
        merged = body(render(lines, "M2", chose_context=True, merge_chose=True))
        self.assertEqual(merged, ['가 + 다 + 라 (사용자가 고름, 같은 부탁에서 함께 고름) (부탁: "점심 뭐 먹지?")',
                                  '나 (사용자가 고름) (부탁: "점심 뭐 먹지?")'])

    def test_past_lines_not_merged(self):
        lines = [line(1, "가", status="past"), line(2, "나")]
        self.assertEqual(body(render(lines, "M2", chose_context=True, merge_chose=True)),
                         ['나 (사용자가 고름) (부탁: "점심 뭐 먹지?")'])

    def test_single_line_same_as_now(self):
        lines = [line(1, "가"), line(2, "나", origin=(2, 1))]
        self.assertEqual(render(lines, "M2", True, True, True, merge_chose=True), render(lines, "M2", True, True, True))

    def test_request_once_without_chose_context(self):
        lines = [line(1, "가"), line(2, "나")]
        self.assertEqual(body(render(lines, "M2", merge_chose=True)), ["가 + 나 (사용자가 고름, 같은 부탁에서 함께 고름)"])
        text = render(lines, "M2", chose_context=True, merge_chose=True)
        self.assertEqual(text.count("부탁: "), 1)


class MergedRequest(unittest.TestCase):
    """2026-11-29: 합친 줄의 부탁은 묶음 안에서 request가 있는 첫 줄의 것."""

    def test_second_line_request_when_first_has_none(self):
        lines = [line(1, "가", request=None), line(2, "나", request="둘째 부탁")]
        self.assertEqual(body(render(lines, "M2", chose_context=True, merge_chose=True)),
                         ['가 + 나 (사용자가 고름, 같은 부탁에서 함께 고름) (부탁: "둘째 부탁")'])

    def test_first_line_request_kept(self):
        lines = [line(1, "가", request="첫 부탁"), line(2, "나", request="둘째 부탁")]
        self.assertEqual(body(render(lines, "M2", chose_context=True, merge_chose=True)),
                         ['가 + 나 (사용자가 고름, 같은 부탁에서 함께 고름) (부탁: "첫 부탁")'])

    def test_a_runs_requests_unchanged(self):
        """1-1 A 시험(a-m2c-r*)의 CP10 퀴즈 요청 system 글이 지금 코드로 만든 글과 같다."""
        for name in ("a-m2c-r1-p1", "a-m2c-r2-p1", "a-m2c-r3-p1"):
            log = CODE / "logs" / name / "api_calls.jsonl"
            if not log.exists():
                self.skipTest(f"{name} 기록 없음")
            run = Run.open(name)
            text = StructuredMemory(run, None).context_for_quiz([], 10)
            sent = [json.loads(l)["request"]["messages"][0]["content"] for l in log.read_text(encoding="utf-8").splitlines()
                    if json.loads(l)["tag"].startswith("quiz A cp10") and json.loads(l)["status"] == 200]
            self.assertEqual(len(sent), 8)
            for content in sent:
                self.assertTrue(content.endswith("\n\n" + text), name)


class RequestStyle(unittest.TestCase):
    def test_v2_mark_and_question(self):
        for request in ("점심 뭐 먹지?", "점심 뭐 먹지？ ", "점심 뭐 먹지??"):
            self.assertEqual(body(render([line(1, "국밥", request=request)], "M2", chose_context=True,
                                         request_style="v2")),
                             ['국밥 (사용자가 고름) (이 부탁에 자비스가 추천한 것 중에서 고름: "점심 뭐 먹지")'])
        # 가운데 물음표는 그대로
        self.assertIn('"뭐? 진짜 먹지"', render([line(1, "국밥", request="뭐? 진짜 먹지")], "M2", chose_context=True,
                                               request_style="v2"))

    def test_v2_cut_after_question_removed(self):
        exact = "가" * REQUEST_LIMIT + "?"  # 물음표를 빼면 150자: 자르지 않는다
        self.assertIn(f'"{"가" * REQUEST_LIMIT}")', render([line(1, "x", request=exact)], "M2", chose_context=True,
                                                           request_style="v2"))
        long = "나" * (REQUEST_LIMIT + 5) + "?"
        self.assertIn(f'"{"나" * REQUEST_LIMIT}…")', render([line(1, "x", request=long)], "M2", chose_context=True,
                                                            request_style="v2"))
        # v1은 물음표를 그대로 두고 자른다 (지금과 같음)
        self.assertIn(f'(부탁: "{"가" * REQUEST_LIMIT}…")', render([line(1, "x", request=exact)], "M2",
                                                                  chose_context=True))

    def test_a_and_b_together(self):
        lines = [line(1, "가"), line(2, "나")]
        self.assertEqual(body(render(lines, "M2", chose_context=True, merge_chose=True, request_style="v2")),
                         ['가 + 나 (사용자가 고름, 같은 부탁에서 함께 고름) (이 부탁에 자비스가 추천한 것 중에서 고름: "점심 뭐 먹지")'])


class RealMemory(unittest.TestCase):
    """v4-m2c-r1 기억을 복사해 StructuredMemory로 보여주기 글을 만든다 (원래 폴더는 읽기만)."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        patcher = mock.patch.dict(os.environ, {"JARVIS_DATA_ROOT": self.temp.name})
        patcher.start()
        self.addCleanup(patcher.stop)

    def memory(self, name, extra):
        run = Run.open(name, {**M2C, **extra})
        shutil.copytree(CODE / "memory" / "v4-m2c-r1", run.memory_dir, dirs_exist_ok=True)
        return run, StructuredMemory(run, None)

    def test_off_matches_sent_quiz_request(self):
        run, memory = self.memory("off", {})
        sent = []
        for raw in (CODE / "logs" / "v4-m2c-r1" / "api_calls.jsonl").read_text(encoding="utf-8").splitlines():
            record = json.loads(raw)
            if record["tag"].startswith("quiz A cp10") and record["status"] == 200:
                sent.append(record["request"]["messages"][0]["content"])
        self.assertEqual(len(sent), 8)
        text = memory.context_for_quiz([], 10)
        for content in sent:
            self.assertTrue(content.endswith("\n\n" + text))
        self.assertEqual(memory.context_for_turn("x", 11), text)

    def test_store_and_memo_request_unchanged(self):
        _, plain = self.memory("plain", {})
        run, both = self.memory("both", {"m_merge_chose": True, "m_request_style": "v2"})
        snap = read_json(run.memory_dir / "m_history" / "session_10.json")
        self.assertEqual(snap, read_json(CODE / "memory" / "v4-m2c-r1" / "m_history" / "session_10.json"))
        turns = [{"user": "안녕", "assistant": "네"}]
        self.assertEqual(both.request_messages(11, "2027-03-10", turns), plain.request_messages(11, "2027-03-10", turns))

    def test_turn_and_quiz_both_apply(self):
        _, plain = self.memory("p", {})
        _, merged = self.memory("a", {"m_merge_chose": True})
        _, styled = self.memory("b", {"m_request_style": "v2"})
        for memory in (merged, styled):
            self.assertNotEqual(memory.context_for_quiz([], 10), plain.context_for_quiz([], 10))
            self.assertEqual(memory.context_for_turn("x", 11), memory.context_for_quiz([], 10))
        self.assertIn("같은 부탁에서 함께 고름", merged.context_for_quiz([], 10))
        self.assertIn("이 부탁에 자비스가 추천한 것 중에서 고름", styled.context_for_quiz([], 10))
        self.assertNotIn("같은 부탁에서 함께 고름", styled.context_for_quiz([], 10))


class Settings(unittest.TestCase):
    def test_cli_and_old_config(self):
        parser = run_arg_parser("x", with_settings=True)
        args = settings_overrides(parser.parse_args(["--run", "x", "--m-merge-chose", "--m-request-style", "v2"]))
        self.assertEqual((args["m_merge_chose"], args["m_request_style"]), (True, "v2"))
        args = settings_overrides(parser.parse_args(["--run", "x"]))
        self.assertEqual((args["m_merge_chose"], args["m_request_style"]), (None, None))
        real = read_json(CODE / "results" / "v4-m2c-r1" / "config.json")["settings"]
        self.assertNotIn("m_merge_chose", real)

    def test_system_prompt_shape(self):  # 퀴즈 기억 글은 system 끝에 붙는다 (위 비교의 전제)
        self.assertTrue(system_prompt("2027-03-08", "", "기억").endswith("\n\n기억"))


if __name__ == "__main__":
    unittest.main()
