"""대화를 새로 만들지 않고, 기존 실행의 대화를 그대로 넣어 기억만 다시 쓰는 실행을 만든다. API 호출 없음.

대형 모델 비교 시험 (2026-12-16, 옵시디언 '대형 모델 비교 시험 설계 v1'): 같은 대화에 메모 AI만 바꿔 짝 비교한다.
- results/<원래>/config.json 설정을 그대로 쓰고, --set으로 바꾼 설정은 changes에 이유와 함께 남긴다
- results/<원래>/conversations/A/session_NN.json 을 복사하되 memory_saved=False 로 둔다
  → run_sessions.py --methods A 가 대화 API 없이 세션마다 기억만 다시 저장한다 (턴이 다 있으면 대화를 건너뜀)
- 기억·퀴즈·채점·logs는 복사하지 않는다 (원래 실행 폴더는 읽기만 한다)

    python tools/replay_run.py --src c-m2c-r1 --dst x-m2c-haiku-r1 \
        --set memo_model=claude-haiku-5-5 --set m_merge_chose=True --reason "..."
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
from dataclasses import fields
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from config import PRICES, Run, Settings, read_json, write_json  # noqa: E402


def parse_sets(items: list[str]) -> list[tuple[str, object]]:
    types = {f.name: f.type for f in fields(Settings)}
    changes = []
    for item in items:
        field, value = item.split("=", 1)
        if field not in types:
            raise SystemExit(f"모르는 설정: {field}")
        if types[field] in (bool, "bool"):
            if value not in ("True", "False"):
                raise SystemExit(f"{field}는 True 또는 False: {value}")
            value = value == "True"
        elif field.endswith("_model") and value not in PRICES:
            raise SystemExit(f"PRICES에 없는 모델: {value}")
        changes.append((field, value))
    return changes


def main(argv=None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--src", required=True)
    parser.add_argument("--dst", required=True)
    parser.add_argument("--set", action="append", default=[], help="field=value (여러 번)")
    parser.add_argument("--reason", required=True)
    args = parser.parse_args(argv)

    changes = parse_sets(args.set)
    if Run.exists(args.dst):
        raise SystemExit(f"이미 있는 실행입니다: {args.dst}")
    src = Run.open(args.src)
    conv_dir = src.results_dir / "conversations" / "A"
    sessions = sorted(conv_dir.glob("session_*.json"))
    if len(sessions) != 10:
        raise SystemExit(f"{conv_dir}에 세션 10개가 없습니다 ({len(sessions)}개)")

    saved = read_json(src.config_path)
    dst_config = src.config_path.parent.parent / args.dst / "config.json"
    write_json(dst_config, {"created_at": dt.datetime.now().isoformat(timespec="seconds"), "settings": saved["settings"]})
    dst = Run.open(args.dst)
    for path in sessions:
        state = read_json(path)
        if not state.get("memory_saved") or not state.get("turns"):
            raise SystemExit(f"끝나지 않은 대화입니다: {path}")
        state["memory_saved"] = False
        state["replayed_from"] = args.src
        write_json(dst.conversation_path("A", state["session"]), state)
    if not changes:
        dst.changes.append({"time": dt.datetime.now().isoformat(timespec="seconds"), "field": None,
                            "reason": args.reason, "copied_from": args.src, "replay": True})
        write_json(dst.config_path, {"created_at": dst.created_at, "settings": saved["settings"], "changes": dst.changes})
    for field, value in changes:
        dst.change_setting(field, value, args.reason, copied_from=args.src, replay=True)
    print(f"{args.src} -> {args.dst}: 대화 {len(sessions)}세션 복사, 바꾼 설정 {changes or '없음'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
