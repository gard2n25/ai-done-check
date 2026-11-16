"""메모 붕괴 방지 장치 오프라인 테스트 (설계 0+ v5 8절 15번 (라)). API 호출 없음."""
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

CODE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(CODE))

import report
from config import Run, write_json
from groq_client import GroqClient
from memory_a import PLACEHOLDER, SummaryNoteMemory, is_collapse, merge_memos
from test_offline import FakeResponse, Workspace, ok
from test_plus_stage import logged_request, main_turns

P1_RUNS = ["p1-A-r1", "p1-A-r2", "p1-A1", "p1-AR1", "p1-AR2", "p1-AR3", "p1-A2", "p1-A3"]
P1_COLLAPSES = [("p1-A-r2", 7), ("p1-AR1", 7), ("p1-AR3", 10), ("p1-A2", 4), ("p1-A2", 7), ("p1-A3", 10)]


def p1_note(run: str, session: int) -> str:
    return json.loads((CODE / f"memory/{run}/a_history/session_{session:02d}.json").read_text(encoding="utf-8"))["note"]


class GuardOff(Workspace):
    """장치를 끄면 기존 동작과 글자까지 같다."""

    def test_off_request_snapshot_and_logs_match_before(self):
        run = Run.open("off")
        self.assertFalse(run.settings.collapse_guard)
        snapshot = run.memory_dir / "a_history" / "session_01.json"
        snapshot.parent.mkdir(parents=True)
        snapshot.write_bytes((CODE / "memory/main/a_history/session_01.json").read_bytes())
        memory = SummaryNoteMemory(run, GroqClient(run))
        with mock.patch("groq_client.requests.post", return_value=ok("짧음")):  # 붕괴 길이여도 끄면 그대로 쓴다
            memory.end_session(2, "2026-12-02", main_turns(2))
        tags = [json.loads(l)["tag"] for l in run.api_log_path.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(tags, ["memo A s02"])
        saved = json.loads((run.memory_dir / "a_history" / "session_02.json").read_text(encoding="utf-8"))
        self.assertEqual(set(saved), {"session", "note", "tokens", "tokens_source", "chars"})
        self.assertEqual(saved["note"], "짧음")
        self.assertFalse((run.logs_dir / "collapse_guard.jsonl").exists())

    def test_off_request_text_identical_to_main_log(self):
        run = Run.open("off2")
        snapshot = run.memory_dir / "a_history" / "session_01.json"
        snapshot.parent.mkdir(parents=True)
        snapshot.write_bytes((CODE / "memory/main/a_history/session_01.json").read_bytes())
        SummaryNoteMemory(run, GroqClient(run)).end_session(2, "2026-12-02", main_turns(2))
        self.assertEqual(self.groq.requests[-1], logged_request("memo A s02"))

    def test_old_configs_read_as_off(self):
        with mock.patch.dict("os.environ", {"JARVIS_DATA_ROOT": str(CODE)}):
            for name in ("main", "p1-A-r1"):
                settings = Run.open(name).settings
                self.assertEqual((settings.collapse_guard, settings.collapse_ratio), (False, 0.7))


class RuleOnP1History(unittest.TestCase):
    def test_rule_flags_exactly_the_six_collapses(self):
        flagged = [(run, s) for run in P1_RUNS for s in range(2, 11)
                   if is_collapse(p1_note(run, s - 1), p1_note(run, s), 0.7)]
        self.assertEqual(sorted(flagged), sorted(P1_COLLAPSES))
        self.assertEqual(len(P1_RUNS) * 9 - len(flagged), 66)
        self.assertFalse(is_collapse("", "아무거나", 0.7))  # 세션 1: 이전 메모 없음

    def test_merge_keeps_old_lines_drops_placeholders(self):
        for run, s in P1_COLLAPSES:
            old, new = p1_note(run, s - 1), p1_note(run, s)
            merged = merge_memos(old, new)
            old_lines = [l for l in old.splitlines() if l.strip()]
            self.assertEqual(merged.splitlines()[: len(old_lines)], old_lines, (run, s))
            added = merged.splitlines()[len(old_lines):]
            self.assertFalse(any(PLACEHOLDER.search(l) for l in added), (run, s))
            self.assertGreaterEqual(len(merged), 0.9 * len(old), (run, s))
        merged = merge_memos(p1_note("p1-A-r2", 6), p1_note("p1-A-r2", 7))
        self.assertNotIn("기존 메모 내용 중 유효한 것들은 그대로 유지", merged)
        self.assertIn("부산 해운대에 이사 왔으며, 회사는 원격 근무로 진행", merged)


class GuardOn(Workspace):
    """가짜 클라이언트: 붕괴 → 정상이면 다시 요청 1번, 붕괴 3번이면 합치기. 지표가 맞게 세진다."""

    OLD = "\n".join(f"- 오래된 사실 {i}번: 사용자에 대한 꽤 긴 설명 문장" for i in range(1, 11))

    def setUp(self):
        super().setUp()
        self.run_ = Run.open("on", {"collapse_guard": True})
        write_json(self.run_.memory_dir / "a_history" / "session_01.json",
                   {"session": 1, "note": self.OLD, "tokens": 200, "tokens_source": "reported", "chars": len(self.OLD)})
        self.memory = SummaryNoteMemory(self.run_, GroqClient(self.run_))

    def play(self, session: int, replies: list[str]) -> list[dict]:
        sent = []

        def post(url, headers=None, json=None, timeout=None):
            sent.append(json)
            return ok(replies[len(sent) - 1])

        with mock.patch("groq_client.requests.post", post):
            self.memory.end_session(session, f"2026-12-{session:02d}", [{"user": "u", "assistant": "a"}])
        return sent

    def snapshot(self, session: int) -> dict:
        return json.loads((self.run_.memory_dir / "a_history" / f"session_{session:02d}.json").read_text(encoding="utf-8"))

    def test_collapse_then_normal_retries_once(self):
        good = self.OLD + "\n- 오늘 새 사실"
        sent = self.play(2, ["- 오늘 새 사실", good])
        self.assertEqual(len(sent), 2)
        self.assertEqual(sent[0], sent[1])  # 같은 요청을 그대로 다시 보낸다
        snap = self.snapshot(2)
        self.assertEqual(snap["note"], good)
        self.assertEqual(snap["collapse_guard"]["retries"], 1)
        self.assertFalse(snap["collapse_guard"]["collapse_fallback"])
        self.assertEqual([a["collapse"] for a in snap["collapse_guard"]["attempts"]], [True, False])
        tags = [json.loads(l)["tag"] for l in self.run_.api_log_path.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(tags, ["memo A s02", "memo A s02 try2"])

    def test_three_collapses_merge_without_api(self):
        sent = self.play(2, ["- 짧음 1", "- 짧음 2", "- 기존 메모 내용은 그대로 유지\n- 오늘 새 사실"])
        self.assertEqual(len(sent), 3)
        snap = self.snapshot(2)
        guard = snap["collapse_guard"]
        self.assertTrue(guard["collapse_fallback"])
        self.assertEqual(guard["retries"], 2)
        self.assertEqual(snap["note"], self.OLD + "\n- 오늘 새 사실")
        self.assertEqual(snap["tokens_source"], "estimated_merge")
        log = [json.loads(l) for l in (self.run_.logs_dir / "collapse_guard.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual([e["try"] for e in log], [1, 2, 3, "merge"])
        self.assertTrue(log[-1]["collapse_fallback"])
        self.assertEqual((self.run_.memory_dir / "a_note.md").read_text(encoding="utf-8"), snap["note"] + "\n")

    def test_session_one_is_not_checked(self):
        run = Run.open("on1", {"collapse_guard": True})
        memory = SummaryNoteMemory(run, GroqClient(run))
        with mock.patch("groq_client.requests.post", return_value=ok("- 한 줄")):
            memory.end_session(1, "2026-12-01", [{"user": "u", "assistant": "a"}])
        saved = json.loads((run.memory_dir / "a_history" / "session_01.json").read_text(encoding="utf-8"))
        self.assertNotIn("collapse_guard", saved)
        self.assertEqual(len(run.api_log_path.read_text(encoding="utf-8").splitlines()), 1)

    def test_metrics_count_first_collapses_retries_and_merges(self):
        self.play(2, ["- 짧음", self.OLD + "\n- 2일 새 사실"])  # 첫 시도 붕괴, 다시 요청 1
        previous = self.snapshot(2)["note"]
        self.play(3, [previous + "\n- 3일 새 사실"])  # 정상
        self.play(4, ["- a", "- b", "- c"])  # 첫 시도 붕괴, 다시 요청 2, 합치기
        stats = report.collapse_stats(Run.open("on"))
        self.assertEqual(stats, {"guard": True, "first_collapse": 2, "retries": 3, "merged": [4]})
        self.assertIn("합치기 수 | 1 (세션 4)", report.collapse_section(Run.open("on")))

    def test_metrics_for_guard_off_run_use_length_ratio(self):
        with mock.patch.dict("os.environ", {"JARVIS_DATA_ROOT": str(CODE)}):
            stats = report.collapse_stats(Run.open("p1-A2"))
        self.assertEqual(stats, {"guard": False, "first_collapse": 2, "retries": 0, "merged": []})


if __name__ == "__main__":
    unittest.main()
