"""m_chose_context(메모 지시문 v7 5-1절)를 켰다면 퀴즈에 보였을 고른 줄을 지난 실행으로 미리 만든다. API 호출 없음.

세션 10 스냅숏의 current user_chose 줄마다 그 줄을 적은 세션의 대화 기록에서 chosen_from 턴의 사용자 말을 request로 붙이고,
render(..., chose_context=True)로 만든 기억 글 중 [사용자가 고른 것] 묶음만 남긴다.
결과는 results/preview_chose_context/<run>.md 에만 쓴다 (원래 실행 폴더는 건드리지 않음).

    python tools/preview_chose_context.py --run v4-m1b2-r1
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from config import Run, read_json, write_text  # noqa: E402
from memory_m import GROUP_TITLES, render  # noqa: E402


def main(argv=None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True)
    args = parser.parse_args(argv)
    run = Run.open(args.run)
    snap = read_json(run.memory_dir / "m_history" / "session_10.json")
    lines = []
    for line in snap["lines"]:
        line = dict(line)
        if line["status"] == "current" and line["source"] == "user_chose" and line.get("chosen_from"):
            session = line["evidence"]["session"]
            turns = read_json(run.conversation_path("A", session))["turns"]
            line["request"] = turns[line["chosen_from"]["turn"] - 1]["user"]
        lines.append(line)
    text = render(lines, run.settings.m_variant, run.settings.m_show_date,
                  getattr(run.settings, "m_jarvis_only_warn", False), chose_context=True).splitlines()
    start = text.index(GROUP_TITLES["고름"])
    group = [text[start]]
    for row in text[start + 1:]:
        if not row.startswith("- "):
            break
        group.append(row)
    body = "\n".join(group)
    out = ROOT / "results" / "preview_chose_context" / f"{args.run}.md"
    write_text(out, f"# {args.run} 세션 10: m_chose_context를 켰다면 보였을 고른 줄 ({len(group) - 1}줄)\n\n```text\n{body}\n```\n")
    print(body)
    print(f"\n{len(group) - 1}줄, 썼음: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
