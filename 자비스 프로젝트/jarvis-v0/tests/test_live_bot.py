"""1-2 텔레그램 봇 (live/). Groq·텔레그램 호출 없음: 가짜 GroqClient·가짜 텔레그램으로 확인한다.

① 세션 나누기 ② 허용·등록 모드 ③ 명령어 ④ 비용 지킴이 ⑤ 같은 기억 코드 (1-1 시험 경로와 글자 하나까지)
⑥ 지시문 ⑦ 4096자 나누기·글자가 아닌 메시지 ⑧ live/data/가 git에 안 잡힘. 그리고 M2c 설정 대조.
"""
import datetime as dt
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from dataclasses import asdict, replace
from pathlib import Path
from unittest import mock

CODE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(CODE))

from config import Run, read_json, write_json  # noqa: E402
from groq_client import ApiError, Completion  # noqa: E402
from live import bot as live_bot  # noqa: E402
from live.bot import Bot, korean_time, load_prompt, system_text  # noqa: E402
from live.costs import SpendMeter, call_kind  # noqa: E402
from live.settings import BOT_EXTRA, KST, LIVE_DIR, M2C, MEMORY_SETTINGS, PROMPT_PATH, LiveSettings  # noqa: E402
from live.telegram import split_text, utf16_len  # noqa: E402
from memory_m import StructuredMemory  # noqa: E402

CHAT = 777
OTHER = 999
DOC = Path(r"C:/[나의 뇌구조] obsidian/나의 뇌구조/01-PROJECTS/사업/자비스 프로젝트/1단계/1-2 대화 지시문 v1.md")
DOC_V2 = DOC.with_name("1-2 대화 지시문 v2.md")
PROMPT_V2 = LIVE_DIR / "prompt_v2.txt"
PROMPT_V3 = LIVE_DIR / "prompt_v3.txt"  # 2026-12-02부터 기본


def doc_block(path):
    section = path.read_text(encoding="utf-8").split("## 1. 지시문 본문", 1)[1]
    return re.search(r"\n```\n(.*?)\n```", section, re.S).group(1)


EMPTY_OPS = '{"ops": []}'


def completion(content: str) -> Completion:
    return Completion(content=content, reasoning="", finish_reason="stop", prompt_tokens=10, completion_tokens=5,
                      reasoning_tokens=None)


class FakeGroq:
    """GroqClient.complete 자리. chat은 replies를 차례로, memo는 memo[종류]를 돌려준다."""

    def __init__(self, replies=None, memo=None, fail_memo=False, fail_chat=False):
        self.calls = []
        self.replies = list(replies or [])
        self.memo = memo or {}
        self.fail_memo = fail_memo
        self.fail_chat = fail_chat

    def complete(self, **kwargs):
        self.calls.append(kwargs)
        tag = kwargs["tag"]
        if tag.startswith("chat"):
            if self.fail_chat:
                raise ApiError("가짜 대화 실패")
            return completion(self.replies.pop(0) if self.replies else f"답 {len(self.calls)}")
        if self.fail_memo:
            raise ApiError("가짜 메모 실패")
        return completion(self.memo.get(call_kind(tag), EMPTY_OPS))

    def tags(self, prefix=""):
        return [c["tag"] for c in self.calls if c["tag"].startswith(prefix)]


class FakeTelegram:
    def __init__(self):
        self.sent = []  # (chat_id, text, kwargs)
        self.actions = []
        self.answered = []
        self.removed = []
        self.updates = []
        self._next = 1000

    def send_message(self, chat_id, text, **kwargs):
        self._next += 1
        self.sent.append({"chat_id": chat_id, "text": text, "message_id": self._next, **kwargs})
        return {"message_id": self._next}

    def send_chat_action(self, chat_id, action="typing"):
        self.actions.append((chat_id, action))

    def answer_callback_query(self, callback_query_id, text=""):
        self.answered.append((callback_query_id, text))

    def remove_buttons(self, chat_id, message_id):
        self.removed.append(message_id)

    def get_updates(self, offset):
        updates, self.updates = self.updates, []
        return updates

    def texts(self):
        return [s["text"] for s in self.sent]


class Clock:
    def __init__(self, start):
        self.now = start

    def __call__(self):
        return self.now


START = dt.datetime(2026, 12, 1, 21, 12, tzinfo=KST)


class LiveCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.data = Path(self.temp.name) / "data"
        self.trial_logs = []  # 1-1 시험 기록 자리 (시험마다 가짜로)
        self.clock = Clock(START)
        self.groq = FakeGroq()
        self.tg = FakeTelegram()
        self._mid = 0
        quiet = mock.patch("sys.stdout", new_callable=io.StringIO)
        self.out = quiet.start()
        self.addCleanup(quiet.stop)

    def make(self, chat_id=CHAT, settings=None, groq=None):
        self.bot = Bot(self.tg, chat_id, settings or LiveSettings(), self.data, inner_client=groq or self.groq,
                       clock=self.clock, trial_logs=lambda: self.trial_logs)
        return self.bot

    def message(self, text=None, chat=CHAT, at=None, reply_to=None, **extra):
        self._mid += 1
        at = at or self.clock.now
        msg = {"message_id": self._mid, "date": int(at.timestamp()), "chat": {"id": chat}, **extra}
        if text is not None:
            msg["text"] = text
        if reply_to is not None:
            msg["reply_to_message"] = {"message_id": reply_to}
        return msg

    def say(self, text, minutes=1, **kwargs):
        self.clock.now += dt.timedelta(minutes=minutes)
        msg = self.message(text, **kwargs)
        self.bot.handle_message(msg)
        return msg

    def logs(self):
        rows = []
        for path in sorted((self.data / "logs").glob("*.jsonl")):
            rows += [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines()]
        return rows

    def state(self):
        return read_json(self.data / "state.json")


