"""설정 memo_model (1-1 M2c120): 메모 AI만 다른 모델. API 호출 없음 (가짜 클라이언트).

- 없음(기본): 메모 AI 요청의 model이 지금과 같다 (jarvis_model)
- 있음: 메모 AI 요청 3개(main·pick·missing)만 그 모델, 대화·퀴즈 답은 jarvis_model
- config.json에 기록되고, 기존 실행 config.json(필드 없음)은 None으로 읽힌다
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

CODE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(CODE))

from config import Run, read_json, run_arg_parser, settings_overrides  # noqa: E402
from groq_client import Completion  # noqa: E402
from jarvis import Jarvis  # noqa: E402
from memory_m import StructuredMemory  # noqa: E402

M2C = {"script_version": "v4", "testset_version": "v7", "memory_type": "M", "m_variant": "M2", "m_prompt": "v4",
       "m_show_date": True, "m_pick_pass": True, "m_missing_pass": True, "m_jarvis_only_warn": True,
       "m_chose_context": True}
TURNS = [{"user": "나 망원동 살아", "assistant": "좋은 동네네요. 카페와 공원 중 어디가 좋으세요?"},
         {"user": "2번으로 할게", "assistant": "공원 산책 좋죠."}]


class Fake:
    def __init__(self):
        self.calls = []

    def complete(self, **kwargs):
        self.calls.append(kwargs)
        return Completion(content='{"ops": []}', reasoning="", finish_reason="stop", prompt_tokens=1,
                          completion_tokens=1, reasoning_tokens=None)


class MemoModel(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        patcher = mock.patch.dict(os.environ, {"JARVIS_DATA_ROOT": self.temp.name})
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_memo(self, name, extra):
        run = Run.open(name, {**M2C, **extra})
        fake = Fake()
        memory = StructuredMemory(run, fake)
        memory.end_session(1, "2027-01-04", TURNS)
        jarvis = Jarvis(memory, fake, run, "A")
        jarvis.reply(2, "2027-01-05", [], "안녕", "chat A s02 t0")
        jarvis.answer_quiz("2027-01-05", memory.context_for_quiz([], 1), "퀴즈", "quiz A cp01")
        return run, fake

    def test_default_is_jarvis_model(self):
        run, fake = self.run_memo("plain", {})
        self.assertIsNone(run.settings.memo_model)
        self.assertEqual([(c["tag"], c["model"]) for c in fake.calls],
                         [("memo M2 s01", "openai/gpt-oss-20b"), ("memo M2 s01 pick", "openai/gpt-oss-20b"),
                          ("memo M2 s01 missing", "openai/gpt-oss-20b"), ("chat A s02 t0", "openai/gpt-oss-20b"),
                          ("quiz A cp01", "openai/gpt-oss-20b")])

    def test_memo_model_only_for_memo(self):
        run, fake = self.run_memo("big", {"memo_model": "openai/gpt-oss-120b"})
        self.assertEqual([(c["tag"], c["model"]) for c in fake.calls],
                         [("memo M2 s01", "openai/gpt-oss-120b"), ("memo M2 s01 pick", "openai/gpt-oss-120b"),
                          ("memo M2 s01 missing", "openai/gpt-oss-120b"), ("chat A s02 t0", "openai/gpt-oss-20b"),
                          ("quiz A cp01", "openai/gpt-oss-20b")])
        for call in fake.calls[:3]:  # temperature·추론 강도는 자비스 설정 그대로
            self.assertEqual((call["temperature"], call["reasoning_effort"], call["max_tokens"]), (0.3, "low", 4096))
        self.assertEqual(read_json(run.config_path)["settings"]["memo_model"], "openai/gpt-oss-120b")

    def test_same_requests_with_or_without_memo_model(self):
        _, plain = self.run_memo("a", {})
        _, big = self.run_memo("b", {"memo_model": "openai/gpt-oss-120b"})
        for x, y in zip(plain.calls[:3], big.calls[:3]):
            self.assertEqual({k: v for k, v in x.items() if k != "model"}, {k: v for k, v in y.items() if k != "model"})

    def test_old_config_reads_none(self):
        run = Run.open("old", M2C)
        saved = read_json(run.config_path)
        del saved["settings"]["memo_model"]
        run.config_path.write_text(json.dumps(saved, ensure_ascii=False), encoding="utf-8")
        self.assertIsNone(Run.open("old").settings.memo_model)
        real = read_json(CODE / "results" / "v4-m2c-r1" / "config.json")["settings"]
        self.assertNotIn("memo_model", real)

    def test_cli(self):
        parser = run_arg_parser("x", with_settings=True)
        args = parser.parse_args(["--run", "x", "--memo-model", "openai/gpt-oss-120b"])
        self.assertEqual(settings_overrides(args)["memo_model"], "openai/gpt-oss-120b")
        self.assertIsNone(settings_overrides(parser.parse_args(["--run", "x"]))["memo_model"])
        with self.assertRaises(SystemExit), mock.patch("sys.stderr"):
            parser.parse_args(["--run", "x", "--memo-model", "없는모델"])


if __name__ == "__main__":
    unittest.main()
