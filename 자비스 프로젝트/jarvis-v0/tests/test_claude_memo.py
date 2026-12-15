"""대형 모델 비교 시험 (2026-12-16): Claude 메모 AI 경로와 대화 재생 도구. API 호출 없음 (가짜 SDK).

- claude- 모델이면 GroqClient가 Claude 호출기로 넘기고, 시스템 글은 system으로, temperature는 보내지 않는다
- 로그는 Groq와 같은 api_calls.jsonl 형식 (usage.prompt_tokens·completion_tokens)
- 장부에 한 줄씩 적고, 시험 상한에 닿으면 ApiError로 멈춘다
- 방식 A(요약 메모)도 memo_model을 쓴다. 없으면 jarvis_model 그대로
- replay_run: 대화를 memory_saved=False로 복사하고, run_sessions가 대화 API 없이 기억만 다시 쓴다
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

CODE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(CODE))
sys.path.insert(0, str(CODE / "tools"))

import claude_client  # noqa: E402
from config import Run, read_json, write_json  # noqa: E402
from groq_client import ApiError, GroqClient  # noqa: E402


class FakeSdk:
    def __init__(self, text='{"ops": []}', stop="end_turn"):
        self.calls = []
        self.text, self.stop = text, stop
        self.messages = SimpleNamespace(create=self._create, count_tokens=self._count)

    def _create(self, **payload):
        self.calls.append(payload)
        usage = SimpleNamespace(input_tokens=1000, output_tokens=300, cache_read_input_tokens=0,
                                cache_creation_input_tokens=0, model_dump=lambda: {"input_tokens": 1000})
        return SimpleNamespace(id="msg_1", model=payload["model"], stop_reason=self.stop, usage=usage,
                               content=[SimpleNamespace(type="thinking", thinking=""),
                                        SimpleNamespace(type="text", text=self.text)])

    def _count(self, model, messages):
        return SimpleNamespace(input_tokens=len(messages[0]["content"]) + 5)


class ClaudeMemoTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.env = mock.patch.dict(os.environ, {"JARVIS_DATA_ROOT": str(root), "GROQ_API_KEY": "x"})
        self.env.start()
        self.ledger = root / "ledger.jsonl"

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def client(self, sdk, cap=3.7):
        run = Run.open("t1", {"script_version": "v4"})
        client = GroqClient(run)
        client._claude = claude_client.ClaudeCaller(client._log, sdk_client=sdk, ledger_path=self.ledger, cap=cap)
        return run, client

    def test_routes_to_claude_and_logs(self):
        sdk = FakeSdk()
        run, client = self.client(sdk)
        out = client.complete(tag="memo A s01", model="claude-haiku-5-5",
                              messages=[{"role": "system", "content": "S"}, {"role": "user", "content": "U"}],
                              temperature=0.3, max_tokens=4096, reasoning_effort="low")
        self.assertEqual(out.content, '{"ops": []}')
        payload = sdk.calls[0]
        self.assertEqual(payload["system"], "S")
        self.assertEqual(payload["messages"], [{"role": "user", "content": "U"}])
        self.assertNotIn("temperature", payload)
        self.assertEqual(payload["thinking"], {"type": "adaptive"})
        self.assertEqual(payload["output_config"], {"effort": "low"})
        log = [json.loads(l) for l in run.api_log_path.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(log[0]["response"]["usage"]["prompt_tokens"], 1000)
        self.assertEqual(log[0]["response"]["usage"]["completion_tokens"], 300)
        row = json.loads(self.ledger.read_text(encoding="utf-8"))
        self.assertEqual(row["dept"], claude_client.EXPERIMENT_TAG)
        self.assertAlmostEqual(row["cost_usd"], (1000 * 0.10 + 300 * 0.50) / 1e6)

    def test_budget_stop(self):
        self.ledger.write_text(json.dumps({"dept": claude_client.EXPERIMENT_TAG, "cost_usd": 3.8, "mock": False}) + "\n",
                               encoding="utf-8")
        sdk = FakeSdk()
        _, client = self.client(sdk)
        with self.assertRaises(ApiError):
            client.complete(tag="memo", model="claude-sonnet-5-5", messages=[{"role": "user", "content": "U"}],
                            temperature=0.3, max_tokens=100)
        self.assertEqual(sdk.calls, [])

    def test_refusal_stops(self):
        _, client = self.client(FakeSdk(text="", stop="refusal"))
        with self.assertRaises(ApiError):
            client.complete(tag="memo", model="claude-haiku-5-5", messages=[{"role": "user", "content": "U"}],
                            temperature=0.3, max_tokens=100)

    def test_memory_a_uses_memo_model(self):
        from memory_a import SummaryNoteMemory

        seen = []

        class Fake:
            def complete(self, **kw):
                seen.append(kw["model"])
                from groq_client import Completion
                return Completion("메모", "", "stop", 1, 1, 0)

        for name, override, want in (("a0", {}, "openai/gpt-oss-20b"),
                                     ("a1", {"memo_model": "claude-haiku-5-5"}, "claude-haiku-5-5")):
            run = Run.open(name, {"memo_variant": "A2", **override})
            SummaryNoteMemory(run, Fake()).end_session(1, "2026-12-01", [{"user": "안녕", "assistant": "네"}])
            self.assertEqual(seen[-1], want)

    def test_replay_copies_conversations(self):
        import replay_run

        src = Run.open("src", {"script_version": "v4"})
        for s in range(1, 11):
            write_json(src.conversation_path("A", s), {"session": s, "date": "2027-01-05", "method": "A",
                                                        "turns": [{"user": "u", "assistant": "a"}], "memory_saved": True})
        replay_run.main(["--src", "src", "--dst", "dst", "--set", "memo_model=claude-haiku-5-5",
                         "--set", "m_merge_chose=True", "--reason", "test"])
        dst = Run.open("dst")
        self.assertEqual(dst.settings.memo_model, "claude-haiku-5-5")
        self.assertTrue(dst.settings.m_merge_chose)
        state = read_json(dst.conversation_path("A", 3))
        self.assertFalse(state["memory_saved"])
        self.assertEqual(state["replayed_from"], "src")
        with self.assertRaises(SystemExit):
            replay_run.main(["--src", "src", "--dst", "dst", "--reason", "again"])


if __name__ == "__main__":
    unittest.main()
