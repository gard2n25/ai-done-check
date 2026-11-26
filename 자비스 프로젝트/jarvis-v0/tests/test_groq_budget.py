"""JSON 모드에서 토큰 한도에 걸린 400 (json_validate_failed) 처리. API 호출 없음 (가짜 클라이언트).

- groq_client: 이 400은 finish_reason "length"와 같이 다음 한도 단계로 (300 → 600 → 1200). 다른 400은 바로 오류.
- judge.judge_one: 모든 단계가 실패하면 그 문항만 채점불가로 적고 다음 문항으로 간다.
"""
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

CODE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(CODE))

import judge  # noqa: E402
from config import Run, write_json  # noqa: E402
from groq_client import ApiError, GroqClient, TokenBudgetExhausted  # noqa: E402
from test_offline import FakeResponse, Workspace, ok  # noqa: E402

TOKEN_LIMIT = {"error": {"message": "Failed to generate JSON. Please adjust your prompt. See 'failed_generation' for more details.",
                         "type": "invalid_request_error", "code": "json_validate_failed",
                         "failed_generation": "max completion tokens reached before generating a valid document"}}
OTHER_JSON_400 = {"error": {"message": "Failed to generate JSON.", "type": "invalid_request_error",
                            "code": "json_validate_failed", "failed_generation": "{\"label\": 정답"}}
BAD_REQUEST = {"error": {"message": "model not found", "type": "invalid_request_error", "code": "model_not_found"}}
VERDICT = '{"label": "정답", "reason": "기준과 같음"}'


class Scripted:
    """정해 둔 응답을 차례로 돌려주고 받은 요청을 기록한다."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.sent = []

    def __call__(self, url, headers=None, json=None, timeout=None):
        self.sent.append(dict(json))  # complete()는 같은 payload를 고쳐 쓰므로 그때 값을 남긴다
        reply = self.replies.pop(0)
        return FakeResponse(reply, 400) if isinstance(reply, dict) else ok(reply, reasoning=None)


class Budget(Workspace):
    def setUp(self):
        super().setUp()
        self.run_ = Run.open("g")
        self.client = GroqClient(self.run_)

    def call(self, replies, json_mode=True):
        fake = Scripted(replies)
        with mock.patch("groq_client.requests.post", fake):
            try:
                return fake, self.client.complete(tag="judge A cp03 G5 try1", model="qwen/qwen3.8-27b",
                                                  messages=[{"role": "user", "content": "채점"}], temperature=0.0,
                                                  max_tokens=300, json_mode=json_mode)
            except ApiError as error:
                return fake, error

    def test_token_limit_400_doubles_budget(self):
        fake, result = self.call([TOKEN_LIMIT, VERDICT])
        self.assertEqual(result.content, VERDICT)
        self.assertEqual([r["max_completion_tokens"] for r in fake.sent], [300, 600])
        log = [json.loads(l) for l in self.run_.api_log_path.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([r["status"] for r in log], [400, 200])  # 시도마다 로그가 남는다

    def test_all_steps_fail_raises_token_budget_exhausted(self):
        fake, result = self.call([TOKEN_LIMIT, TOKEN_LIMIT, TOKEN_LIMIT])
        self.assertIsInstance(result, TokenBudgetExhausted)
        self.assertEqual([r["max_completion_tokens"] for r in fake.sent], [300, 600, 1200])

    def test_other_400_is_still_an_error_at_once(self):
        for body in (BAD_REQUEST, OTHER_JSON_400):
            fake, result = self.call([body, VERDICT])
            self.assertIsInstance(result, ApiError)
            self.assertNotIsInstance(result, TokenBudgetExhausted)
            self.assertEqual(len(fake.sent), 1)

    def test_normal_reply_request_is_unchanged(self):
        fake, result = self.call([VERDICT])
        self.assertEqual(result.content, VERDICT)
        self.assertEqual(fake.sent, [{"model": "qwen/qwen3.8-27b", "messages": [{"role": "user", "content": "채점"}],
                                      "temperature": 0.0, "response_format": {"type": "json_object"},
                                      "max_completion_tokens": 300}])


class JudgeUngradable(Workspace):
    def test_token_limit_item_is_ungradable_and_next_item_judged(self):
        run = Run.open("j", {"script_version": "v4", "testset_version": "v7"})
        questions = judge.questions_for(1, "v7")[:2]
        write_json(run.quiz_path(1, "A"), {"answers": [
            {"id": q.id, "answer": "정하지 않았다", "format_error": False} for q in questions]})
        fake = Scripted([TOKEN_LIMIT, TOKEN_LIMIT, TOKEN_LIMIT, VERDICT])
        with mock.patch("groq_client.requests.post", fake), mock.patch("sys.stdout"):
            judge.judge_checkpoint(GroqClient(run), run, 1, "A")
        judged = json.loads(run.judged_path(1, "A").read_text(encoding="utf-8"))
        first, second = (judged[q.id] for q in questions)
        self.assertEqual((first["label"], first["reason"]), ("채점불가", "채점 모델이 토큰 한도 안에 JSON을 끝내지 못함"))
        self.assertEqual(second["label"], "정답")
        self.assertEqual(len(fake.sent), 4)

    def test_other_api_error_still_stops(self):
        run = Run.open("k", {"script_version": "v4", "testset_version": "v7"})
        q = judge.questions_for(1, "v7")[0]
        write_json(run.quiz_path(1, "A"), {"answers": [{"id": q.id, "answer": "답", "format_error": False}]})
        with mock.patch("groq_client.requests.post", Scripted([BAD_REQUEST])):
            with self.assertRaises(ApiError):
                judge.judge_checkpoint(GroqClient(run), run, 1, "A")
        self.assertFalse(run.judged_path(1, "A").exists())


if __name__ == "__main__":
    unittest.main()
