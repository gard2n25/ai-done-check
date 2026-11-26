"""대본 v4 사용자 말만으로 두 번째 묻기(고르는 턴) 후보를 미리 센다. API 호출 없음.

후보 규칙은 memory_m.pick_candidates (1-1 메모 지시문 v5 6-1절) 그대로다. 고르는 말 목록은 이 결과를 보고 고치지 않는다.
턴 번호는 메모 AI 요청의 [tN]과 같은 1부터 센 번호다. "고르는 턴"은 대본 turns[].pick이 있는 대답 턴(origin "added")이다.

    python tools/pick_candidates_v4.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from memory_m import pick_candidates  # noqa: E402
from testset import load_script  # noqa: E402


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    total = picks = 0
    print("| 세션 | 턴 | 대답 턴 | 걸린 말 | 사용자 말 |")
    print("|---|---|---|---|---|")
    counts = []
    for session in range(1, 11):
        script = load_script(session, "v4")
        turns = [{"user": t["user"], "assistant": ""} for t in script["turns"]]
        found = pick_candidates(turns)
        for c in found:
            meta = script["turns"][c["turn"] - 1]
            answer = meta["pick"] if meta.get("origin") == "added" else ""
            picks += bool(answer)
            print(f"| {session} | t{c['turn']} | {answer} | {', '.join(c['words'])} | {meta['user']} |")
        answers = sum(t.get("origin") == "added" for t in script["turns"])
        counts.append((session, len(found), answers))
        total += len(found)
    print("\n| 세션 | 후보 턴 | 대답 턴 수 |")
    print("|---|---|---|")
    for session, n, answers in counts:
        print(f"| {session} | {n} | {answers} |")
    print(f"| 합계 | {total} | {sum(a for _, _, a in counts)} |")
    print(f"\n후보 {total}턴 중 대답 턴 {picks}턴, 대답 턴이 아닌 것 {total - picks}턴")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
