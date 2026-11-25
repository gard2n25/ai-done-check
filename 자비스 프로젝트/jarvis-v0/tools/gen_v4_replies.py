"""1-1 대본 v4 v1 5절 2번: 기본 턴으로 세션 10개를 방식 0(기억 없음)으로 한 번 돌려 자비스 답을 받는다.

run_sessions.py는 방식 A·B만 받으므로 따로 둔다. 대화 엔진(jarvis.Jarvis.reply)과 설정(config.Settings 기본값:
gpt-oss-20b, temperature 0.3, 추론 low, 대화용 시스템 프롬프트)은 기존 것을 그대로 쓴다.
- 세션 안에서는 앞 턴 대화를 이어서 보내고, 세션끼리는 잇지 않는다.
- 모든 턴의 답은 data/scripts_v4_draft/session_NN.json 의 turns[].reply 에, ★P 턴은 fixed_reply 에도 넣는다.
- API 호출 기록은 logs/v4-base/ 에 남는다. results/ 에는 아무것도 만들지 않는다.
- 턴마다 저장하므로 끊기면 같은 명령으로 이어서 실행한다 (reply가 있는 턴은 건너뛰고 그 답을 대화에 잇는다).

    python tools/gen_v4_replies.py
"""
from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from config import Run, Settings, read_json, write_json  # noqa: E402
from groq_client import ApiError, GroqClient  # noqa: E402
from jarvis import Jarvis, NoMemory  # noqa: E402

RUN_NAME = "v4-base"
DRAFT_DIR = ROOT / "data" / "scripts_v4_draft"


def tag_for(session: int, index: int) -> str:
    return f"chat 0 s{session:02d} t{index}"


def play(jarvis: Jarvis, session: int) -> None:
    path = DRAFT_DIR / f"session_{session:02d}.json"
    script = read_json(path)
    history: list[dict] = []
    for index, turn in enumerate(script["turns"]):
        if turn.get("reply"):
            answer = turn["reply"]
        else:
            answer = jarvis.reply(session, script["date"], history, turn["user"], tag_for(session, index))
            turn["reply"] = answer
            turn["reply_from"] = f"logs/{RUN_NAME}/api_calls.jsonl tag '{tag_for(session, index)}'"
            if turn["pick"]:
                turn["fixed_reply"] = answer
                turn["fixed_from"] = turn["reply_from"]
            write_json(path, script)
            print(f"세션 {session} 턴 {index + 1}/{len(script['turns'])}{' ' + turn['pick'] if turn['pick'] else ''}", flush=True)
        history += [{"role": "user", "content": turn["user"]}, {"role": "assistant", "content": answer}]


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    run = Run(RUN_NAME, ROOT, Settings(), dt.datetime.now().isoformat(timespec="seconds"))
    client = GroqClient(run)
    jarvis = Jarvis(NoMemory(), client, run, "0")
    try:
        for session in range(1, 11):
            play(jarvis, session)
    except ApiError as error:
        print(f"중단: {error}\n같은 명령을 다시 실행하면 이어서 진행합니다.")
        return 1
    print("세션 10개 끝")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
