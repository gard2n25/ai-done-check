"""1-2 봇: 대화 지시문 v3 + 대화 답만 추론 medium + 빈 답 처리 + 정지 요청 파일 (2026-12-02).

Groq·텔레그램 실제 호출 없음 (test_live_bot의 가짜 클라이언트를 그대로 쓴다).
"""
import json
import sys
import unittest
from pathlib import Path

CODE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(CODE))
sys.path.insert(0, str(CODE / "tests"))

import test_live_bot as base  # noqa: E402  (시험 클래스는 가져오지 않는다: 두 번 돌지 않게)
from config import read_json  # noqa: E402
from live import bot as live_bot  # noqa: E402
from live.bot import ERROR_TEXT, load_prompt, system_text  # noqa: E402
from live.settings import LIVE_DIR, MEMORY_SETTINGS, LiveSettings  # noqa: E402

DOC_V3 = base.DOC.with_name("1-2 대화 지시문 v3.md")
PROMPT_V3 = LIVE_DIR / "prompt_v3.txt"


class PromptV3(base.LiveCase):
    def test_v3_file_is_doc_block(self):
        if not DOC_V3.exists():
            self.skipTest("옵시디언 문서 없음")
        self.assertEqual(PROMPT_V3.read_text(encoding="utf-8"), base.doc_block(DOC_V3))
        load_prompt(PROMPT_V3)  # 날짜·시각·기억 자리가 한 번씩
        self.assertTrue(base.PROMPT_V2.exists())
        self.assertTrue(base.PROMPT_PATH.exists())

    def test_default_chat_v3_medium_memo_low(self):
        self.groq = base.FakeGroq(memo=base.Commands.MEMO)
        self.make()
        self.say("나 망원동 살아")
        said_at = self.clock.now
        self.say("/끝")
        chat = [c for c in self.groq.calls if c["tag"].startswith("chat")]
        memo = [c for c in self.groq.calls if c["tag"].startswith("memo")]
        self.assertEqual(chat[0]["messages"][0]["content"], system_text(load_prompt(PROMPT_V3), said_at, ""))
        self.assertEqual(chat[0]["reasoning_effort"], "medium")
        self.assertTrue(memo)
        head = load_prompt(PROMPT_V3).splitlines()[0]
        for call in memo:
            self.assertEqual(call["reasoning_effort"], "low")
            self.assertFalse(any(head in m["content"] for m in call["messages"]))
        self.assertEqual(self.bot.prompt_name, "prompt_v3")
        self.assertEqual(MEMORY_SETTINGS.reasoning_effort, "low")

    def test_old_settings_still_work(self):
        self.make(settings=LiveSettings(prompt_file="prompt_v2.txt", chat_reasoning_effort="low"))
        self.say("안녕")
        call = self.groq.calls[0]
        self.assertEqual(call["messages"][0]["content"], system_text(load_prompt(base.PROMPT_V2), self.clock.now, ""))
        self.assertEqual(call["reasoning_effort"], "low")

    def test_settings_json_overrides(self):
        self.data.mkdir(parents=True)
        (self.data / "settings.json").write_text('{"chat_reasoning_effort": "high"}', encoding="utf-8")
        self.assertEqual(live_bot.load_settings(self.data).chat_reasoning_effort, "high")


class EmptyReply(base.LiveCase):
    def test_empty_and_blank_reply_is_error(self):
        for reply in ("", "  \n "):
            with self.subTest(reply=repr(reply)):
                self.setUp()
                self.groq = base.FakeGroq(replies=[reply])
                self.make()
                self.say("안녕")
                self.assertEqual(self.tg.texts(), [ERROR_TEXT])
                meta = read_json(self.data / "sessions" / "session_001.json")["turn_meta"][0]
                self.assertEqual(meta["outcome"], "error")
                self.assertIn("대화 답 비었음 (세션 1 턴 1)", self.out.getvalue())
                errors = [json.loads(l) for l in (self.data / "errors.jsonl").read_text(encoding="utf-8").splitlines()]
                self.assertEqual([(e["error"], e["session"], e["turn"]) for e in errors], [("empty_chat_reply", 1, 1)])


class CallsEffort(base.LiveCase):
    def test_calls_jsonl_has_effort(self):
        self.groq = base.FakeGroq(memo=base.Commands.MEMO)
        self.make()
        self.say("안녕")
        self.say("/끝")
        calls = [json.loads(l) for l in (self.data / "calls.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual([(c["tag"], c["reasoning_effort"]) for c in calls],
                         [("chat", "medium")] + [(c["tag"], "low") for c in calls[1:]])
        self.assertTrue(all(c["tag"].startswith("memo") for c in calls[1:]))
        self.assertEqual(calls[0]["prompt"], "prompt_v3")


class StopRequest(base.LiveCase):
    def _serve(self, on_poll):
        stop = self.data / "stop.request"
        polls = []
        shutdowns = []
        real_shutdown = self.bot.shutdown

        def poll():
            polls.append(1)
            on_poll(len(polls), stop)
            if len(polls) > 20:
                raise AssertionError("멈추지 않음")

        def shutdown():
            shutdowns.append(1)
            real_shutdown()

        self.bot.poll_once = poll
        self.bot.shutdown = shutdown
        result = live_bot.serve(self.bot, CHAT_ID, stop, sleep=lambda s: None)
        return result, polls, shutdowns, stop

    def test_stop_file_shuts_down(self):
        self.groq = base.FakeGroq(memo=base.Commands.MEMO)
        self.make()
        self.say("안녕")
        self.assertEqual(self.bot.state["open"], 1)

        def on_poll(n, stop):
            if n == 3:
                stop.write_text("", encoding="utf-8")

        result, polls, shutdowns, stop = self._serve(on_poll)
        self.assertEqual((result, len(polls), len(shutdowns)), (0, 3, 1))
        self.assertFalse(stop.exists())
        self.assertIsNone(self.bot.state["open"])
        self.assertEqual(read_json(self.data / "sessions" / "session_001.json")["end_reason"], "shutdown")
        out = self.out.getvalue()
        self.assertIn("정지 요청 파일을 보고 끕니다", out)
        self.assertIn("꺼졌습니다.", out)

    def test_old_stop_file_removed_at_start(self):
        self.make()
        self.data.mkdir(parents=True, exist_ok=True)
        (self.data / "stop.request").write_text("", encoding="utf-8")

        def on_poll(n, stop):
            self.assertFalse(stop.exists())  # 켤 때 지웠다
            if n == 4:
                stop.write_text("", encoding="utf-8")

        result, polls, shutdowns, stop = self._serve(on_poll)
        self.assertEqual((len(polls), len(shutdowns)), (4, 1))  # 바로 꺼지지 않았다

    def test_ctrl_c_same_path(self):
        self.make()

        def on_poll(n, stop):
            if n == 2:
                raise KeyboardInterrupt

        result, polls, shutdowns, stop = self._serve(on_poll)
        self.assertEqual((result, len(polls), len(shutdowns)), (0, 2, 1))

    def test_run_uses_serve_with_stop_path(self):
        self.assertEqual(live_bot.STOP_PATH, live_bot.DATA_DIR / "stop.request")


CHAT_ID = base.CHAT

if __name__ == "__main__":
    unittest.main()
