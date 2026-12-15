"""실행(run) 단위의 설정·경로·파일 저장을 맡는다.

각 실행은 memory/<run>/, logs/<run>/, results/<run>/ 에 따로 저장된다.
시험 실행과 본 실행, 두뇌 전환 후 재실행의 결과가 섞이지 않게 하기 위해서다.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import secrets
import sys
import time
from dataclasses import asdict, dataclass, replace
from pathlib import Path

CODE_ROOT = Path(__file__).resolve().parent
DATA_DIR = CODE_ROOT / "data"
WEEKDAYS = "월화수목금토일"

# 100만 토큰당 (입력, 출력) 달러. Groq 모델 페이지 기준 (gpt-oss 2026-11-09, qwen 2026-11-12 확인).
# llama는 Groq 페이지에 가격표가 없어 설계 v3 5-4절의 값을 쓴다.
PRICES = {
    "openai/gpt-oss-20b": (0.075, 0.30),
    "openai/gpt-oss-120b": (0.15, 0.60),
    "qwen/qwen3.8-27b": (0.80, 4.00),
    "llama-3.3-70b-versatile": (0.59, 0.79),
    # 대형 모델 비교 시험 (2026-12-16, Anthropic 가격 페이지). 메모 AI로만 쓴다 (claude_client.py)
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.00, 10.00),
}


@dataclass(frozen=True)
class Settings:
    jarvis_model: str = "openai/gpt-oss-20b"
    # 설계 v3의 llama-3.3-70b-versatile은 이 계정에서 404라 2026-11-12에 교체 (자비스와 다른 계열 유지).
    judge_model: str = "qwen/qwen3.8-27b"
    jarvis_temperature: float = 0.3
    judge_temperature: float = 0.0
    reasoning_effort: str = "low"
    bm25_k: int = 5
    # Qwen 3.8: "none"은 추론을 끈다. JSON 모드에서는 reasoning_format이 parsed나 hidden이어야 한다.
    judge_reasoning_effort: str | None = "none"
    judge_reasoning_format: str | None = "parsed"
    # 0+단계 (설계 0+ v2 8절 2번). 기존 main·trial config.json에는 없으므로 기본값으로 읽힌다.
    script_version: str = "v2"
    testset_version: str = "v3"
    memo_variant: str = "A"
    # 0+단계 설계 v5 3-4절: 메모 붕괴 방지 장치. 기존 실행 config.json에는 없으므로 끄기로 읽힌다.
    collapse_guard: bool = False
    collapse_ratio: float = 0.7
    # 1단계 설계 v2 2-7절 1번: 기억 구조. 기존 실행 config.json에는 없으므로 A로 읽힌다.
    # M이면 방식 "A" 자리(대화·퀴즈·채점의 방식 키)를 기억 M이 맡는다.
    memory_type: str = "A"
    m_variant: str = "M1"
    # 1단계 설계 v6 2-9-1절: 기억을 보여줄 때 줄마다 적은 날을 붙인다. 기존 실행 config.json에는 없으므로 끄기로 읽힌다.
    m_show_date: bool = False
    # 1-1 메모 지시문 v5 (지시문 글은 v4, 설계 v7 2-10절). 기존 실행 config.json에는 없으므로 v3·끄기로 읽힌다.
    m_prompt: str = "v3"  # v4면 첫 번째 묻기의 3절 규칙을 v4 것으로 쓴다
    m_pick_pass: bool = False  # 6절: 고르는 턴 따로 묻기 (두 번째 묻기)
    m_missing_pass: bool = False  # 7절: 빠진 것 다시 묻기 (세 번째 묻기)
    m_jarvis_only_warn: bool = False  # 5절: M2 마지막 묶음을 경고 제목으로, 그 묶음 줄에는 날짜를 붙이지 않음
    # 1-1 메모 지시문 v7 5-1절: 고른 줄에 사용자 부탁을 저장하고 보여준다 (M1c·M2c). 기존 실행에는 없으므로 끄기로 읽힌다.
    m_chose_context: bool = False
    # 메모 AI 모델만 따로 (1-1 M2c120). 비어 있으면 jarvis_model. 기존 실행 config.json에는 없으므로 None으로 읽힌다.
    # temperature·추론 강도는 자비스 설정을 그대로 쓴다. 퀴즈 답·대화는 계속 jarvis_model.
    memo_model: str | None = None
    # 기억 진단 v1 (2026-11-28): 보여주기만 바꾼다 (저장·메모 AI 요청은 그대로). 기존 실행에는 없으므로 끄기·v1로 읽힌다.
    m_merge_chose: bool = False  # A: 같은 부탁 턴에서 고른 줄들을 한 줄로 합쳐 보여줌
    m_request_style: str = "v1"  # B: v2면 부탁 표시를 "이 부탁에 자비스가 추천한 것 중에서 고름"으로, 끝 물음표 뺌
    # 근거 검사 세 번째 길 (2026-11-28): 인용 낱말이 순서와 상관없이 모두 사용자 말에 있으면 통과. 기존 실행은 끄기
    m_quote_words: bool = False
    # 근거 검사 C2 (2026-11-29): 1글자 낱말을 뺀 낱말 규칙 + 다른 턴에서 찾아 evidence.turn 바로잡기. 기존 실행은 끄기
    m_evidence_v2: bool = False


SCRIPT_VERSIONS = ("v2", "v3", "v4")
TESTSET_VERSIONS = ("v3", "v4", "v5", "v6", "v7")
MEMO_VARIANTS = ("A", "A1", "A-R1", "A-R2", "A-R3", "A2", "A3")
MEMORY_TYPES = ("A", "M")
M_VARIANTS = ("M1", "M2")
M_PROMPTS = ("v3", "v4")


class Run:
    """이름 붙은 한 번의 실험. 설정은 처음 시작할 때 고정된다."""

    def __init__(self, name: str, base: Path, settings: Settings, created_at: str, changes: list | None = None):
        self.name = name
        self.settings = settings
        self.created_at = created_at
        self.changes = changes or []
        self.config_path = base / "results" / name / "config.json"
        self.memory_dir = base / "memory" / name
        self.logs_dir = base / "logs" / name
        self.results_dir = base / "results" / name

    @classmethod
    def open(cls, name: str, overrides: dict | None = None) -> "Run":
        if not re.fullmatch(r"[\w-]+", name):
            raise SystemExit(f"실행 이름에는 글자·숫자·_·- 만 쓸 수 있습니다: {name!r}")
        base = Path(os.environ.get("JARVIS_DATA_ROOT", CODE_ROOT))
        overrides = {k: v for k, v in (overrides or {}).items() if v is not None}
        config_path = base / "results" / name / "config.json"

        if config_path.exists():
            saved = read_json(config_path)
            settings = Settings(**saved["settings"])
            changed = {k: v for k, v in overrides.items() if getattr(settings, k) != v}
            if changed:
                raise SystemExit(
                    f"실행 '{name}'은 이미 다른 설정으로 시작됐습니다: {changed}\n"
                    "설정을 바꾸려면 새 --run 이름을 쓰세요."
                )
            return cls(name, base, settings, saved["created_at"], saved.get("changes"))

        settings = replace(Settings(), **overrides)
        created_at = dt.datetime.now().isoformat(timespec="seconds")
        write_json(config_path, {"created_at": created_at, "settings": asdict(settings)})
        return cls(name, base, settings, created_at)

    def switch_judge(self, model: str, reason: str) -> None:
        """채점 모델을 바꾸고 config.json에 이유와 함께 기록한다. 라벨이 섞이지 않게 채점 전에만 허용한다."""
        if model == self.settings.judge_model:
            return
        if (self.results_dir / "judged").exists():
            raise SystemExit(
                f"실행 '{self.name}'에는 {self.settings.judge_model}로 채점한 결과가 있습니다. "
                f"섞이지 않게 {self.results_dir / 'judged'} 를 지운 뒤 다시 실행하세요."
            )
        if not reason:
            raise SystemExit("채점 모델을 바꿀 때는 --reason 으로 이유를 적어주세요.")
        self.change_setting("judge_model", model, reason)

    def change_setting(self, field: str, value, reason: str, **extra) -> None:
        """실행을 시작한 뒤 설정 하나를 바꾸고, 바꾼 시각·이전 값·이유를 config.json의 changes에 남긴다."""
        self.changes.append({
            "time": dt.datetime.now().isoformat(timespec="seconds"),
            "field": field, "from": getattr(self.settings, field), "to": value, "reason": reason, **extra,
        })
        self.settings = replace(self.settings, **{field: value})
        write_json(self.config_path, {
            "created_at": self.created_at, "settings": asdict(self.settings), "changes": self.changes,
        })

    @staticmethod
    def exists(name: str) -> bool:
        base = Path(os.environ.get("JARVIS_DATA_ROOT", CODE_ROOT))
        return (base / "results" / name / "config.json").exists()

    def conversation_path(self, method: str, session: int) -> Path:
        return self.results_dir / "conversations" / method / f"session_{session:02d}.json"

    def quiz_path(self, cp: int, method: str) -> Path:
        return self.results_dir / "quiz" / f"cp{cp:02d}_{method}.json"

    def judged_path(self, cp: int, method: str) -> Path:
        return self.results_dir / "judged" / f"cp{cp:02d}_{method}.json"

    @property
    def review_path(self) -> Path:
        return self.results_dir / "review.csv"

    @property
    def api_log_path(self) -> Path:
        return self.logs_dir / "api_calls.jsonl"

    @property
    def system_prompt_log_path(self) -> Path:
        return self.logs_dir / "system_prompts.jsonl"


# 1-1 재시험: 대본 v4는 날짜를 대본 파일(session_NN.json의 date)에서 읽는다 (세션 n = 2027-01-(n+3)).
SCRIPT_V4_DIR = DATA_DIR / "scripts_v4"


def session_date(session: int, script_version: str = "v2") -> str:
    """세션 n(=체크포인트 n)의 날짜. v2·v3는 2026-12-n."""
    if script_version == "v4":
        return read_json(SCRIPT_V4_DIR / f"session_{session:02d}.json")["date"]
    return f"2026-12-{session:02d}"


def korean_date(date: str) -> str:
    day = dt.date.fromisoformat(date)
    return f"{day.year}년 {day.month}월 {day.day}일 {WEEKDAYS[day.weekday()]}요일"


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_text(path: Path, text: str) -> None:
    """중간에 끊겨도 파일이 깨지지 않게 임시 파일을 거쳐 저장한다."""
    path.parent.mkdir(parents=True, exist_ok=True)
    # 임시 파일 이름은 고유하게 (2026-11-30: 봇 두 개·다른 프로그램이 같은 .tmp를 쓰지 않게)
    temp = path.with_name(f".{path.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp")
    temp.write_text(text, encoding="utf-8", newline="\n")
    for attempt in range(4):  # Windows에서 백신·동기화 앱이 잠깐 잡고 있으면 PermissionError: 0.2초 간격으로 3번 다시
        try:
            os.replace(temp, path)
            return
        except PermissionError:
            if attempt == 3:
                temp.unlink(missing_ok=True)
                raise
            time.sleep(0.2)


def write_json(path: Path, value) -> None:
    write_text(path, json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def run_arg_parser(description: str, with_settings: bool = False, with_versions: bool = False) -> argparse.ArgumentParser:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--run", required=True, help="실행 이름 (예: trial, main)")
    if with_settings:
        parser.add_argument("--model", dest="jarvis_model", help="자비스 두뇌 (설계 5-5절 전환 시)")
        parser.add_argument("--temperature", dest="jarvis_temperature", type=float)
        parser.add_argument("--effort", dest="reasoning_effort", choices=["low", "medium", "high"])
        parser.add_argument("--collapse-guard", dest="collapse_guard", action="store_const", const=True, default=None,
                            help="메모 붕괴 방지 장치 켜기 (설계 0+ v5 3-4절, 기본 끄기)")
        parser.add_argument("--collapse-ratio", dest="collapse_ratio", type=float,
                            help="붕괴 판단 기준: 새 메모 글자 수 < 이전 × 이 값 (기본 0.7)")
    if with_settings or with_versions:
        add_version_args(parser)
    return parser


def add_version_args(parser: argparse.ArgumentParser) -> None:
    """대본·테스트셋·메모 방식. 실행을 처음 시작할 때 고정되고, 이후 명령에서 다르게 주면 거부된다."""
    parser.add_argument("--script-version", dest="script_version", choices=SCRIPT_VERSIONS,
                        help="대본 버전 (기본 v2)")
    parser.add_argument("--testset-version", dest="testset_version", choices=TESTSET_VERSIONS,
                        help="테스트셋 버전 (기본 v3)")
    parser.add_argument("--memo-variant", dest="memo_variant", choices=MEMO_VARIANTS,
                        help="방식 A의 메모 쓰는 방법 (기본 A)")
    parser.add_argument("--memory-type", dest="memory_type", choices=MEMORY_TYPES,
                        help="기억 구조: A = 요약 메모, M = 한 줄 한 사실 (1단계 설계 v2, 기본 A)")
    parser.add_argument("--m-variant", dest="m_variant", choices=M_VARIANTS,
                        help="기억 M의 방식: M1 = 자비스 추천만 한 것은 저장 안 함, M2 = 저장하고 따로 보여줌 (기본 M1)")
    # 아래는 켜기만 할 수 있다 (주지 않으면 None = 실행에 저장된 값을 그대로 쓴다)
    parser.add_argument("--m-show-date", dest="m_show_date", action="store_const", const=True, default=None,
                        help="기억 M을 보여줄 때 줄마다 적은 날 붙이기 (설계 v6 2-9-1절, 기본 끄기)")
    parser.add_argument("--m-prompt", dest="m_prompt", choices=M_PROMPTS,
                        help="기억 M 메모 지시문: v3 / v4 (1-1 메모 지시문 v5 3절 규칙, 기본 v3)")
    parser.add_argument("--m-pick-pass", dest="m_pick_pass", action="store_const", const=True, default=None,
                        help="고르는 턴 따로 묻기 (메모 지시문 v5 6절, 기본 끄기)")
    parser.add_argument("--m-missing-pass", dest="m_missing_pass", action="store_const", const=True, default=None,
                        help="빠진 것 다시 묻기 (메모 지시문 v5 7절, 기본 끄기)")
    parser.add_argument("--m-jarvis-only-warn", dest="m_jarvis_only_warn", action="store_const", const=True,
                        default=None, help="M2 추천만 한 것 묶음을 경고 제목으로, 날짜 없이 (메모 지시문 v5 5절, 기본 끄기)")
    parser.add_argument("--m-chose-context", dest="m_chose_context", action="store_const", const=True, default=None,
                        help="고른 줄에 그 추천을 부탁한 사용자 말을 붙여 보여주기 (메모 지시문 v7 5-1절, 기본 끄기)")
    parser.add_argument("--m-merge-chose", dest="m_merge_chose", action="store_const", const=True, default=None,
                        help="같은 부탁 턴에서 고른 줄들을 한 줄로 합쳐 보여주기 (기억 진단 v1 A, 기본 끄기)")
    parser.add_argument("--m-request-style", dest="m_request_style", choices=["v1", "v2"],
                        help="고른 줄의 부탁 표시 글: v1 (기본) / v2 (기억 진단 v1 B)")
    parser.add_argument("--m-quote-words", dest="m_quote_words", action="store_const", const=True, default=None,
                        help="근거 검사에 낱말 순서를 무시하는 세 번째 길을 더하기 (기본 끄기)")
    parser.add_argument("--m-evidence-v2", dest="m_evidence_v2", action="store_const", const=True, default=None,
                        help="근거 검사 C2: 1글자 낱말 뺀 낱말 규칙 + 다른 턴에서 찾아 바로잡기 (기본 끄기)")
    parser.add_argument("--memo-model", dest="memo_model", choices=sorted(PRICES),
                        help="기억 M 메모 AI 모델 (기본: 자비스 두뇌와 같음). 대화·퀴즈 답은 바뀌지 않는다")


def settings_overrides(args: argparse.Namespace) -> dict:
    overrides = {
        "script_version": args.script_version,
        "testset_version": args.testset_version,
        "memo_variant": args.memo_variant,
        "memory_type": args.memory_type,
        "m_variant": args.m_variant,
        "m_show_date": args.m_show_date,
        "m_prompt": args.m_prompt,
        "m_pick_pass": args.m_pick_pass,
        "m_missing_pass": args.m_missing_pass,
        "m_jarvis_only_warn": args.m_jarvis_only_warn,
        "m_chose_context": args.m_chose_context,
        "memo_model": args.memo_model,
        "m_merge_chose": args.m_merge_chose,
        "m_request_style": args.m_request_style,
        "m_quote_words": args.m_quote_words,
        "m_evidence_v2": args.m_evidence_v2,
    }
    if hasattr(args, "jarvis_model"):
        overrides.update(
            jarvis_model=args.jarvis_model,
            jarvis_temperature=args.jarvis_temperature,
            reasoning_effort=args.reasoning_effort,
            collapse_guard=args.collapse_guard,
            collapse_ratio=args.collapse_ratio,
        )
    return overrides
