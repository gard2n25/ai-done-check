"""자비스 단어 검사 미리 돌려 보기 (1단계 설계 v5 2-5절 ①, 2-7절 v5 추가). API 호출 없음, 비용 0.

지난 시도의 작업 기록(logs/<run>/m_ops.jsonl)과 대화(results/<run>/conversations/A/)를 읽어,
그때 적용된 작업마다 그 시점의 기억 목록으로 자비스 단어 검사(memory_m.jarvis_words)만 해 본다.
기억 목록은 기록대로 다시 쌓는다 (검사로 걸린 작업도 그때는 적용됐으므로 적용한 채로 이어 간다).
다시 쌓은 기억이 세션마다 저장된 스냅숏과 같은지 확인한다.

실행: python analysis/replay_jarvis_word_check.py [--runs m1-r1-attempt1 m1-r1-attempt2] [--out results/m_replay]
결과:
  flagged.csv  걸린 줄 전부 (시도, 세션, 줄 id, 작업, 종류, 출처, 내용, 인용, 걸린 단어, 그 단어가 나온 자비스 턴, 자비스 말 발췌)
  summary.csv  시도별 user_said 줄 수와 걸린 수
"""
from __future__ import annotations

import argparse
import copy
import csv
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import memory_m  # noqa: E402
from memory_m import JARVIS_WORD_REASON, Store, normalize  # noqa: E402

DEFAULT_RUNS = ["m1-r1-attempt1", "m1-r1-attempt2"]
EXCERPT = 40  # 자비스 말 발췌: 걸린 단어 앞뒤 글자 수


def data_root() -> Path:
    return Path(os.environ.get("JARVIS_DATA_ROOT", ROOT))


def excerpt(text: str, word: str) -> str:
    """자비스 말에서 단어가 나온 곳 앞뒤. 비교는 공백·문장부호를 뺀 글자로 하므로 원문 위치는 글자를 세어 찾는다."""
    kept = [i for i, ch in enumerate(text) if normalize(ch)]
    flat = "".join(text[i] for i in kept)
    at = normalize(flat).find(word)
    if at < 0:
        return text[:EXCERPT * 2]
    start, end = kept[at], kept[min(at + len(word), len(kept)) - 1] + 1
    return ("…" if start > EXCERPT else "") + text[max(0, start - EXCERPT):end + EXCERPT].replace("\n", " ") \
        + ("…" if end + EXCERPT < len(text) else "")


def replay(run: str) -> tuple[list[dict], dict]:
    root = data_root()
    history = root / "memory" / run / "m_history"
    config = json.loads((root / "results" / run / "config.json").read_text(encoding="utf-8"))
    variant = config.get("settings", config).get("m_variant", "M1")
    ops_by_session: dict[int, list[dict]] = {}
    for line in (root / "logs" / run / "m_ops.jsonl").read_text(encoding="utf-8").splitlines():
        entry = json.loads(line)
        if entry["event"] == "op":
            ops_by_session.setdefault(entry["session"], []).append(entry)
    flagged, user_said, applied_total = [], 0, 0
    lines, next_id = [], 0
    for session in range(1, 11):
        snap_path = history / f"session_{session:02d}.json"
        if not snap_path.exists():
            break
        snap = json.loads(snap_path.read_text(encoding="utf-8"))
        conv = json.loads((root / "results" / run / "conversations" / "A" / f"session_{session:02d}.json")
                          .read_text(encoding="utf-8"))
        turns = conv["turns"]
        store = Store(lines, next_id, variant, session, snap["date"], turns)
        store.word_check = False
        for entry in sorted(ops_by_session.get(session, []), key=lambda e: e["index"]):
            if entry["result"] != "applied":  # 그때 버려진 작업은 기억에 없었다
                continue
            probe = copy.deepcopy(store)
            probe.word_check = True
            ok, why, _ = probe.apply(copy.deepcopy(entry["op"]))
            applied, why_now, ids = store.apply(copy.deepcopy(entry["op"]))
            assert applied and ids == entry["ids"], f"{run} s{session} #{entry['index']}: 기록과 다르게 쌓임 ({why_now})"
            applied_total += 1
            new = next((l for l in store.lines if l["id"] == ids[-1]), None)
            if entry["op"]["op"] in ("add", "update") and new and new["source"] == "user_said":
                user_said += 1
                if not ok and why == JARVIS_WORD_REASON:
                    for found in probe.words:
                        flagged.append({
                            "시도": run, "세션": session, "줄 id": new["id"], "작업": entry["op"]["op"],
                            "종류": new["kind"], "출처": new["source"], "내용": new["text"],
                            "인용": f"t{new['evidence']['turn']} {new['evidence']['quote']}",
                            "걸린 단어": found["word"], "글자 수": len(found["word"]),
                            "그 단어가 나온 자비스 턴": ", ".join(f"t{t}" for t in found["turns"]),
                            "자비스 말 발췌": excerpt(turns[found["turns"][0] - 1]["assistant"], found["word"]),
                        })
        assert store.lines == snap["lines"] and store.next_id == snap["next_id"], f"{run} s{session}: 스냅숏과 다름"
        lines, next_id = store.lines, store.next_id
    flagged_lines = len({(f["시도"], f["줄 id"]) for f in flagged})
    summary = {"시도": run, "적용된 작업": applied_total, "user_said 줄 (add·update)": user_said,
               "걸린 줄": flagged_lines, "걸린 비율": f"{flagged_lines / user_said * 100:.1f}%" if user_said else "—",
               "기준": f"{memory_m.JARVIS_WORD_LONG}글자 이상 1개 또는 2글자 {memory_m.JARVIS_WORD_SHORT_COUNT}개 이상"}
    return flagged, summary


def write_csv(path: Path, rows: list[dict], fields: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="자비스 단어 검사 미리 돌려 보기 (API 호출 없음)")
    parser.add_argument("--runs", nargs="+", default=DEFAULT_RUNS)
    parser.add_argument("--out", type=Path, default=data_root() / "results" / "m_replay")
    args = parser.parse_args()
    flagged, summaries = [], []
    for run in args.runs:
        rows, summary = replay(run)
        flagged += rows
        summaries.append(summary)
        print(f"{run}: user_said 줄 {summary['user_said 줄 (add·update)']}개 중 {summary['걸린 줄']}개 걸림")
    write_csv(args.out / "flagged.csv", flagged, ["시도", "세션", "줄 id", "작업", "종류", "출처", "내용", "인용", "걸린 단어",
                                                  "글자 수", "그 단어가 나온 자비스 턴", "자비스 말 발췌"])
    write_csv(args.out / "summary.csv", summaries, list(summaries[0]))
    print(f"저장: {args.out / 'flagged.csv'}, {args.out / 'summary.csv'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
