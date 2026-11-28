"""기억을 다시 만들지 않고 퀴즈·채점만 다시 하려고 실행 하나를 새 이름으로 복사한다. API 호출 없음.

1-1 날짜 보여주기 점검(d-m1-r1 등, 설계 v6 2-9-1)에서 손으로 한 방법을 도구로 만든 것:
- memory/<원래>/ (m_history·m_store.json)를 memory/<새>/ 로 복사
- results/<원래>/config.json의 설정을 그대로 results/<새>/config.json 으로 쓰고,
  바꿀 설정 하나를 config.change_setting으로 바꿔 changes에 이유와 함께 남긴다
- 대화·퀴즈·채점·logs는 복사하지 않는다 (원래 실행 폴더는 읽기만 한다)

    python tools/copy_run_for_quiz.py --src v4-m2c-r1 --dst q120-m2c-r1 \
        --set jarvis_model=openai/gpt-oss-120b --reason "..."
"""
from __future__ import annotations

import argparse
import datetime as dt
import shutil
import sys
from dataclasses import fields
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from config import PRICES, Run, Settings, read_json, write_json  # noqa: E402


def main(argv=None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--src", required=True)
    parser.add_argument("--dst", required=True)
    parser.add_argument("--set", required=True, help="field=value (문자열 설정 하나)")
    parser.add_argument("--reason", required=True)
    args = parser.parse_args(argv)

    field, value = args.set.split("=", 1)
    if field not in {f.name for f in fields(Settings)}:
        raise SystemExit(f"모르는 설정: {field}")
    if field.endswith("_model") and value not in PRICES:
        raise SystemExit(f"PRICES에 없는 모델: {value}")
    if Run.exists(args.dst):
        raise SystemExit(f"이미 있는 실행입니다: {args.dst}")
    src = Run.open(args.src)  # 있는 실행만 연다 (덮어쓰기 없음)
    if not src.memory_dir.exists():
        raise SystemExit(f"기억 폴더가 없습니다: {src.memory_dir}")

    dst_config = src.config_path.parent.parent / args.dst / "config.json"
    saved = read_json(src.config_path)
    write_json(dst_config, {"created_at": dt.datetime.now().isoformat(timespec="seconds"), "settings": saved["settings"]})
    shutil.copytree(src.memory_dir, src.memory_dir.parent / args.dst)
    dst = Run.open(args.dst)
    dst.change_setting(field, value, args.reason, copied_from=args.src)
    print(f"{args.src} -> {args.dst}: {field} {getattr(src.settings, field)} -> {value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
