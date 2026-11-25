"""대본을 방식 A·B에 똑같이 재생한다. 턴마다 저장하므로 끊겨도 이어서 실행된다."""
from __future__ import annotations

from config import Run, read_json, run_arg_parser, session_date, settings_overrides, write_json
from groq_client import ApiError, GroqClient
from jarvis import Jarvis, make_memory
from testset import load_script


def play_session(jarvis: Jarvis, run: Run, method: str, session: int) -> None:
    path = run.conversation_path(method, session)
    date = session_date(session, run.settings.script_version)
    script = load_script(session, run.settings.script_version)
    # 대본 v3: turns[i].fixed_reply가 있으면 그 턴은 API를 부르지 않고 고정 답을 쓴다 (설계 0+ v2 8절 3번).
    fixed_replies = [t.get("fixed_reply") for t in script.get("turns", [])] or [None] * len(script["user_turns"])
    state = read_json(path) if path.exists() else {
        "session": session, "date": date, "method": method, "turns": [], "memory_saved": False,
    }
    if state["memory_saved"]:
        print(f"[{method}] 세션 {session}: 이미 완료, 건너뜀", flush=True)
        return

    history = []
    for turn in state["turns"]:
        history += [{"role": "user", "content": turn["user"]},
                    {"role": "assistant", "content": turn["assistant"]}]

    for index, user_text in enumerate(script["user_turns"][len(state["turns"]) :], len(state["turns"])):
        fixed = fixed_replies[index]
        if fixed:
            answer, record = fixed, {"user": user_text, "assistant": fixed, "fixed": True}
        else:
            tag = f"chat {method} s{session:02d} t{index}"
            answer = jarvis.reply(session, date, history, user_text, tag)
            record = {"user": user_text, "assistant": answer}
        history += [{"role": "user", "content": user_text}, {"role": "assistant", "content": answer}]
        state["turns"].append(record)
        write_json(path, state)
        note = " (고정 답)" if fixed else ""
        print(f"[{method}] 세션 {session} 턴 {index + 1}/{len(script['user_turns'])}{note}", flush=True)

    jarvis.memory.end_session(session, date, state["turns"])
    state["memory_saved"] = True
    write_json(path, state)
    print(f"[{method}] 세션 {session}: 기억 저장 완료", flush=True)


def main(argv=None) -> int:
    parser = run_arg_parser(__doc__, with_settings=True)
    parser.add_argument("--until", type=int, default=10, choices=range(1, 11), metavar="1~10",
                        help="몇 번째 세션까지 재생할지 (기본 10)")
    parser.add_argument("--methods", nargs="+", default=["A", "B"], choices=["A", "B"])
    args = parser.parse_args(argv)

    run = Run.open(args.run, settings_overrides(args))
    client = GroqClient(run)
    try:
        for method in args.methods:
            jarvis = Jarvis(make_memory(method, run, client), client, run, method)
            for session in range(1, args.until + 1):
                play_session(jarvis, run, method, session)
    except ApiError as error:
        print(f"중단: {error}\n같은 명령을 다시 실행하면 이어서 진행합니다.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
