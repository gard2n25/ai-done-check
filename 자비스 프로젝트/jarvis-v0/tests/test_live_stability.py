"""1-2 봇 안정성 수정 (2026-11-30). Groq·텔레그램 호출 없음 (가짜로 확인한다).

[1] 첫 턴 보내기 실패 뒤 last_user_at=None 크래시  [2] 깨진 JSONL 줄  [3] 두 번 실행 막기·임시 파일 이름
[4] 답 보내기 실패  [5] apply_missing 순서  [6] 빈 세션·typing·콜백·errors.jsonl 잠금  [7] 민감정보 감지
"""
import datetime as dt
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

CODE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(CODE))
sys.path.insert(0, str(CODE / "tests"))

import config  # noqa: E402
import test_live_bot as base  # noqa: E402  (시험 클래스는 이 모듈에 가져오지 않는다: 두 번 돌지 않게)
from config import read_json, write_json  # noqa: E402
from groq_client import ApiError  # noqa: E402
from live import bot as live_bot  # noqa: E402
from live.costs import GuardedClient, SpendMeter  # noqa: E402
from live.telegram import TelegramApi, TelegramError  # noqa: E402
from memory_m import MISSING_SAME_REASON, Store  # noqa: E402

CHAT = base.CHAT
LiveCase = base.LiveCase
FakeGroq = base.FakeGroq


def session_file(case, number=1):
    return read_json(case.data / "sessions" / f"session_{number:03d}.json")


def errors(case):
    path = case.data / "errors.jsonl"
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def fail_first_sends(tg, count=1):
    """sendMessage를 처음 count번 TelegramError로 만든다."""
    real = tg.send_message
    left = {"n": count}

    def flaky(chat_id, text, **kwargs):
        if left["n"] > 0:
            left["n"] -= 1
            raise TelegramError("sendMessage: ConnectionError")
        return real(chat_id, text, **kwargs)

    tg.send_message = flaky


class LastUserAt(LiveCase):
    """[1] 세션을 연 첫 턴에서 보내기가 실패해도 다음 메시지가 정상 처리된다."""

    def poll(self, text):
        self.clock.now += dt.timedelta(minutes=1)
        self.tg.updates = [{"update_id": self._mid + 100, "message": self.message(text)}]
        self.bot.poll_once()

    def test_first_send_error_then_next_message(self):
        self.make()
        fail_first_sends(self.tg)
        self.poll("안녕")
        self.assertIsNotNone(session_file(self)["last_user_at"])
        self.poll("나 왔어")
        self.assertEqual(self.tg.texts()[-1], "답 2")
        self.assertEqual([e["error"] for e in errors(self) if "update_id" in e], [])
        self.assertEqual(len(session_file(self)["turns"]), 2)

    def open_old_session(self, started_at):
        self.make()
        self.bot.state.update(open=1, next_session=2)
        self.bot._save_state()
        self.bot._save_session({"session": 1, "date": "2026-12-01", "status": "open", "started_at": started_at,
                                "last_user_at": None, "ended_at": None, "end_reason": None, "memo_error": None,
                                "turns": [], "turn_meta": []})

    def test_old_file_uses_started_at(self):
        self.open_old_session(self.clock.now.isoformat(timespec="seconds"))
        self.say("안녕", minutes=5)
        self.assertEqual(self.state()["open"], 1)
        self.assertEqual(len(session_file(self)["turns"]), 1)

    def test_old_file_without_times_is_closed_broken(self):
        self.open_old_session(None)
        self.say("안녕")
        self.assertEqual(session_file(self, 1)["end_reason"], "broken")
        self.assertEqual(self.state()["open"], 2)
        self.assertEqual(self.tg.texts(), ["답 1"])


