"""방식 B: 대화 원문을 그대로 저장하고 BM25로 검색한다.

한국어는 조사가 붙어 띄어쓰기 단위로는 "민지가"와 "민지"가 다른 단어가 된다.
형태소 분석기 없이 이를 다루려고 어절을 글자 2개씩 잘라 색인한다.
"""
from __future__ import annotations

import json
import math
import re
from collections import Counter

from config import Run, write_text

K1 = 1.5
B = 0.75


def tokenize(text: str) -> list[str]:
    tokens = []
    for word in re.findall(r"[0-9A-Za-z가-힣]+", text.lower()):
        if len(word) <= 2:
            tokens.append(word)
        else:
            tokens.extend(word[i : i + 2] for i in range(len(word) - 1))
    return tokens


def bm25_scores(query: str, documents: list[str]) -> list[float]:
    tokenized = [tokenize(d) for d in documents]
    if not tokenized:
        return []
    average_length = sum(map(len, tokenized)) / len(tokenized) or 1
    document_frequency = Counter(t for tokens in tokenized for t in set(tokens))
    scores = []
    for tokens in tokenized:
        counts = Counter(tokens)
        score = 0.0
        for term in set(tokenize(query)):
            frequency = counts[term]
            if not frequency:
                continue
            n = document_frequency[term]
            idf = math.log(1 + (len(tokenized) - n + 0.5) / (n + 0.5))
            length_ratio = len(tokens) / average_length
            score += idf * frequency * (K1 + 1) / (frequency + K1 * (1 - B + B * length_ratio))
        scores.append(score)
    return scores


class TranscriptSearchMemory:
    label = "과거 대화에서 찾은 내용 (오래된 것부터)"

    def __init__(self, run: Run):
        self._path = run.memory_dir / "b_store.jsonl"
        self._k = run.settings.bm25_k

    def context_for_turn(self, user_text: str, session: int) -> str:
        records = self._records(lambda s: s < session)
        return _render(self._search(user_text, records))

    def context_for_quiz(self, questions: list[str], cp: int) -> str:
        records = self._records(lambda s: s <= cp)
        found = {}
        for question in questions:
            for record in self._search(question, records):
                found[(record["session"], record["turn"])] = record
        return _render(list(found.values()))

    def is_ready_for(self, cp: int) -> bool:
        return bool(self._records(lambda s: s == cp))

    def end_session(self, session: int, date: str, turns: list[dict]) -> None:
        """같은 세션을 다시 저장해도 중복되지 않게 파일 전체를 다시 쓴다."""
        records = self._records(lambda s: s != session)
        records += [
            {"session": session, "date": date, "turn": i, "user": t["user"], "assistant": t["assistant"]}
            for i, t in enumerate(turns)
        ]
        write_text(self._path, "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records))

    def _records(self, keep_session) -> list[dict]:
        if not self._path.exists():
            return []
        lines = self._path.read_text(encoding="utf-8").splitlines()
        records = [json.loads(line) for line in lines if line.strip()]
        return [r for r in records if keep_session(r["session"])]

    def _search(self, query: str, records: list[dict]) -> list[dict]:
        scores = bm25_scores(query, [f"{r['user']} {r['assistant']}" for r in records])
        ranked = sorted(
            zip(scores, records),
            key=lambda pair: (-pair[0], -pair[1]["session"], -pair[1]["turn"]),
        )
        return [record for score, record in ranked[: self._k] if score > 0]


def _render(records: list[dict]) -> str:
    ordered = sorted(records, key=lambda r: (r["session"], r["turn"]))
    return "\n\n".join(f"({r['date']})\n사용자: {r['user']}\n자비스: {r['assistant']}" for r in ordered)
