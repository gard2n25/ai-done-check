"""설정 m_quote_words: 근거 검사의 세 번째 길 (낱말 순서 무시). API 호출 없음.

두 길(whole·pieces)이 모두 실패했을 때만, 켜져 있으면: 인용을 공백으로 나눈 낱말(normalize, 빈 값 뺌)이
2개 이상이고, 모두 2글자 이상이고, 모두 그 턴 사용자 말(normalize)에 들어 있으면 통과 (match = "words").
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
from memory_m import JARVIS_WORD_REASON, Store, StructuredMemory  # noqa: E402
from tools.m_metrics_v4 import metrics  # noqa: E402

TURNS = [{"user": "요즘 저녁엔 탄수화물 빼고 먹는 중이야", "assistant": "닭가슴살 샐러드나 두부 스테이크 어때요?"}]
NO_EVIDENCE = "근거 문구가 사용자 말에 없음"


def op(quote, text="저녁에 탄수화물을 뺀다"):
    return {"op": "add", "kind": "선호", "source": "user_said", "text": text, "evidence": {"turn": 1, "quote": quote}}


def store(on):
    s = Store([], 0, "M2", 1, "2027-01-04", TURNS)
    s.quote_words = on
    return s


class Words(unittest.TestCase):
    def check(self, quote, on=True, text="저녁에 탄수화물을 뺀다"):
        s = store(on)
        applied, reason, _ = s.apply(op(quote, text))
        return applied, reason, s.match

    def test_off_is_same(self):
        self.assertEqual(self.check("탄수화물 저녁엔", on=False), (False, NO_EVIDENCE, None))
        self.assertEqual(self.check("저녁엔 탄수화물", on=False)[2], "whole")

    def test_reordered_quote_passes(self):
        self.assertEqual(self.check("탄수화물 빼고 저녁엔"), (True, "", "words"))

    def test_whole_and_pieces_come_first(self):
        self.assertEqual(self.check("저녁엔 탄수화물")[2], "whole")

    def test_one_word_fails(self):
        self.assertEqual(self.check("탄수화물이야"), (False, NO_EVIDENCE, None))
        self.assertEqual(self.check("  저녁엔빼고 "), (False, NO_EVIDENCE, None))

    def test_one_letter_word_fails(self):
        self.assertEqual(self.check("탄수화물 빼고 중"), (False, NO_EVIDENCE, None))

    def test_missing_word_fails(self):
        self.assertEqual(self.check("탄수화물 빼고 아침엔"), (False, NO_EVIDENCE, None))
        # 자비스 말에만 있는 낱말이 섞여도 실패 (이유 꼴은 지금과 같다)
        self.assertEqual(self.check("샐러드 탄수화물")[:2], (False, NO_EVIDENCE))

    def test_punctuation_only_words_dropped(self):
        self.assertEqual(self.check("탄수화물 , 저녁엔"), (True, "", "words"))

    def test_jarvis_word_check_still_applies(self):
        applied, reason, _ = self.check("탄수화물 빼고 저녁엔", text="저녁에 닭가슴살 샐러드를 먹는다")
        self.assertEqual((applied, reason), (False, JARVIS_WORD_REASON))


class Fake:
    def __init__(self, ops):
        self.ops = ops

    def complete(self, **kwargs):
        return Completion(content=json.dumps({"ops": self.ops}, ensure_ascii=False), reasoning="", finish_reason="stop",
                          prompt_tokens=1, completion_tokens=1, reasoning_tokens=None)


class Setting(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        patcher = mock.patch.dict(os.environ, {"JARVIS_DATA_ROOT": self.temp.name})
        patcher.start()
        self.addCleanup(patcher.stop)

    def session(self, name, extra):
        run = Run.open(name, {"memory_type": "M", "m_variant": "M2", **extra})
        StructuredMemory(run, Fake([op("탄수화물 빼고 저녁엔"), op("저녁엔 탄수화물", "저녁 탄수화물")])).end_session(
            1, "2027-01-04", TURNS)
        return run

    def test_end_session_on_and_off(self):
        off, on = self.session("off", {}), self.session("on", {"m_quote_words": True})
        self.assertFalse(read_json(off.config_path)["settings"]["m_quote_words"])
        self.assertTrue(read_json(on.config_path)["settings"]["m_quote_words"])
        logs = {r.name: [json.loads(l) for l in (r.logs_dir / "m_ops.jsonl").read_text(encoding="utf-8").splitlines()
                         if json.loads(l)["event"] == "op"] for r in (off, on)}
        self.assertEqual([(e["result"], e["match"]) for e in logs["off"]], [("dropped", None), ("applied", "whole")])
        self.assertEqual([(e["result"], e["match"]) for e in logs["on"]], [("applied", "words"), ("applied", "whole")])
        self.assertEqual(metrics("on", Path(self.temp.name))["applied_by_match"], {"whole": 1, "pieces": 0, "words": 1})
        self.assertEqual(metrics("off", Path(self.temp.name))["applied_by_match"], {"whole": 1, "pieces": 0, "words": 0})

    def test_cli(self):
        parser = run_arg_parser("x", with_settings=True)
        self.assertTrue(settings_overrides(parser.parse_args(["--run", "x", "--m-quote-words"]))["m_quote_words"])
        self.assertIsNone(settings_overrides(parser.parse_args(["--run", "x"]))["m_quote_words"])
        self.assertNotIn("m_quote_words", read_json(CODE / "results" / "v4-m2c-r1" / "config.json")["settings"])


if __name__ == "__main__":
    unittest.main()
