"""봇 설정 값, 데이터 폴더 경로, 기억 M2c 설정.

- 숫자(30분·20개 등)는 LiveSettings 기본값이고, live/data/settings.json 이 있으면 그 값이 덮어쓴다.
  (settings.json은 live/data/ 아래라 저장소에 올라가지 않는다. 백업 경로처럼 내 컴퓨터 경로를 여기 적는다.)
- 기억은 1-1 M2c와 같은 config.Settings 를 쓴다 (설계 v9 3-3절, RUNNING.md의 M2c 명령과 같은 설정).
"""
from __future__ import annotations

import datetime as dt
import json
from dataclasses import dataclass, fields, replace
from pathlib import Path

from config import CODE_ROOT, Settings

LIVE_DIR = Path(__file__).resolve().parent
DATA_DIR = LIVE_DIR / "data"
PROMPT_PATH = LIVE_DIR / "prompt_v1.txt"  # 대화 지시문 v1 (지우지 않음)
KST = dt.timezone(dt.timedelta(hours=9), "KST")

# RUNNING.md M2c 명령: --memory-type M --m-variant M2 --m-prompt v4 --m-show-date --m-pick-pass
#                       --m-missing-pass --m-jarvis-only-warn --m-chose-context
# 두뇌(gpt-oss-20b, temperature 0.3, 추론 low)는 Settings 기본값 그대로 (1-1과 같음).
M2C = dict(memory_type="M", m_variant="M2", m_prompt="v4", m_show_date=True, m_pick_pass=True,
           m_missing_pass=True, m_jarvis_only_warn=True, m_chose_context=True)
# 봇에만 더 켜는 것 (2026-11-29): A = 같은 부탁에서 고른 줄 합쳐 보여주기, C2 = 근거 검사 v2.
# m_request_style은 v1(기본), m_quote_words는 끔. M2C(1-1 M2c 명령과 같음)는 바꾸지 않는다.
BOT_EXTRA = dict(m_merge_chose=True, m_evidence_v2=True)
MEMORY_SETTINGS = replace(Settings(), **M2C, **BOT_EXTRA)


@dataclass(frozen=True)
class LiveSettings:
    idle_minutes: int = 30  # 혁준 마지막 메시지 뒤 이만큼 조용하면 세션 끝 (설계 3-4 (가))
    max_user_messages: int = 20  # 이번 세션 혁준 메시지가 이만큼이면 세션 끝
    poll_timeout: int = 50  # getUpdates 롱 폴링 초
    budget_guard: float = 18.0  # 이번 달 사용액이 이것을 넘으면 Groq를 부르지 않는다 (설계 3-11, 2026-11-28 $9→$18)
    budget_limit: float = 20.0  # /비용에 보여주는 한도 (Groq 콘솔 Spend Limits, 2026-11-28 $10→$20)
    backup_dir: str = ""  # 비어 있으면 백업을 건너뛴다 (설계 3-6 ★5)
    message_limit: int = 4096  # 텔레그램 한 메시지 글자 수 한도
    typing_interval: float = 4.0  # 답을 만드는 동안 typing을 다시 보내는 간격 (초)
    # live/ 아래 대화 지시문 파일. 2026-12-02 v2 → v3 (1-2 대화 지시문 v3). prompt_v1·v2.txt는 남아 있다
    prompt_file: str = "prompt_v3.txt"
    # 대화 답 호출만의 추론 강도. 2026-12-02 low → medium (1-2 대화 지시문 v3 3절).
    # 메모 AI는 MEMORY_SETTINGS.reasoning_effort("low", 1-1 M2c와 같음) 그대로
    chat_reasoning_effort: str = "medium"


def load_settings(data_dir: Path = DATA_DIR) -> LiveSettings:
    path = data_dir / "settings.json"
    if not path.exists():
        return LiveSettings()
    saved = json.loads(path.read_text(encoding="utf-8"))
    known = {f.name for f in fields(LiveSettings)}
    unknown = set(saved) - known
    if unknown:
        raise SystemExit(f"live/data/settings.json에 모르는 설정이 있습니다: {sorted(unknown)}")
    return replace(LiveSettings(), **saved)


class LiveRun:
    """memory_m.StructuredMemory·groq_client.GroqClient가 쓰는 config.Run 자리를 맡는다 (경로만 live/data/로).

    - 기억: live/data/memory/m_history/session_NN.json, m_store.json, m_ops.jsonl
    - Groq 원문 기록: live/data/api_calls.jsonl, system_prompts.jsonl
    """

    name = "live"

    def __init__(self, data_dir: Path = DATA_DIR, settings: Settings = MEMORY_SETTINGS):
        self.settings = settings
        self.memory_dir = data_dir / "memory"
        self.logs_dir = data_dir / "memory"  # m_ops.jsonl도 기억 폴더에 (설계 3-6)
        self.api_log_path = data_dir / "api_calls.jsonl"
        self.system_prompt_log_path = data_dir / "system_prompts.jsonl"


def trial_log_paths() -> list[Path]:
    """1-1 시험의 Groq 원문 기록 (비용 지킴이가 더한다)."""
    return sorted((CODE_ROOT / "logs").glob("*/api_calls.jsonl"))