class Sessions(LiveCase):
    """① 세션 나누기: 30분 조용 / 20개 / /끝 / 종료에서 정리가 한 번만. 재시작 뒤 번호 이어짐. 실패 → 정리 대기 → 다음 시작."""

    def test_idle_30_minutes_closes_once(self):
        self.make()
        self.say("안녕")
        self.say("오늘 좀 피곤하네")
        self.clock.now += dt.timedelta(minutes=29)
        self.bot.tick()
        self.assertEqual(self.groq.tags("memo"), [])
        self.clock.now += dt.timedelta(minutes=1)
        self.bot.tick()
        self.bot.tick()
        self.assertEqual(self.groq.tags("memo M2 s01"), ["memo M2 s01", "memo M2 s01 missing"])  # 고르는 턴 후보 없음
        self.assertEqual(self.state()["done_upto"], 1)
        self.assertEqual(read_json(self.data / "sessions" / "session_001.json")["end_reason"], "idle")

    def test_next_message_after_30_minutes_starts_new_session(self):
        self.make()
        self.say("안녕")
        self.say("나 왔어", minutes=31)  # tick 없이 메시지 시각만으로
        self.assertEqual(self.groq.tags("memo M2 s01"), ["memo M2 s01", "memo M2 s01 missing"])
        self.assertEqual(self.state()["open"], 2)
        self.assertEqual([r["session"] for r in self.logs() if r["speaker"] == "hyeokjun"], [1, 2])

    def test_count_limit_closes_once(self):
        self.make(settings=LiveSettings(max_user_messages=3))
        for text in ("하나", "둘", "셋"):
            self.say(text)
        self.assertEqual(len(self.groq.tags("memo M2 s01")), 2)
        self.assertIsNone(self.state()["open"])
        self.say("넷")
        self.assertEqual(self.state()["open"], 2)
        self.assertEqual(len(self.groq.tags("memo M2 s01")), 2)
        self.assertEqual(read_json(self.data / "sessions" / "session_001.json")["end_reason"], "count")

    def test_default_numbers(self):
        self.assertEqual((LiveSettings().idle_minutes, LiveSettings().max_user_messages), (30, 20))

    def test_end_command_closes_once(self):
        self.make()
        self.say("안녕")
        self.say("/끝")
        self.say("/끝")
        self.assertEqual(len(self.groq.tags("memo M2 s01")), 2)
        self.assertEqual(self.tg.texts()[-2:], ["정리했어요 (기억 0줄)", "정리할 대화가 없어요 (기억 0줄)"])

    def test_shutdown_closes_once_and_restart_continues_numbers(self):
        self.make()
        self.say("안녕")
        self.bot.shutdown()
        self.bot.shutdown()
        self.assertEqual(len(self.groq.tags("memo M2 s01")), 2)
        self.assertEqual(read_json(self.data / "sessions" / "session_001.json")["end_reason"], "shutdown")
        self.make()  # 재시작
        self.bot.startup()
        self.say("다시 왔어")
        self.assertEqual(self.state()["open"], 2)
        self.bot.shutdown()
        self.assertEqual(self.groq.tags("memo M2 s02"), ["memo M2 s02", "memo M2 s02 missing"])

    def test_failed_memo_waits_and_runs_at_next_start(self):
        broken = FakeGroq(fail_memo=True)
        self.make(groq=broken)
        self.say("안녕")
        self.say("/끝")
        self.assertEqual(self.state()["pending"], [1])
        self.assertIn("정리 대기", self.tg.texts()[-1])
        self.say("그래도 대화는 돼?")  # 대화는 계속 받는다
        self.assertEqual(self.tg.texts()[-1], "답 3")
        self.assertEqual(self.state()["open"], 2)
        self.bot.shutdown()  # 세션 2도 대기 (앞 세션 1이 먼저여야 한다)
        self.assertEqual(self.state()["pending"], [1, 2])
        self.assertFalse((self.data / "memory" / "m_history" / "session_01.json").exists())
        fixed = FakeGroq()
        self.make(groq=fixed)
        self.bot.startup()
        self.assertEqual(self.state()["pending"], [])
        self.assertEqual(self.state()["done_upto"], 2)
        self.assertEqual(fixed.tags("memo"), ["memo M2 s01", "memo M2 s01 missing", "memo M2 s02",
                                              "memo M2 s02 missing"])
        self.make(groq=fixed)
        self.bot.startup()  # 또 켜도 다시 정리하지 않는다
        self.assertEqual(len(fixed.tags("memo")), 4)