class BrokenJsonl(LiveCase):
    """[2] 줄 하나가 깨져도 /비용·채팅·정리가 된다. errors.jsonl에는 파일 이름·줄 번호만."""

    HALF = '{"time": "2026-12-01T21:00:00", "status": 200, "request": {"model": "openai/gp'

    def write_half_line(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        good = json.dumps({"time": "2026-12-01T20:00:00", "status": 200, "request": {"model": "openai/gpt-oss-20b"},
                           "response": {"usage": {"prompt_tokens": 1_000_000, "completion_tokens": 0}}})
        path.write_text(good + "\n" + self.HALF, encoding="utf-8")

    def test_cost_chat_and_close(self):
        self.make()
        self.write_half_line(self.bot.run.api_log_path)
        self.say("/비용")
        self.assertIn("$0.0750", self.tg.texts()[-1])
        self.say("안녕")
        self.assertEqual(self.tg.texts()[-1], "답 1")
        self.say("/끝")
        self.assertEqual(self.tg.texts()[-1], "정리했어요 (기억 0줄)")
        bad = [e for e in errors(self) if e.get("error") == "bad_jsonl"]
        self.assertTrue(bad)
        self.assertEqual({(e["file"], e["line"]) for e in bad}, {("api_calls.jsonl", 2)})
        self.assertEqual(sorted(bad[0]), ["error", "file", "line", "ts"])
        self.assertNotIn("openai/gp", (self.data / "errors.jsonl").read_text(encoding="utf-8"))

    def test_trial_log_half_line(self):
        path = Path(self.temp.name) / "logs" / "trial" / "api_calls.jsonl"
        self.write_half_line(path)
        self.trial_logs = [path]
        self.make()
        self.assertAlmostEqual(self.bot.client.spend(), 0.075)

    def test_record_failure_does_not_hide_api_error(self):
        self.groq.fail_chat = True
        self.make()
        with mock.patch.object(GuardedClient, "_record", side_effect=OSError("disk")):
            self.say("안녕")
        self.assertEqual(self.tg.texts(), [live_bot.ERROR_TEXT])

    def test_record_skips_bad_line(self):
        self.make()
        api_log = self.bot.run.api_log_path
        half = self.HALF

        class Writes(FakeGroq):
            def complete(inner, **kwargs):
                api_log.parent.mkdir(parents=True, exist_ok=True)
                with api_log.open("a", encoding="utf-8") as out:
                    out.write(half + "\n")
                raise ApiError("가짜 실패")

        self.make(groq=Writes())
        self.say("안녕")
        self.assertEqual(self.tg.texts(), [live_bot.ERROR_TEXT])
        calls = [json.loads(l) for l in (self.data / "calls.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual(calls[0]["http_attempts"], 0)

    def test_flag_with_broken_raw_log(self):
        self.make()
        log = self.data / "logs" / "2026-12-01.jsonl"
        log.parent.mkdir(parents=True)
        log.write_text('{"ts": "2026-12-01T21:10:00+09:00", "speak', encoding="utf-8")  # 반쯤 쓰인 줄 뒤에 이어 씀
        self.say("안녕")
        jarvis_id = self.tg.sent[-1]["message_id"]
        self.say("/틀림", reply_to=jarvis_id)
        self.assertEqual(self.tg.texts()[-1], live_bot.FLAG_ASK)


class Lock(unittest.TestCase):
    """[3] live/data/bot.lock: 살아 있는 PID면 끝내고, 죽은 PID면 지우고 계속."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "bot.lock"

    def test_live_pid_stops(self):
        self.path.write_text(str(os.getpid()), encoding="utf-8")
        self.assertFalse(live_bot.acquire_lock(self.path))
        self.assertEqual(self.path.read_text(encoding="utf-8"), str(os.getpid()))

    def test_dead_pid_continues(self):
        dead = subprocess.Popen([sys.executable, "-c", "pass"])
        dead.wait()
        self.path.write_text(str(dead.pid), encoding="utf-8")
        self.assertTrue(live_bot.acquire_lock(self.path))
        self.assertEqual(self.path.read_text(encoding="utf-8").strip(), str(os.getpid()))
        live_bot.release_lock(self.path)
        self.assertFalse(self.path.exists())

    def test_no_lock_file(self):
        self.assertTrue(live_bot.acquire_lock(self.path))
        self.assertTrue(self.path.exists())

    def test_main_exits_when_running(self):
        self.path.write_text(str(os.getpid()), encoding="utf-8")
        out = io.StringIO()
        with mock.patch.object(live_bot, "LOCK_PATH", self.path), mock.patch("dotenv.load_dotenv") as dotenv, \
                mock.patch.object(live_bot, "TelegramApi") as api, redirect_stdout(out):
            code = live_bot.main()
        self.assertEqual(code, 1)
        self.assertIn("봇이 이미 켜져 있습니다", out.getvalue())
        dotenv.assert_not_called()
        api.assert_not_called()


class WriteText(unittest.TestCase):
    """[3] config.write_text: 임시 파일 이름이 고유하고, os.replace PermissionError는 0.2초 간격으로 3번 다시."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "state.json"

    def test_unique_temp_name(self):
        seen = []
        real = os.replace

        def spy(src, dst):
            seen.append(Path(src).name)
            real(src, dst)

        with mock.patch("config.os.replace", side_effect=spy):
            config.write_text(self.path, "a")
            config.write_text(self.path, "b")
        self.assertEqual(self.path.read_text(encoding="utf-8"), "b")
        self.assertNotEqual(seen[0], seen[1])
        for name in seen:
            self.assertRegex(name, rf"^\.state\.json\.{os.getpid()}\.[0-9a-f]+\.tmp$")
        self.assertEqual(sorted(p.name for p in self.path.parent.iterdir()), ["state.json"])

    def test_retry_permission_error(self):
        real = os.replace
        tries = []

        def flaky(src, dst):
            tries.append(1)
            if len(tries) <= 3:
                raise PermissionError("locked")
            real(src, dst)

        with mock.patch("config.os.replace", side_effect=flaky), mock.patch("config.time.sleep") as sleep:
            config.write_text(self.path, "ok")
        self.assertEqual(self.path.read_text(encoding="utf-8"), "ok")
        self.assertEqual([c.args for c in sleep.call_args_list], [(0.2,)] * 3)

    def test_gives_up_and_cleans(self):
        with mock.patch("config.os.replace", side_effect=PermissionError("locked")) as rep, \
                mock.patch("config.time.sleep"):
            with self.assertRaises(PermissionError):
                config.write_text(self.path, "x")
        self.assertEqual(rep.call_count, 4)
        self.assertEqual(list(self.path.parent.iterdir()), [])

    def test_write_json_same_bytes(self):
        write_json(self.path, {"가": 1})
        self.assertEqual(self.path.read_bytes(), '{\n  "가": 1\n}\n'.encode("utf-8"))


class SendFailure(LiveCase):
    """[4] 답 보내기 실패: 턴은 남기고(sent=false), 원문은 system/send_failed, 다음 메시지 때 먼저 한 번 보낸다."""

    def test_failed_send_kept_and_resent_once(self):
        self.make()
        fail_first_sends(self.tg)
        self.say("안녕")
        session = session_file(self)
        self.assertEqual(session["turns"], [{"user": "안녕", "assistant": "답 1"}])
        self.assertFalse(session["turn_meta"][0]["sent"])
        self.assertEqual(session["last_user_at"], self.clock.now.isoformat(timespec="seconds"))
        rows = self.logs()
        self.assertEqual([(r["speaker"], r["kind"]) for r in rows], [("hyeokjun", "chat"), ("system", "send_failed")])
        self.say("나 왔어")
        self.assertEqual(self.tg.texts(), ["앞의 답을 보내지 못했어요:\n답 1", "답 2"])
        self.say("또")
        self.assertEqual(self.tg.texts()[-1], "답 3")
        self.assertEqual(len(self.tg.texts()), 3)
        meta = session_file(self)["turn_meta"]
        self.assertEqual([m["sent"] for m in meta], [False, True, True])
        self.assertEqual(meta[0]["resent_message_ids"], [self.tg.sent[0]["message_id"]])
        # 다시 보낸 답도 /틀림 대상이 된다 (원문 speaker=jarvis)
        resent = [r for r in self.logs() if r["kind"] == "resent"]
        self.assertEqual([(r["speaker"], r["session"], r["turn"]) for r in resent], [("jarvis", 1, 1)])

    def test_exception_keeps_log_and_session_in_sync(self):
        self.make()
        with mock.patch.object(live_bot.Bot, "_generate", side_effect=RuntimeError("뜻밖")):
            self.tg.updates = [{"update_id": 1, "message": self.message("안녕")}]
            self.bot.poll_once()
        said = [r for r in self.logs() if r["speaker"] == "hyeokjun" and r["kind"] == "chat"]
        self.assertEqual(len(said), len(session_file(self)["turns"]))
        self.assertEqual(self.state()["offset"], 2)


class MissingOrder(unittest.TestCase):
    """[5] m_evidence_v2가 켜져 있으면 apply_missing은 턴을 먼저 바로잡고 그 턴으로 '같은 근거'를 본다."""

    TURNS = [{"user": "나 새 팀장님이랑 다음 주에 첫 1:1이 있어", "assistant": "준비할까요?"},
             {"user": "1번으로 할게", "assistant": "좋아요."},
             {"user": "요즘 시티팝에 빠졌어", "assistant": "야마시타 타츠로 어때요?"}]

    def op(self, turn):
        return {"op": "add", "kind": "선호", "source": "user_said", "text": "요즘 시티팝에 빠졌다",
                "evidence": {"turn": turn, "quote": "요즘 시티팝에 빠졌어"}}

    def store(self, on):
        s = Store([], 0, "M2", 1, "2027-01-04", self.TURNS)
        s.evidence_v2 = on
        self.assertTrue(s.apply(self.op(3))[0])
        return s

    def test_wrong_turn_same_evidence_dropped(self):
        for turn in (2, 9, "t2"):
            s = self.store(True)
            self.assertEqual(s.apply_missing(self.op(turn))[:2], (False, MISSING_SAME_REASON))
            self.assertEqual(len(s.lines), 1)

    def test_off_is_same(self):
        s = self.store(False)
        self.assertEqual(s.apply_missing(self.op(2))[:2], (False, "근거 문구가 사용자 말에 없음"))
        self.assertEqual(s.apply_missing(self.op(3))[:2], (False, MISSING_SAME_REASON))

    def test_new_evidence_still_applies(self):
        s = self.store(True)
        other = {"op": "add", "kind": "일정", "source": "user_said", "text": "다음 주에 새 팀장님과 첫 1:1이 있다",
                 "evidence": {"turn": 3, "quote": "새 팀장님이랑 다음 주에"}}
        applied, _, _ = s.apply_missing(other)
        self.assertTrue(applied)
        self.assertEqual((s.lines[-1]["evidence"]["turn"], s.match), (1, "moved:3→1"))


class EmptyAndTyping(LiveCase):
    """[6] 빈 세션은 메모 AI를 부르지 않고 닫는다. typing join 제한, 콜백 parts[1], errors.jsonl 잠금."""

    def test_empty_session_no_memo_and_memory_kept(self):
        self.groq = FakeGroq(memo=base.Commands.MEMO)
        self.make()
        self.say("나 망원동 살아")
        self.say("/끝")
        self.assertEqual(self.state()["done_upto"], 1)
        memo_calls = len(self.groq.tags("memo"))
        self.bot.state.update(open=2, next_session=3)
        self.bot._save_state()
        self.bot._save_session({"session": 2, "date": "2026-12-01", "status": "open", "started_at": None,
                                "last_user_at": None, "ended_at": None, "end_reason": None, "memo_error": None,
                                "turns": [], "turn_meta": []})
        self.bot.close_session("command")
        self.assertEqual(len(self.groq.tags("memo")), memo_calls)
        session = session_file(self, 2)
        self.assertEqual((session["status"], session["end_reason"]), ("done", "command"))
        self.assertTrue(session.get("empty"))
        self.assertEqual(self.state()["done_upto"], 2)
        # 기억은 앞 세션 그대로 이어진다
        self.say("안녕", minutes=60)
        self.assertTrue(self.groq.calls[-1]["messages"][0]["content"].endswith("- (12월 1일) 망원동에 산다"))
        self.say("/기억")
        self.assertIn("지금 기억 1줄 (세션 2까지 정리)", self.tg.texts()[-1])

    def test_pending_empty_session(self):
        self.make()
        self.bot.state.update(pending=[1], next_session=2)
        self.bot._save_state()
        self.bot._save_session({"session": 1, "date": "2026-12-01", "status": "pending", "started_at": None,
                                "last_user_at": None, "ended_at": None, "end_reason": "broken", "memo_error": None,
                                "turns": [], "turn_meta": []})
        self.bot.startup()
        self.assertEqual(self.groq.calls, [])
        self.assertEqual((self.state()["pending"], self.state()["done_upto"]), ([], 1))

    def test_typing_join_has_timeout(self):
        release = threading.Event()
        started = threading.Event()

        def stuck():
            if started.is_set():
                release.wait(10)
            started.set()

        typing = live_bot.Typing(stuck, interval=0.01, join_timeout=0.2)
        begin = time.monotonic()
        with typing:
            time.sleep(0.1)
        self.assertLess(time.monotonic() - begin, 2)
        release.set()
        import inspect
        self.assertEqual(inspect.signature(live_bot.Typing).parameters["join_timeout"].default, 5)

    def test_chat_action_timeout_10(self):
        response = mock.Mock()
        response.json.return_value = {"ok": True, "result": True}
        with mock.patch("live.telegram.requests.post", return_value=response) as post:
            TelegramApi("x").send_chat_action(1)
        self.assertEqual(post.call_args.kwargs["timeout"], 10)

    def test_callback_non_digit_target(self):
        self.make()
        self.bot.handle_callback({"id": "q", "data": "f:abc:0", "message": {"message_id": 5, "chat": {"id": CHAT}}})
        self.assertEqual(self.tg.answered, [("q", "")])
        self.assertEqual(self.tg.sent, [])

    def test_error_writes_use_one_lock(self):
        self.make()
        self.assertIsInstance(self.bot._errors_lock, type(threading.Lock()))
        entered = []

        class Spy:
            def __enter__(inner):
                entered.append(1)

            def __exit__(inner, *exc):
                return False

        self.bot._errors_lock = Spy()
        self.bot._typing_error(TelegramError("x"))
        self.bot._error({"error": "y"})
        self.assertEqual(len(entered), 2)


class Sensitive(LiveCase):
    """[7] 카드·주민·계좌 번호처럼 보이면 Groq로 보내지 않고, 원문·세션에 글을 남기지 않는다."""

    YES = ["내 카드 4111 1111 1111 1111 이야", "4111-1111-1111-1111", "카드번호 5555555555554444",
           "주민번호 900101-1234567", "계좌 1234567890123 으로 보내줘", "3333012345678"]
    NO = ["내 번호 010-1234-5678", "01012345678로 전화해", "02-123-4567", "0212345678", "031-123-4567",
          "2026-11-30", "20261130에 보자", "202611301230", "1,000,000원", "10000000000원", "$1000000000000",
          "4111 1111 1111 1112", "123456-123456", "오늘 3시"]

    def test_patterns(self):
        from live.sensitive import looks_sensitive
        for text in self.YES:
            self.assertTrue(looks_sensitive(text), text)
        for text in self.NO:
            self.assertFalse(looks_sensitive(text), text)

    def test_bot_does_not_send_or_store(self):
        self.make()
        self.say("안녕")
        self.say("내 카드 4111111111111111 이야")
        self.assertEqual(self.tg.texts()[-1],
                         "카드·주민·계좌 번호처럼 보여서 보내지 않았어요. 필요하면 숫자를 빼고 다시 말씀해 주세요")
        self.assertEqual(len(self.groq.tags("chat")), 1)
        raw = "".join(p.read_text(encoding="utf-8") for p in (self.data / "logs").glob("*.jsonl"))
        self.assertNotIn("4111", raw)
        self.assertIn("[민감정보로 보여 저장 안 함]", raw)
        self.assertEqual(session_file(self)["turns"], [{"user": "안녕", "assistant": "답 1"}])
        self.say("/끝")
        for call in self.groq.calls:
            self.assertNotIn("4111", json.dumps(call["messages"], ensure_ascii=False))

    def test_first_message_sensitive_opens_no_session(self):
        self.make()
        self.say("주민번호 900101-1234567")
        self.assertIsNone(self.bot.state["open"])
        self.assertFalse((self.data / "sessions").exists())
        self.assertEqual(self.groq.calls, [])


if __name__ == "__main__":
    unittest.main()
