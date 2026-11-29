"""설정 m_evidence_v2 (근거 검사 C2, 2026-11-29). API 호출 없음.

whole → pieces → (m_quote_words면) words가 모두 실패하면:
① 낱말 규칙 v2 (1글자 낱말 버림, 남은 낱말 2개 이상, 모두 그 턴 사용자 말에) → match "words2"
② 다른 사용자 턴에서 whole → pieces → ① (범위 밖 턴 포함). 가장 가까운 턴, 같으면 앞 턴 → match "moved:a→b"
③ 바로잡은 턴으로 chosen_from·고르는 턴 검사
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
from memory_m import JARVIS_WORD_REASON, PICK_CHOSEN_REASON, Store, StructuredMemory  # noqa: E402

TURNS = [
    {"user": "나 새 팀장님이랑 다음 주에 첫 1:1이 있어", "assistant": "준비할 질문 목록을 만들어 볼까요? 1) 기대치 2) 일하는 방식"},
    {"user": "1번으로 할게", "assistant": "좋아요."},
    {"user": "요즘 시티팝에 빠졌어", "assistant": "야마시타 타츠로 어때요?"},
    {"user": "오늘 날씨 좋다", "assistant": "산책 어때요?"},
    {"user": "요즘 시티팝 노래 듣는 중", "assistant": "좋네요."},
]
NO_EVIDENCE = "근거 문구가 사용자 말에 없음"
OUT_OF_RANGE = "evidence.turn이 오늘 대화의 턴이 아님"


def op(quote, turn=1, text="다음 주에 새 팀장님과 첫 1:1이 있다", source="user_said", **extra):
    return {"op": "add", "kind": "일정", "source": source, "text": text, "evidence": {"turn": turn, "quote": quote},
            **extra}


def apply(o, on=True, quote_words=False):
    s = Store([], 0, "M2", 1, "2027-01-04", TURNS)
    s.evidence_v2, s.quote_words = on, quote_words
    applied, reason, ids = s.apply(o)
    line = s.lines[-1] if applied and s.lines else None
    return applied, reason, s.match, line


class Rules(unittest.TestCase):
    def test_off_is_same(self):
        self.assertEqual(apply(op("다음 주에 새 팀장님이랑 첫"), on=False)[:3], (False, NO_EVIDENCE, None))
        self.assertEqual(apply(op("요즘 시티팝에 빠졌어", turn=9), on=False)[:3], (False, OUT_OF_RANGE, None))
        self.assertEqual(apply(op("새 팀장님이랑"), on=False)[2], "whole")

    def test_one_letter_word_is_ignored(self):
        # m_quote_words는 "첫" 때문에 실패하지만 v2는 통과
        self.assertEqual(apply(op("다음 주에 새 팀장님이랑 첫"), on=False, quote_words=True)[:3],
                         (False, NO_EVIDENCE, None))
        self.assertEqual(apply(op("다음 주에 새 팀장님이랑 첫"), quote_words=True)[:3], (True, "", "words2"))

    def test_words_before_words2(self):
        self.assertEqual(apply(op("다음 주에 팀장님이랑"), quote_words=True)[2], "words")

    def test_one_word_left_fails(self):
        self.assertEqual(apply(op("팀장님이랑 첫 새"))[:3], (False, NO_EVIDENCE, None))

    def test_moved_to_other_turn(self):
        applied, reason, match, line = apply(op("요즘 시티팝에 빠졌어", turn=2, text="요즘 시티팝에 빠졌다"))
        self.assertEqual((applied, match, line["evidence"]["turn"]), (True, "moved:2→3", 3))

    def test_nearest_turn_then_earlier(self):
        # "요즘 시티팝"은 t3·t5 둘 다에 있다. t4에서 같은 거리 → 앞 턴 t3, t5에서는 자기 턴 아님 → t3(거리 2)·없음
        self.assertEqual(apply(op("요즘 시티팝", turn=4, text="요즘 시티팝을 듣는다"))[2], "moved:4→3")
        self.assertEqual(apply(op("시티팝 노래 듣는", turn=1, text="시티팝 노래를 듣는다"))[2], "moved:1→5")
        self.assertEqual(apply(op("요즘 시티팝", turn=2, text="요즘 시티팝을 듣는다"))[2], "moved:2→3")

    def test_out_of_range_turn_moved(self):
        applied, _, match, line = apply(op("요즘 시티팝에 빠졌어", turn=9, text="요즘 시티팝에 빠졌다"))
        self.assertEqual((applied, match, line["evidence"]["turn"]), (True, "moved:9→3", 3))
        self.assertEqual(apply(op("없는 말입니다 정말로", turn=9))[:2], (False, OUT_OF_RANGE))
        self.assertEqual(apply(op("요즘 시티팝에 빠졌어", turn="t9", text="요즘 시티팝에 빠졌다"))[2], "moved:9→3")

    def test_chosen_from_after_move_fails(self):
        chose = op("1번으로 할게", turn=4, text="기대치 질문을 고름", source="user_chose", chosen_from={"turn": 1})
        self.assertEqual(apply(chose)[:3], (True, "", "moved:4→2"))
        late = op("1번으로 할게", turn=4, text="기대치 질문을 고름", source="user_chose", chosen_from={"turn": 3})
        self.assertEqual(apply(late)[:2], (False, "chosen_from이 고른 사용자 턴보다 앞이 아님"))

    def test_pick_checks_use_fixed_turn(self):
        s = Store([], 0, "M2", 1, "2027-01-04", TURNS)
        s.evidence_v2 = True
        chose = op("1번으로 할게", turn=4, text="기대치 질문을 고름", source="user_chose", chosen_from={"turn": 1})
        self.assertEqual(s.apply_pick(chose, [2], set())[:2], (True, ""))
        self.assertEqual(s.lines[-1]["evidence"]["turn"], 2)
        s2 = Store([], 0, "M2", 1, "2027-01-04", TURNS)
        s2.evidence_v2 = True
        wrong = op("1번으로 할게", turn=4, text="기대치 질문을 고름", source="user_chose", chosen_from={"turn": 3})
        self.assertEqual(s2.apply_pick(wrong, [2], set())[:2], (False, PICK_CHOSEN_REASON))
        s3 = Store([], 0, "M2", 1, "2027-01-04", TURNS)  # 꺼짐: 원래 턴(4)이 후보가 아니라서 버림 (지금과 같음)
        self.assertFalse(s3.apply_pick(chose, [2], set())[0])

    def test_jarvis_word_check_still_applies(self):
        self.assertEqual(apply(op("요즘 시티팝에 빠졌어", turn=2, text="야마시타 타츠로를 좋아한다"))[:2],
                         (False, JARVIS_WORD_REASON))


class Fake:
    def complete(self, **kwargs):
        ops = [op("다음 주에 새 팀장님이랑 첫"), op("요즘 시티팝에 빠졌어", turn=9, text="요즘 시티팝에 빠졌다")]
        return Completion(content=json.dumps({"ops": ops}, ensure_ascii=False), reasoning="", finish_reason="stop",
                          prompt_tokens=1, completion_tokens=1, reasoning_tokens=None)


class Setting(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        patcher = mock.patch.dict(os.environ, {"JARVIS_DATA_ROOT": self.temp.name})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_end_session_on_and_off(self):
        results = {}
        for name, extra in (("off", {}), ("on", {"m_evidence_v2": True})):
            run = Run.open(name, {"memory_type": "M", "m_variant": "M2", **extra})
            StructuredMemory(run, Fake()).end_session(1, "2027-01-04", TURNS)
            log = [json.loads(l) for l in (run.logs_dir / "m_ops.jsonl").read_text(encoding="utf-8").splitlines()]
            results[name] = [(e["result"], e["match"]) for e in log if e["event"] == "op"]
            self.assertEqual(read_json(run.config_path)["settings"]["m_evidence_v2"], bool(extra))
        self.assertEqual(results["off"], [("dropped", None), ("dropped", None)])
        self.assertEqual(results["on"], [("applied", "words2"), ("applied", "moved:9→3")])

    def test_cli(self):
        parser = run_arg_parser("x", with_settings=True)
        self.assertTrue(settings_overrides(parser.parse_args(["--run", "x", "--m-evidence-v2"]))["m_evidence_v2"])
        self.assertIsNone(settings_overrides(parser.parse_args(["--run", "x"]))["m_evidence_v2"])


if __name__ == "__main__":
    unittest.main()