class Allow(LiveCase):
    """② 허용: 다른 chat은 답 없음·LLM 0·rejected.jsonl에 내용 없이. 등록 모드."""

    def test_other_chat_is_rejected_without_content(self):
        self.make()
        self.say("내 비밀 이야기", chat=OTHER)
        self.bot.handle_callback({"id": "q", "data": "f:1:0", "message": {"message_id": 5, "chat": {"id": OTHER}}})
        self.assertEqual(self.tg.sent, [])
        self.assertEqual(self.groq.calls, [])
        rows = [json.loads(l) for l in (self.data / "rejected.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual([sorted(r) for r in rows], [["chars", "chat_id", "kind", "ts"]] * 2)
        self.assertEqual((rows[0]["chat_id"], rows[0]["chars"]), (OTHER, len("내 비밀 이야기")))
        self.assertNotIn("비밀", (self.data / "rejected.jsonl").read_text(encoding="utf-8"))
        self.assertFalse((self.data / "logs").exists())

    def test_registration_mode(self):
        self.make(chat_id=None)
        self.assertIsNone(self.bot.client)
        self.say("안녕", chat=4242)
        self.say("또 안녕", chat=4242)
        self.assertEqual([(s["chat_id"], s["text"]) for s in self.tg.sent], [(4242, "등록 대기 중입니다")] * 2)
        self.assertEqual(self.out.getvalue().count("chat_id = 4242"), 1)
        self.assertEqual(self.groq.calls, [])
        self.assertFalse((self.data / "logs").exists())


class Commands(LiveCase):
    """③ 명령어. 명령어가 대화 턴·메모 AI 입력에 안 들어간다."""

    MEMO = {"memo_main": json.dumps({"ops": [
        {"op": "add", "kind": "프로필", "source": "user_said", "text": "망원동에 산다",
         "evidence": {"turn": 1, "quote": "나 망원동 살아"}}]}, ensure_ascii=False)}

    def test_memory_cost_unknown_and_not_in_turns(self):
        self.groq = FakeGroq(memo=self.MEMO)
        self.make()
        self.say("나 망원동 살아")
        self.say("/기억")
        self.say("/비용")
        self.say("/아무거나")
        self.say("/끝")
        texts = self.tg.texts()
        self.assertEqual(texts[1], "지금 기억 0줄 (세션 0까지 정리)\n아직 기억이 없어요")
        self.assertIn("한도 $20, 지킴이 기준 $18", texts[2])
        self.assertTrue(texts[2].endswith("로컬 기록 추정, 정확한 값은 Groq 콘솔"))
        self.assertEqual(texts[3], "모르는 명령이에요")
        self.assertEqual(texts[4], "정리했어요 (기억 1줄)")
        self.say("/기억")
        self.assertEqual(self.tg.texts()[-1], "지금 기억 1줄 (세션 1까지 정리)\nm001. (12월 1일) [프로필] 망원동에 산다")
        session = read_json(self.data / "sessions" / "session_001.json")
        self.assertEqual([t["user"] for t in session["turns"]], ["나 망원동 살아"])
        memo_request = self.groq.calls[1]["messages"][1]["content"]
        self.assertIn("[t1 사용자] 나 망원동 살아", memo_request)
        self.assertNotIn("[t2", memo_request)
        self.assertNotIn("/기억", memo_request)
        self.assertNotIn("모르는 명령", memo_request)
        commands = [r for r in self.logs() if r["kind"] == "command"]
        self.assertEqual({r["turn"] for r in commands}, {None})

    def test_command_not_in_chat_history(self):
        self.make()
        self.say("안녕")
        self.say("/비용")
        self.say("뭐 해?")
        history = self.groq.calls[-1]["messages"]
        self.assertEqual([m["role"] for m in history], ["system", "user", "assistant", "user"])
        self.assertNotIn("/비용", json.dumps(history, ensure_ascii=False))

    def test_flag_flow(self):
        self.make()
        self.say("나 어제 뭐 샀지?")
        jarvis_id = self.tg.sent[-1]["message_id"]
        self.say("/틀림")
        self.assertEqual(self.tg.texts()[-1], "틀린 자비스 메시지에 답장으로 /틀림을 보내 주세요")
        self.say("/틀림", reply_to=self.tg.sent[-1]["message_id"])  # 자비스 메시지가 아닌 것에 답장
        self.assertEqual(self.tg.texts()[-1], "틀린 자비스 메시지에 답장으로 /틀림을 보내 주세요")
        self.say("/틀림", reply_to=jarvis_id)
        ask = self.tg.sent[-1]
        buttons = [row[0] for row in ask["reply_markup"]["inline_keyboard"]]
        self.assertEqual([b["text"] for b in buttons], ["자비스 추천", "없던 일", "옛날 것", "까먹음", "기타"])
        self.bot.handle_callback({"id": "q1", "data": buttons[1]["callback_data"],
                                  "message": {"message_id": ask["message_id"], "chat": {"id": CHAT}}})
        self.assertEqual(self.tg.texts()[-1], "표시했어요. 설명을 덧붙이려면 이 메시지에 답장해 주세요")
        self.assertEqual(self.tg.removed, [ask["message_id"]])
        self.bot.handle_callback({"id": "q2", "data": buttons[0]["callback_data"],
                                  "message": {"message_id": ask["message_id"], "chat": {"id": CHAT}}})
        self.assertEqual(self.tg.answered[-1], ("q2", "이미 표시했어요"))
        flags = [r for r in self.logs() if r["kind"] == "flag" and r["speaker"] == "hyeokjun"]
        self.assertEqual(len(flags), 1)
        self.assertEqual(flags[0]["flag"], {"target_message_id": jarvis_id, "target_session": 1, "target_turn": 1,
                                            "type": "없던 일", "snapshot_then": 0, "snapshot_now": 0})
        self.say("어제는 아무것도 안 샀어", reply_to=self.tg.sent[-1]["message_id"])
        note = [r for r in self.logs() if r["kind"] == "note" and r["speaker"] == "hyeokjun"][0]
        self.assertEqual((note["text"], note["flag_target_message_id"]), ("어제는 아무것도 안 샀어", jarvis_id))
        session = read_json(self.data / "sessions" / "session_001.json")
        self.assertEqual(len(session["turns"]), 1)  # 명령·표시·설명은 대화 턴이 아니다
        self.assertEqual(len(self.groq.tags("chat")), 1)


class Budget(LiveCase):
    """④ 비용 지킴이: $18 넘는 가짜 기록 → Groq 0번, 안내 답, 원문 기록, 정리 대기."""

    def write_trial_log(self, prompt_tokens, time="2026-12-01T10:00:00"):
        path = Path(self.temp.name) / "logs" / "trial" / "api_calls.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as out:
            out.write(json.dumps({"time": time, "request": {"model": "openai/gpt-oss-20b"},
                                  "response": {"usage": {"prompt_tokens": prompt_tokens, "completion_tokens": 0}}})
                      + "\n")
        self.trial_logs = [path]

    def test_over_guard_no_groq(self):
        self.write_trial_log(250_000_000)  # 250M × $0.075/M = $18.75
        self.make()
        self.say("오늘 저녁 뭐 먹지")
        self.assertEqual(self.tg.texts(), ["이번 달 한도에 거의 다 왔어요. 대화는 기록만 해 둘게요"])
        self.say("/끝")
        self.assertEqual(self.groq.calls, [])
        self.assertEqual(self.tg.actions, [])
        self.assertEqual(self.state()["pending"], [1])
        self.assertEqual([r["text"] for r in self.logs() if r["speaker"] == "hyeokjun" and r["kind"] == "chat"],
                         ["오늘 저녁 뭐 먹지"])
        self.say("/비용")
        self.assertIn("$18.7500", self.tg.texts()[-1])

    def test_month_and_live_log_are_added(self):
        self.write_trial_log(100_000_000)  # $7.5 이번 달
        self.write_trial_log(100_000_000, time="2026-11-30T23:00:00")  # 지난달은 빼다
        self.make()
        live_log = self.bot.run.api_log_path
        live_log.parent.mkdir(parents=True, exist_ok=True)
        live_log.write_text(json.dumps({"time": "2026-12-01T20:00:00", "request": {"model": "openai/gpt-oss-20b"},
                                        "response": {"usage": {"prompt_tokens": 0, "completion_tokens": 1_000_000}}})
                            + "\n", encoding="utf-8")
        self.assertAlmostEqual(self.bot.client.spend(), 7.8)
        self.assertFalse(self.bot.client.over_budget())
        self.say("안녕")
        self.assertEqual(len(self.groq.tags("chat")), 1)


class SameMemoryCode(LiveCase):
    """⑤ 대본 v4 세션 1을 봇 경로로 넣은 메모 AI 요청 글 3개와 적용 결과·스냅숏이 1-1 시험 코드(M2c)와 같다."""

    def test_bot_path_matches_trial_path(self):
        script = read_json(CODE / "data" / "scripts_v4" / "session_01.json")
        replies = [t["assistant"] for t in read_json(
            CODE / "results" / "v4-m2c-r1" / "conversations" / "A" / "session_01.json")["turns"]]
        memo = {}
        for raw in (CODE / "logs" / "v4-m2c-r1" / "api_calls.jsonl").read_text(encoding="utf-8").splitlines():
            record = json.loads(raw)
            if record["tag"].startswith("memo M2 s01") and record["status"] == 200:
                memo[call_kind(record["tag"])] = record["response"]["choices"][0]["message"]["content"]
        self.assertEqual(sorted(memo), ["memo_main", "memo_missing", "memo_pick"])
        turns = [{"user": u, "assistant": a} for u, a in zip(script["user_turns"], replies)]

        # 봇 경로: 텔레그램 메시지 8개 → /끝
        self.clock.now = dt.datetime(2027, 1, 4, 20, 0, tzinfo=KST)
        bot_groq = FakeGroq(replies=replies, memo=memo)
        self.make(groq=bot_groq)
        for text in script["user_turns"]:
            self.say(text)
        self.say("/끝")
        bot_memo = [c for c in bot_groq.calls if c["tag"].startswith("memo")]

        # 1-1 시험 경로: 같은 턴을 M2c 설정 실행으로
        root = Path(self.temp.name) / "trial_root"
        with mock.patch.dict(os.environ, {"JARVIS_DATA_ROOT": str(root)}):
            run = Run.open("same", {**M2C, **BOT_EXTRA, "script_version": "v4", "testset_version": "v7"})
            trial_groq = FakeGroq(memo=memo)
            StructuredMemory(run, trial_groq).end_session(1, script["date"], turns)

        self.assertEqual([c["tag"] for c in bot_memo], ["memo M2 s01", "memo M2 s01 pick", "memo M2 s01 missing"])
        self.assertEqual([c["tag"] for c in trial_groq.calls], [c["tag"] for c in bot_memo])
        sizes = []
        for mine, theirs in zip(bot_memo, trial_groq.calls):
            self.assertEqual(mine["messages"], theirs["messages"])
            defaults = {"json_mode": False, "reasoning_format": None}  # 봇 쪽은 기본값을 드러내 놓고 넘긴다
            self.assertEqual({k: v for k, v in mine.items() if k != "messages"},
                             {**defaults, **{k: v for k, v in theirs.items() if k != "messages"}})
            sizes.append(sum(len(m["content"]) for m in mine["messages"]))
        print(f"⑤ 요청 글 글자 수 (system+user): main {sizes[0]}, pick {sizes[1]}, missing {sizes[2]}",
              file=sys.__stdout__)

        bot_snap = read_json(self.data / "memory" / "m_history" / "session_01.json")
        trial_snap = read_json(run.memory_dir / "m_history" / "session_01.json")
        self.assertEqual(bot_snap, trial_snap)
        self.assertEqual(read_json(self.data / "memory" / "m_store.json"), read_json(run.memory_dir / "m_store.json"))

        def ops(path):
            return [{k: v for k, v in json.loads(l).items() if k != "time"}
                    for l in path.read_text(encoding="utf-8").splitlines()]

        self.assertEqual(ops(self.data / "memory" / "m_ops.jsonl"), ops(run.logs_dir / "m_ops.jsonl"))
        self.assertGreater(len(bot_snap["lines"]), 0)
        # 실제 M2c 실행 결과와도 같다 (같은 메모 AI 응답이므로)
        real = read_json(CODE / "memory" / "v4-m2c-r1" / "m_history" / "session_01.json")
        self.assertEqual(bot_snap["lines"], real["lines"])


class Prompt(LiveCase):
    """⑥ 지시문: 문서 1절 코드 블록과 같고, 날짜·시각·기억 자리만 채운다."""

    def test_prompt_file_is_doc_block(self):
        if not DOC.exists():
            self.skipTest("옵시디언 문서 없음")
        section = DOC.read_text(encoding="utf-8").split("## 1. 지시문 본문", 1)[1]
        block = re.search(r"\n```\n(.*?)\n```", section, re.S).group(1)
        self.assertEqual(PROMPT_PATH.read_text(encoding="utf-8"), block)

    def test_slots_only(self):
        template = load_prompt()
        when = dt.datetime(2026, 12, 1, 21, 12, tzinfo=KST)
        filled = system_text(template, when, "사용자에 대한 기억 (지금 기준):\n[프로필]\n- 망원동에 산다")
        self.assertEqual(filled, template.replace("{2026년 12월 1일 월요일}", "2026년 12월 1일 화요일")
                         .replace("{오후 9시 12분}", "오후 9시 12분")
                         .replace("{기억}", "사용자에 대한 기억 (지금 기준):\n[프로필]\n- 망원동에 산다"))
        head = template.split("{2026년 12월 1일 월요일}")[0]
        self.assertTrue(filled.startswith(head))
        self.assertIn("오늘은 2026년 12월 1일 화요일, 지금은 오후 9시 12분이다.", filled)

    def test_empty_memory_drops_slot_and_blank_line(self):
        template = load_prompt()
        filled = system_text(template, START, "")
        self.assertNotIn("{", filled)
        self.assertTrue(filled.endswith("날씨, 뉴스, 가격 같은 실시간 정보는 모른다고 말한다."))
        self.assertEqual(filled + "\n\n{기억}", template.replace("{2026년 12월 1일 월요일}", "2026년 12월 1일 화요일")
                         .replace("{오후 9시 12분}", "오후 9시 12분"))

    def test_prompt_v2_file_is_doc_block_and_v1_kept(self):
        if not DOC_V2.exists():
            self.skipTest("옵시디언 문서 없음")
        self.assertEqual(PROMPT_V2.read_text(encoding="utf-8"), doc_block(DOC_V2))
        self.assertTrue(PROMPT_PATH.exists())  # prompt_v1.txt는 지우지 않는다
        load_prompt(PROMPT_V2)  # 자리 세 곳이 한 번씩 있다

    def test_setting_picks_prompt_file(self):
        self.assertEqual(LiveSettings().prompt_file, "prompt_v3.txt")  # 2026-12-02 v2 → v3
        for name, path in (("prompt_v3.txt", PROMPT_V3), ("prompt_v2.txt", PROMPT_V2), ("prompt_v1.txt", PROMPT_PATH)):
            self.groq = FakeGroq()
            self.make(settings=LiveSettings(prompt_file=name))
            self.say("안녕")
            self.assertEqual(self.groq.calls[-1]["messages"][0]["content"],
                             system_text(load_prompt(path), self.clock.now, ""))
            self.assertEqual(self.bot.prompt_name, path.stem)

    def test_korean_time(self):
        cases = {(21, 12): "오후 9시 12분", (0, 5): "오전 12시 5분", (12, 0): "오후 12시 0분", (9, 30): "오전 9시 30분"}
        for (hour, minute), want in cases.items():
            self.assertEqual(korean_time(dt.datetime(2026, 12, 1, hour, minute, tzinfo=KST)), want)

    def test_chat_call_uses_prompt_memory_and_settings(self):
        self.groq = FakeGroq(memo=Commands.MEMO)
        self.make()
        self.say("나 망원동 살아")
        first = self.groq.calls[0]
        self.assertEqual(first["messages"][0]["content"], system_text(load_prompt(PROMPT_V3), self.clock.now, ""))
        self.assertEqual((first["model"], first["temperature"], first["reasoning_effort"], first["max_tokens"]),
                         ("openai/gpt-oss-20b", 0.3, "medium", 2048))  # 대화 답만 medium (2026-12-02)
        self.assertEqual(self.tg.actions, [(CHAT, "typing")])
        self.say("/끝")
        self.say("안녕", minutes=60)
        system = self.groq.calls[-1]["messages"][0]["content"]
        self.assertTrue(system.endswith("사용자에 대한 기억 (지금 기준):\n[프로필]\n- (12월 1일) 망원동에 산다"))
        self.assertIn("지금은 오후 10시 14분이다.", system)


class SplitAndNonText(LiveCase):
    """⑦ 4096자 나누기, 글자가 아닌 메시지."""

    def test_split(self):
        text = ("가나다라마바사 " * 700).strip()  # 5599자
        parts = split_text(text)
        self.assertGreater(len(parts), 1)
        self.assertTrue(all(utf16_len(p) <= 4096 for p in parts))
        self.assertEqual("".join(parts), text)
        no_space = "가" * 9000
        self.assertEqual([len(p) for p in split_text(no_space)], [4096, 4096, 808])
        emoji = "😀" * 3000  # UTF-16으로 6000
        self.assertTrue(all(utf16_len(p) <= 4096 for p in split_text(emoji)))
        self.assertEqual(split_text("짧은 답"), ["짧은 답"])
        lines = "\n".join(["줄" * 100] * 50)
        self.assertEqual("\n".join(split_text(lines)), lines)

    def test_long_reply_sent_in_parts(self):
        self.groq = FakeGroq(replies=["가" * 5000])
        self.make()
        self.say("길게 말해줘")
        self.assertEqual([len(t) for t in self.tg.texts()], [4096, 904])
        jarvis = [r for r in self.logs() if r["speaker"] == "jarvis"][0]
        self.assertEqual(jarvis["tg_message_ids"], [s["message_id"] for s in self.tg.sent])
        self.assertEqual(jarvis["text"], "가" * 5000)

    def test_non_text(self):
        self.make()
        self.say(None, photo=[{"file_id": "x"}])
        self.assertEqual(self.tg.texts(), ["지금은 글자만 읽을 수 있어요"])
        row = self.logs()[0]
        self.assertEqual((row["kind"], row["text"], row["content_type"], row["speaker"]),
                         ("non_text", "", "photo", "hyeokjun"))
        self.assertEqual(self.groq.calls, [])
        self.assertIsNone(self.bot.state["open"])  # 세션을 열지 않는다 (대화 턴 아님)


class RawLogsAndCalls(LiveCase):
    """원문 저장 형식 (설계 3-6), calls.jsonl, daily.jsonl."""

    def test_log_fields(self):
        self.make()
        self.say("안녕", minutes=0)
        rows = self.logs()
        self.assertEqual([(r["speaker"], r["session"], r["turn"], r["kind"]) for r in rows],
                         [("hyeokjun", 1, 1, "chat"), ("jarvis", 1, 1, "chat")])
        self.assertEqual(rows[0]["ts"], "2026-12-01T21:12:00+09:00")
        self.assertEqual(sorted(rows[0]), ["kind", "reply_to_message_id", "session", "speaker", "text", "tg_message_id",
                                           "ts", "turn"])
        self.assertEqual(rows[1]["reply_to_message_id"], rows[0]["tg_message_id"])
        self.assertTrue((self.data / "logs" / "2026-12-01.jsonl").exists())

    def test_calls_jsonl_and_daily(self):
        self.make()
        api_log = self.bot.run.api_log_path

        class Logging(FakeGroq):
            def complete(inner, **kwargs):
                api_log.parent.mkdir(parents=True, exist_ok=True)
                with api_log.open("a", encoding="utf-8") as out:
                    out.write(json.dumps({"time": "2026-12-01T21:00:00", "status": 200,
                                          "request": {"model": kwargs["model"]},
                                          "response": {"usage": {"prompt_tokens": 1000, "completion_tokens": 100}}})
                              + "\n")
                return FakeGroq.complete(inner, **kwargs)

        self.make(groq=Logging())
        self.bot.startup()
        self.say("안녕")
        self.say("/끝")
        calls = [json.loads(l) for l in (self.data / "calls.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual([c["tag"] for c in calls], ["chat", "memo_main", "memo_missing"])
        self.assertEqual((calls[0]["prompt_tokens"], calls[0]["completion_tokens"], calls[0]["snapshot"]),
                         (1000, 100, 0))
        self.assertEqual([c["prompt"] for c in calls], ["prompt_v3", None, None])  # 메모 호출은 대화 지시문을 안 씀
        self.assertAlmostEqual(calls[0]["cost"], (1000 * 0.075 + 100 * 0.30) / 1e6)
        daily = [json.loads(l) for l in (self.data / "daily.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual([d["date"] for d in daily], ["2026-12-01"])
        self.clock.now += dt.timedelta(days=1)
        self.say("다음 날")
        self.say("/끝")
        daily = [json.loads(l) for l in (self.data / "daily.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual([d["date"] for d in daily], ["2026-12-01", "2026-12-02"])

    def test_call_kind(self):
        self.assertEqual([call_kind(t) for t in ("chat live s01 t3", "memo M2 s01", "memo M2 s01 try2",
                                                 "memo M2 s01 pick", "memo M2 s01 pick try3", "memo M2 s01 missing")],
                         ["chat", "memo_main", "memo_main", "memo_pick", "memo_pick", "memo_missing"])


class Backup(LiveCase):
    def test_backup_once_a_day(self):
        target = Path(self.temp.name) / "backup"
        self.make(settings=LiveSettings(backup_dir=str(target)))
        self.bot.startup()
        self.say("안녕")
        self.say("/끝")
        self.assertTrue((target / "2026-12-01" / "state.json").exists())
        self.assertFalse((target / "2026-12-01" / "sessions").exists())  # 켤 때 한 번만, 같은 날 정리 때는 안 함
        self.clock.now += dt.timedelta(days=1)
        self.say("다음 날")
        self.say("/끝")
        self.assertTrue((target / "2026-12-02" / "sessions" / "session_002.json").exists())

    def test_backup_failure_keeps_bot_running(self):
        blocker = Path(self.temp.name) / "not_a_dir"
        blocker.write_text("x", encoding="utf-8")  # 파일 아래로는 폴더를 만들 수 없다 (드라이브 없음과 같은 실패)
        self.make(settings=LiveSettings(backup_dir=str(blocker / "backup")))
        self.bot.startup()
        self.assertIsNone(self.state()["last_backup"])
        self.say("안녕")
        self.assertEqual(self.tg.texts(), ["답 1"])
        self.assertIn("backup: ", (self.data / "errors.jsonl").read_text(encoding="utf-8"))

    def test_empty_backup_dir_skips(self):
        self.make()
        self.bot.startup()
        self.assertIsNone(self.state()["last_backup"])
        self.assertIn("백업 건너뜀", self.out.getvalue())


class UnansweredTurns(LiveCase):
    """답하지 못한 턴: 혁준 말은 턴으로, 자비스 자리는 빈 글. 안내 글은 텔레그램·원문(system)에만."""

    def write_over_budget(self):
        path = Path(self.temp.name) / "logs" / "trial" / "api_calls.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"time": "2026-12-01T10:00:00", "request": {"model": "openai/gpt-oss-20b"},
                                    "response": {"usage": {"prompt_tokens": 250_000_000}}}) + "\n", encoding="utf-8")
        self.trial_logs = [path]

    def check(self, notice, outcome):
        session = read_json(self.data / "sessions" / "session_001.json")
        self.assertEqual(session["turns"][0], {"user": "나 내일 부산 가", "assistant": ""})
        self.assertEqual(session["turn_meta"][0]["outcome"], outcome)
        self.assertIn(notice, self.tg.texts())
        system_rows = [r for r in self.logs() if r["speaker"] == "system" and r["kind"] == "chat"]
        self.assertEqual([r["text"] for r in system_rows], [notice])
        chat = [c for c in self.groq.calls if c["tag"].startswith("chat") and not c.get("failed")][-1]
        self.assertEqual([m["role"] for m in chat["messages"]], ["system", "user", "user"])
        self.assertNotIn(notice, json.dumps(chat["messages"], ensure_ascii=False))
        memo = [c for c in self.groq.calls if c["tag"].startswith("memo")]
        self.assertEqual([c["tag"] for c in memo], ["memo M2 s01", "memo M2 s01 pick", "memo M2 s01 missing"])
        for call in memo:
            request = call["messages"][1]["content"]
            self.assertNotIn(notice, request)
        self.assertIn("[t1 사용자] 나 내일 부산 가\n[t1 자비스] \n[t2 사용자]", memo[0]["messages"][1]["content"])
        self.assertIn("나 내일 부산 가", memo[2]["messages"][1]["content"])
        self.assertEqual(self.state()["done_upto"], 1)
        self.assertEqual(self.state()["pending"], [])

    def test_guard_turn(self):
        self.write_over_budget()
        self.make()
        self.say("나 내일 부산 가")
        self.assertEqual(self.groq.calls, [])
        self.trial_logs = []  # 지킴이가 풀린 뒤 (예: 다음 달)
        self.say("2번으로 할게")
        self.say("/끝")
        self.check(live_bot.GUARD_TEXT, "guard")

    def test_api_error_turn(self):
        self.groq.fail_chat = True
        self.make()
        self.say("나 내일 부산 가")
        self.groq.calls[-1]["failed"] = True
        self.groq.fail_chat = False
        self.say("2번으로 할게")
        self.say("/끝")
        self.check(live_bot.ERROR_TEXT, "error")


class StartCommand(LiveCase):
    def test_start(self):
        self.make()
        self.say("/start")
        self.assertEqual(self.tg.texts(), ["안녕하세요 혁준님. 편하게 말씀 거세요."])
        self.assertEqual(self.groq.calls, [])
        self.assertIsNone(self.bot.state["open"])
        rows = self.logs()
        self.assertEqual([(r["speaker"], r["kind"], r["turn"]) for r in rows],
                         [("hyeokjun", "command", None), ("system", "command", None)])
        self.assertFalse((self.data / "sessions").exists())


class TypingRepeat(LiveCase):
    """답이 10초 걸리면 typing이 4초마다 다시 가고, 답 뒤에는 더 가지 않는다 (가짜 시계)."""

    def test_typing_every_4_seconds(self):
        clock = self.clock
        done_at = {}

        def fake_wait(seconds, stop):
            clock.now += dt.timedelta(seconds=seconds)
            if clock.now >= done_at["t"]:
                return stop.wait(2.0)  # 답이 끝나 멈춤 신호가 올 때까지
            return stop.is_set()

        class Slow(FakeGroq):
            def complete(inner, **kwargs):
                deadline = time.monotonic() + 5
                while clock.now < done_at["t"] and time.monotonic() < deadline:
                    time.sleep(0.001)
                return FakeGroq.complete(inner, **kwargs)

        self.bot = Bot(self.tg, CHAT, LiveSettings(), self.data, inner_client=Slow(), clock=clock,
                       trial_logs=lambda: [], typing_wait=fake_wait)
        done_at["t"] = clock.now + dt.timedelta(seconds=10)  # 답을 만드는 데 10초
        self.say("천천히 답해줘", minutes=0)
        self.assertEqual(self.tg.actions, [(CHAT, "typing")] * 3)  # 0초·4초·8초
        time.sleep(0.05)
        self.assertEqual(len(self.tg.actions), 3)
        self.assertEqual(self.tg.texts(), ["답 1"])

    def test_typing_failure_does_not_stop_reply(self):
        def broken(chat_id, action="typing"):
            raise live_bot.TelegramError("sendChatAction: ConnectionError")

        self.tg.send_chat_action = broken
        self.make()
        self.say("안녕")
        self.assertEqual(self.tg.texts(), ["답 1"])
        errors = (self.data / "errors.jsonl").read_text(encoding="utf-8")
        self.assertIn("typing: TelegramError", errors)


class M2cSettings(unittest.TestCase):
    """설계 3-3: 봇 기억 설정 = RUNNING.md M2c 명령 = 실제 M2c 실행 config.json."""

    FIELDS = ("memory_type", "m_variant", "m_prompt", "m_show_date", "m_pick_pass", "m_missing_pass",
              "m_jarvis_only_warn", "m_chose_context", "jarvis_model", "jarvis_temperature", "reasoning_effort")

    def test_same_as_m2c_run_and_running_md(self):
        saved = read_json(CODE / "results" / "v4-m2c-r1" / "config.json")["settings"]
        mine = asdict(MEMORY_SETTINGS)
        self.assertEqual({k: mine[k] for k in self.FIELDS}, {k: saved[k] for k in self.FIELDS})
        running = (CODE / "RUNNING.md").read_text(encoding="utf-8")
        command = re.search(r"python run_sessions\.py --run v4-m2c-r1 (.*)", running).group(1)
        from config import run_arg_parser, settings_overrides
        args = run_arg_parser("x", with_settings=True).parse_args(["--run", "x", *command.split()][:-2])
        parsed = {k: v for k, v in settings_overrides(args).items() if v is not None}
        self.assertEqual({k: v for k, v in parsed.items() if k in M2C}, M2C)

    def test_bot_extra_settings(self):
        """2026-11-29: 봇은 A(m_merge_chose)·C2(m_evidence_v2)를 켜고, B(m_request_style)·C(m_quote_words)는 끈다."""
        self.assertEqual((MEMORY_SETTINGS.m_merge_chose, MEMORY_SETTINGS.m_evidence_v2), (True, True))
        self.assertEqual((MEMORY_SETTINGS.m_request_style, MEMORY_SETTINGS.m_quote_words), ("v1", False))
        self.assertEqual((LiveSettings().prompt_file, LiveSettings().budget_guard, LiveSettings().budget_limit),
                         ("prompt_v3.txt", 18.0, 20.0))
        self.assertEqual((LiveSettings().chat_reasoning_effort, MEMORY_SETTINGS.reasoning_effort), ("medium", "low"))

    def test_bot_store_uses_settings(self):
        with tempfile.TemporaryDirectory() as temp:
            from live.settings import LiveRun
            memory = StructuredMemory(LiveRun(Path(temp)), None)
            self.assertEqual(memory.context_for_turn("x", 1), "")  # 빈 기억
            self.assertTrue(memory._setting("m_evidence_v2", False))
            self.assertTrue(memory._setting("m_merge_chose", False))


class GitIgnored(unittest.TestCase):
    """⑧ live/data/ 아래 파일이 git status에 안 나온다."""

    def test_live_data_ignored(self):
        probe = CODE / "live" / "data" / "_gitignore_probe.json"
        made = not probe.exists()
        probe.parent.mkdir(parents=True, exist_ok=True)
        probe.write_text("{}", encoding="utf-8")
        try:
            status = subprocess.run(["git", "status", "--porcelain", "--untracked-files=all", "--", "live"],
                                    cwd=CODE, capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(status.returncode, 0)
            self.assertNotIn("live/data", status.stdout)
            ignored = subprocess.run(["git", "check-ignore", "-q", "live/data/logs/2026-12-01.jsonl"], cwd=CODE)
            self.assertEqual(ignored.returncode, 0)
        finally:
            if made:
                probe.unlink()


if __name__ == "__main__":
    unittest.main()
