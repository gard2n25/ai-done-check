"""1-2 텔레그램 자비스 봇 (1단계 설계 v9 3절). 혁준과 일상 대화를 하고, 기억은 1-1의 M2c를 그대로 쓴다.

    python live/bot.py

- 받기: getUpdates 롱 폴링. .env의 TELEGRAM_CHAT_ID와 같은 chat만 처리한다. 없으면 등록 모드.
- 세션: 혁준 마지막 메시지 뒤 30분 조용 / 혁준 메시지 20개 / /끝 / 봇 종료(Ctrl+C) 중 먼저 오는 것에서 끝난다 (3-4).
  끝나면 memory_m.StructuredMemory.end_session (M2c, 메모 AI 3번 묻기). 실패하면 "정리 대기"로 두고 다음에 다시 한다.
- 데이터는 모두 live/data/ 아래 (저장소에 올라가지 않음). 토큰·키는 화면·기록에 남기지 않는다.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import sys
import threading
import time
import traceback
from pathlib import Path

if __package__ in (None, ""):  # python live/bot.py 로 켤 때
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import CODE_ROOT, korean_date, read_json, write_json  # noqa: E402
from groq_client import ApiError  # noqa: E402
from jarvis import CHAT_MAX_TOKENS  # noqa: E402
from live.costs import BudgetGuard, GuardedClient, SpendMeter, jsonl_records  # noqa: E402
from live.settings import (DATA_DIR, KST, LIVE_DIR, MEMORY_SETTINGS, PROMPT_PATH, LiveRun, LiveSettings,  # noqa: E402
                           load_settings, trial_log_paths)
from live.sensitive import looks_sensitive  # noqa: E402
from live.telegram import TelegramApi, TelegramError, split_text  # noqa: E402
from memory_m import CHOSEN_MARK, StructuredMemory, current_lines, date_prefix  # noqa: E402

DATE_SLOT = "{2026년 12월 1일 월요일}"
TIME_SLOT = "{오후 9시 12분}"
MEMORY_SLOT = "{기억}"

REGISTER_TEXT = "등록 대기 중입니다"
NON_TEXT_TEXT = "지금은 글자만 읽을 수 있어요"
GUARD_TEXT = "이번 달 한도에 거의 다 왔어요. 대화는 기록만 해 둘게요"
ERROR_TEXT = "지금은 답을 만들지 못했어요. 잠시 뒤에 다시 말씀해 주세요"
UNKNOWN_TEXT = "모르는 명령이에요"
START_TEXT = "안녕하세요 혁준님. 편하게 말씀 거세요."
FLAG_NEED_REPLY = "틀린 자비스 메시지에 답장으로 /틀림을 보내 주세요"
FLAG_ASK = "어떤 점이 틀렸나요?"
FLAG_DONE = "표시했어요. 설명을 덧붙이려면 이 메시지에 답장해 주세요"
FLAG_AGAIN = "이미 표시했어요"
NOTE_DONE = "설명을 적어 뒀어요"
FLAG_TYPES = ("자비스 추천", "없던 일", "옛날 것", "까먹음", "기타")  # 설계 3-7 버튼 5개
RESEND_HEAD = "앞의 답을 보내지 못했어요:"
SENSITIVE_TEXT = "카드·주민·계좌 번호처럼 보여서 보내지 않았어요. 필요하면 숫자를 빼고 다시 말씀해 주세요"
SENSITIVE_MARK = "[민감정보로 보여 저장 안 함]"
LOCK_PATH = DATA_DIR / "bot.lock"
STOP_PATH = DATA_DIR / "stop.request"  # 있으면 다음 롱 폴링 뒤 세션 정리하고 끈다 (2026-12-02)
RUNNING_TEXT = "봇이 이미 켜져 있습니다. 다른 터미널의 봇을 먼저 끄세요 (Ctrl+C)."


def korean_time(when: dt.datetime) -> str:
    """"오후 9시 12분" 꼴 (한국 시간). 0시는 오전 12시, 12시는 오후 12시."""
    hour = when.hour % 12 or 12
    return f"{'오전' if when.hour < 12 else '오후'} {hour}시 {when.minute}분"


def load_prompt(path: Path = PROMPT_PATH) -> str:
    template = path.read_text(encoding="utf-8")
    for slot in (DATE_SLOT, TIME_SLOT, MEMORY_SLOT):
        if template.count(slot) != 1:
            raise SystemExit(f"{path.name}에 {slot} 자리가 한 번 있어야 합니다.")
    return template


def system_text(template: str, when: dt.datetime, memory_text: str) -> str:
    """지시문의 날짜·시각·기억 세 자리만 채운다. 기억이 비면 {기억} 자리와 그 앞 빈 줄을 뺀다."""
    text = template.replace(DATE_SLOT, korean_date(when.date().isoformat())).replace(TIME_SLOT, korean_time(when))
    return text.replace(MEMORY_SLOT, memory_text) if memory_text else text.replace("\n\n" + MEMORY_SLOT, "")


class Typing:
    """답을 만드는 동안 typing을 interval초마다 다시 보낸다 (텔레그램 표시는 약 5초 뒤 사라진다).
    with 블록이 끝나면(답을 받았거나 실패) 멈춘다. 보내기 실패는 on_error로 기록만 하고 답하기는 계속한다."""

    def __init__(self, send, interval: float = 4.0, wait=None, on_error=None, join_timeout: float = 5):
        self._send = send
        self._join_timeout = join_timeout  # typing 보내기가 걸려도 답하기를 오래 막지 않게 (2026-11-30)
        self._interval = interval
        self._stop = threading.Event()
        self._wait = wait or (lambda seconds, stop: stop.wait(seconds))
        self._on_error = on_error or (lambda error: None)
        self._thread = threading.Thread(target=self._loop, daemon=True)

    def _send_once(self) -> None:
        try:
            self._send()
        except Exception as error:
            self._on_error(error)

    def _loop(self) -> None:
        while not self._wait(self._interval, self._stop):  # 멈추라는 신호가 오면 True
            self._send_once()

    def __enter__(self):
        self._send_once()  # 첫 번째는 바로 (답이 아주 빨라도 한 번은 간다)
        self._thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self._stop.set()
        self._thread.join(timeout=self._join_timeout)


def command_name(text: str) -> str:
    return text.split()[0].split("@")[0]


class Bot:
    def __init__(self, api, chat_id: int | None, settings: LiveSettings | None = None, data_dir: Path = DATA_DIR,
                 inner_client=None, clock=None, trial_logs=trial_log_paths, prompt_path: Path | None = None,
                 typing_wait=None):
        self.api = api
        self.chat_id = chat_id
        self.data = data_dir
        self.settings = settings or load_settings(data_dir)
        self.clock = clock or (lambda: dt.datetime.now(KST))
        prompt_path = prompt_path or LIVE_DIR / self.settings.prompt_file  # 설정 값 (기본 prompt_v3.txt, 2026-12-02)
        self.template = load_prompt(prompt_path)
        self.prompt_name = prompt_path.stem  # calls.jsonl에 남긴다 (prompt_v1 / prompt_v2 / prompt_v3)
        self._typing_wait = typing_wait  # 시험용 (가짜 시계). None이면 실제로 기다린다
        self.run = LiveRun(data_dir)
        self._errors_lock = threading.Lock()  # errors.jsonl: typing 스레드와 메인 스레드가 함께 쓴다
        self._bad_seen: set[tuple[str, int]] = set()  # 같은 깨진 줄은 한 번만 남긴다
        self.meter = SpendMeter(lambda: [*trial_logs(), self.run.api_log_path], self._bad_line)
        self.client = None
        self.memory = None
        if chat_id is not None:  # 등록 모드에서는 Groq를 쓰지 않는다
            self.client = GuardedClient(inner_client, self.meter, self.settings.budget_guard, self.run.api_log_path,
                                        data_dir / "calls.jsonl", self.clock, self._bad_line,
                                        lambda error: self._error({"error": f"calls_record: {type(error).__name__}"}))
            self.memory = StructuredMemory(self.run, self.client)
        self._seen_chats: set[int] = set()
        self._backup_note_shown = False
        self.state = self._load_state()

    # --- 상태와 기록 ---
    def _load_state(self) -> dict:
        path = self.data / "state.json"
        state = {"offset": None, "next_session": 1, "open": None, "pending": [], "done_upto": 0,
                 "last_backup": None, "last_daily": None, "note_targets": {}, "flagged_buttons": [],
                 "unsent": None}
        if path.exists():
            state.update(read_json(path))
        return state

    def _save_state(self) -> None:
        write_json(self.data / "state.json", self.state)

    def _session_path(self, number: int) -> Path:
        return self.data / "sessions" / f"session_{number:03d}.json"

    def _session(self, number: int) -> dict:
        return read_json(self._session_path(number))

    def _save_session(self, session: dict) -> None:
        write_json(self._session_path(session["session"]), session)

    def _append(self, path: Path, entry: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as out:
            out.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def _error(self, entry: dict) -> None:
        """errors.jsonl 한 줄 (글 내용은 남기지 않는다). 스레드 사이에 잠금."""
        with self._errors_lock:
            self._append(self.data / "errors.jsonl", {"ts": self.clock().isoformat(timespec="seconds"), **entry})

    def _bad_line(self, path: Path, number: int) -> None:
        """깨진 JSONL 줄: 파일 이름·줄 번호만 남긴다 (2026-11-30)."""
        for root in (self.data, CODE_ROOT):
            try:
                name = Path(path).resolve().relative_to(Path(root).resolve()).as_posix()
                break
            except ValueError:
                continue
        else:
            name = Path(path).name
        if (name, number) in self._bad_seen:
            return
        self._bad_seen.add((name, number))
        print(f"깨진 기록 줄 건너뜀: {name} {number}번째 줄", flush=True)
        self._error({"error": "bad_jsonl", "file": name, "line": number})

    def _log(self, when: dt.datetime, speaker: str, text: str, kind: str, message_id=None, reply_to=None,
             session=None, turn=None, **extra) -> None:
        """원문 (설계 3-6): live/data/logs/YYYY-MM-DD.jsonl, 한 줄에 메시지 하나."""
        entry = {"ts": when.isoformat(timespec="seconds"), "session": session, "turn": turn, "speaker": speaker,
                 "text": text, "tg_message_id": message_id, "reply_to_message_id": reply_to, "kind": kind, **extra}
        self._append(self.data / "logs" / f"{when.date().isoformat()}.jsonl", entry)

    def _send(self, text: str, **kwargs) -> list[int]:
        ids = []
        for part in split_text(text, self.settings.message_limit):
            ids.append(self.api.send_message(self.chat_id, part, **kwargs)["message_id"])
            kwargs = {}  # 버튼·답장 대상은 첫 조각에만
        return ids

    def _reply_system(self, when, text: str, kind: str, reply_to=None, **kwargs) -> list[int]:
        ids = self._send(text, **kwargs)
        self._log(when, "system", text, kind, ids[0], reply_to, self.state["open"], tg_message_ids=ids)
        return ids

    def _snapshot_lines(self) -> list[dict]:
        number = self.state["done_upto"]
        path = self.run.memory_dir / "m_history" / f"session_{number:02d}.json"
        return current_lines(read_json(path)["lines"]) if number and path.exists() else []

    # --- 받기 ---
    def poll_once(self) -> None:
        for update in self.api.get_updates(self.state["offset"]):
            try:
                self.handle_update(update)
            except (KeyboardInterrupt, SystemExit):
                raise
            except Exception as error:  # 메시지 하나 때문에 봇이 멈추지 않게. 글 내용은 남기지 않는다
                print(f"메시지 처리 오류 (update {update.get('update_id')}): {type(error).__name__}", flush=True)
                self._error({"update_id": update.get("update_id"), "error": type(error).__name__,
                             "where": traceback.format_exc(limit=3).splitlines()[-3:]})
            self.state["offset"] = update["update_id"] + 1
            self._save_state()
        self.tick()

    def handle_update(self, update: dict) -> None:
        if "message" in update:
            self.handle_message(update["message"])
        elif "callback_query" in update:
            self.handle_callback(update["callback_query"])

    def handle_message(self, message: dict) -> None:
        chat = message["chat"]["id"]
        when = dt.datetime.fromtimestamp(message["date"], KST)
        text = message.get("text")
        if self.chat_id is None:  # 등록 모드 (LLM 호출 없음)
            if chat not in self._seen_chats:
                self._seen_chats.add(chat)
                print(f"등록 모드: chat_id = {chat}", flush=True)
            self.api.send_message(chat, REGISTER_TEXT)
            return
        if chat != self.chat_id:
            self._reject(chat, len(text or ""), "message")
            return
        message_id = message["message_id"]
        reply_to = (message.get("reply_to_message") or {}).get("message_id")
        if text is not None and looks_sensitive(text):  # 카드·주민·계좌 번호처럼 보이면 Groq·원문·세션에 넣지 않는다
            self._log(when, "hyeokjun", SENSITIVE_MARK, "sensitive", message_id, reply_to, self.state["open"])
            self._reply_system(when, SENSITIVE_TEXT, "sensitive", message_id)
        elif text is None:
            kinds = [k for k in ("photo", "sticker", "voice", "video", "video_note", "audio", "document",
                                 "animation", "location", "contact", "poll") if k in message]
            self._log(when, "hyeokjun", "", "non_text", message_id, reply_to, self.state["open"],
                      content_type=kinds[0] if kinds else "other")
            self._reply_system(when, NON_TEXT_TEXT, "non_text", message_id)
        elif reply_to is not None and str(reply_to) in self.state["note_targets"]:
            self._note(when, text, message_id, reply_to)
        elif text.startswith("/"):
            self._command(when, text, message_id, reply_to, message.get("reply_to_message"))
        else:
            self._chat(when, text, message_id, reply_to)

    def _reject(self, chat: int, chars: int, kind: str) -> None:
        self._append(self.data / "rejected.jsonl", {"ts": self.clock().isoformat(timespec="seconds"),
                                                    "chat_id": chat, "chars": chars, "kind": kind})

    # --- 대화 ---
    def _chat(self, when: dt.datetime, text: str, message_id: int, reply_to) -> None:
        if self.state["open"] is not None:
            opened = self._session(self.state["open"])
            last = opened.get("last_user_at") or opened.get("started_at")  # 예전 파일은 last_user_at이 None일 수 있다
            if last is None:  # 시각을 알 수 없는 세션: 이어 붙이지 않고 닫는다 (2026-11-30)
                self.close_session("broken")
            elif when - dt.datetime.fromisoformat(last) >= dt.timedelta(minutes=self.settings.idle_minutes):
                self.close_session("idle")
        if self.state["open"] is None:
            number = self.state["next_session"]
            self.state.update(open=number, next_session=number + 1)
            self._save_session({"session": number, "date": when.date().isoformat(), "status": "open",
                                "started_at": when.isoformat(timespec="seconds"),
                                "last_user_at": when.isoformat(timespec="seconds"),
                                "ended_at": None, "end_reason": None, "memo_error": None, "turns": [],
                                "turn_meta": []})
            self._save_state()
        session = self._session(self.state["open"])
        number, turn = session["session"], len(session["turns"]) + 1
        self._log(when, "hyeokjun", text, "chat", message_id, reply_to, number, turn)

        snapshot = self.state["done_upto"]
        answer, outcome, ids = ERROR_TEXT, "error", []
        try:
            self._resend_unsent(session, when, message_id)
            answer, outcome = self._answer(session, when, text, number, turn, snapshot)
            try:
                ids = self._send(answer)
            except TelegramError as error:  # 답은 만들었는데 보내지 못함: 턴은 남기고 다음 메시지 때 먼저 보낸다
                print(f"답 보내기 실패 (세션 {number} 턴 {turn}): {type(error).__name__}", flush=True)
                self._log(self.clock(), "system", answer, "send_failed", None, message_id, number, turn,
                          snapshot=snapshot, outcome=outcome, error=type(error).__name__)
                if outcome == "ok":
                    self.state["unsent"] = {"session": number, "turn": turn}
                    self._save_state()
            else:
                speaker = "jarvis" if outcome == "ok" else "system"
                self._log(self.clock(), speaker, answer, "chat", ids[0], message_id, number, turn,
                          tg_message_ids=ids, snapshot=snapshot, outcome=outcome)
        finally:  # 뜻밖의 예외가 나도 원문에 남긴 혁준 말은 세션 턴으로도 남긴다 (원문과 세션이 어긋나지 않게)
            # 답하지 못한 턴(지킴이·API 오류): 혁준 말은 남기고 자비스 자리는 빈 글. 안내 글은 원문(system)에만
            session["turns"].append({"user": text, "assistant": answer if outcome == "ok" else ""})
            session["turn_meta"].append({"user_ts": when.isoformat(timespec="seconds"), "user_message_id": message_id,
                                         "reply_message_ids": ids, "snapshot": snapshot, "outcome": outcome,
                                         "sent": bool(ids)})
            session["last_user_at"] = when.isoformat(timespec="seconds")
            self._save_session(session)
        if len(session["turns"]) >= self.settings.max_user_messages:
            self.close_session("count")

    def _resend_unsent(self, current: dict, when: dt.datetime, message_id: int) -> None:
        """보내지 못한 자비스 답이 있으면 "앞의 답을 보내지 못했어요:"와 함께 한 번만 보낸다 (다시 실패해도 그만)."""
        unsent = self.state.get("unsent")
        if not unsent:
            return
        self.state["unsent"] = None
        self._save_state()
        same = unsent["session"] == current["session"]
        session = current if same else self._session(unsent["session"])
        index = unsent["turn"] - 1
        if index >= len(session["turns"]) or not session["turns"][index]["assistant"]:
            return
        meta = session["turn_meta"][index]
        text = f"{RESEND_HEAD}\n{session['turns'][index]['assistant']}"
        try:
            ids = self._send(text)
        except TelegramError as error:
            self._log(self.clock(), "system", "", "resend_failed", None, message_id, unsent["session"],
                      unsent["turn"], error=type(error).__name__)
            return
        self._log(self.clock(), "jarvis", text, "resent", ids[0], meta.get("user_message_id"), unsent["session"],
                  unsent["turn"], tg_message_ids=ids, snapshot=meta.get("snapshot"), outcome="ok")
        meta["resent_message_ids"] = ids
        if not same:
            self._save_session(session)

    def _answer(self, session: dict, when: dt.datetime, text: str, number: int, turn: int, snapshot: int):
        """(답, 결과). 결과: ok / guard (지킴이, 호출 0) / error (API 실패)."""
        if self.client.over_budget():
            return GUARD_TEXT, "guard"
        with Typing(lambda: self.api.send_chat_action(self.chat_id, "typing"), self.settings.typing_interval,
                    self._typing_wait, self._typing_error):
            return self._generate(session, when, text, number, turn, snapshot)

    def _typing_error(self, error: Exception) -> None:
        self._error({"error": f"typing: {type(error).__name__}"})

    def _generate(self, session: dict, when: dt.datetime, text: str, number: int, turn: int, snapshot: int):
        memory_text = self.memory.context_for_turn(text, snapshot + 1)  # 마지막으로 정리한 세션 뒤의 기억
        history = []
        for past in session["turns"]:
            history.append({"role": "user", "content": past["user"]})
            if past["assistant"]:  # 답하지 못한 턴은 자비스 자리를 넣지 않는다
                history.append({"role": "assistant", "content": past["assistant"]})
        messages = [{"role": "system", "content": system_text(self.template, when, memory_text)}, *history,
                    {"role": "user", "content": text}]
        settings = MEMORY_SETTINGS  # 모델·온도는 1-1과 같다. 추론 강도만 대화 답 설정 (2026-12-02, 메모 AI는 low 그대로)
        self.client.snapshot, self.client.session, self.client.prompt = snapshot, number, self.prompt_name
        try:
            completion = self.client.complete(tag=f"chat live s{number:02d} t{turn}", model=settings.jarvis_model,
                                              messages=messages, temperature=settings.jarvis_temperature,
                                              max_tokens=CHAT_MAX_TOKENS,
                                              reasoning_effort=self.settings.chat_reasoning_effort)
        except BudgetGuard:
            return GUARD_TEXT, "guard"
        except ApiError as error:
            print(f"대화 답 실패 (세션 {number} 턴 {turn}): {type(error).__name__}", flush=True)
            return ERROR_TEXT, "error"
        answer = (completion.content or "").strip()
        if not answer:  # 빈 메시지를 보내지 않는다 (2026-12-02). 내용 원문은 찍지 않는다
            print(f"대화 답 비었음 (세션 {number} 턴 {turn})", flush=True)
            self._error({"error": "empty_chat_reply", "session": number, "turn": turn})
            return ERROR_TEXT, "error"
        return answer, "ok"

    # --- 세션 정리 ---
    def tick(self) -> None:
        """30분 조용 확인 (롱 폴링 한 번마다, 최대 50초 간격)."""
        if self.state["open"] is None:
            return
        last = self._session(self.state["open"])["last_user_at"]
        if last and self.clock() - dt.datetime.fromisoformat(last) >= dt.timedelta(minutes=self.settings.idle_minutes):
            self.close_session("idle")

    def close_session(self, reason: str) -> None:
        number = self.state["open"]
        if number is None:
            return
        session = self._session(number)
        session.update(status="pending", ended_at=self.clock().isoformat(timespec="seconds"), end_reason=reason)
        self._save_session(session)
        self.state["open"] = None
        self.state["pending"].append(number)
        self._save_state()
        self.process_pending()

    def process_pending(self) -> None:
        """정리 대기 세션을 번호 순서대로 정리한다. 앞 세션이 실패하면 뒤 세션도 기다린다 (기억은 앞 스냅숏 위에 쌓이므로)."""
        while self.state["pending"]:
            number = self.state["pending"][0]
            session = self._session(number)
            if not session["turns"]:  # 빈 세션: 메모 AI를 부르지 않고 닫는다. 기억은 앞 세션 그대로 이어 받는다
                self._empty_snapshot(number, session["date"])
                session.update(status="done", memo_error=None, empty=True)
                self._save_session(session)
                self.state["pending"].pop(0)
                self.state["done_upto"] = number
                self._save_state()
                print(f"[세션 {number}] 빈 세션: 메모 AI 없이 닫음", flush=True)
                continue
            if self.client.over_budget():
                print(f"[세션 {number}] 정리 대기: 이번 달 지킴이 기준을 넘음", flush=True)
                break
            self.client.snapshot, self.client.session, self.client.prompt = number - 1, number, None
            turns = [{"user": t["user"], "assistant": t["assistant"]} for t in session["turns"]]
            try:
                self.memory.end_session(number, session["date"], turns)
            except Exception as error:  # API 오류·한도·그 밖: 다음에 다시 한다. 대화는 계속 받는다
                session["memo_error"] = type(error).__name__
                self._save_session(session)
                print(f"[세션 {number}] 정리 대기: {type(error).__name__}", flush=True)
                break
            session.update(status="done", memo_error=None)
            self._save_session(session)
            self.state["pending"].pop(0)
            self.state["done_upto"] = number
            self._save_state()
            print(f"[세션 {number}] 정리 완료 (기억 {len(self._snapshot_lines())}줄)", flush=True)
        self.daily_and_backup()

    def _empty_snapshot(self, number: int, date: str) -> None:
        """빈 세션의 스냅숏: 앞 세션 줄을 그대로 옮긴다 (다음 세션 메모 AI와 대화가 이 스냅숏 위에서 본다)."""
        history = self.run.memory_dir / "m_history"
        path = history / f"session_{number:02d}.json"
        if path.exists():
            return
        previous = history / f"session_{number - 1:02d}.json"
        before = read_json(previous) if number > 1 and previous.exists() else {"lines": [], "next_id": 0}
        write_json(path, {"session": number, "date": date, "variant": MEMORY_SETTINGS.m_variant,
                          "next_id": before["next_id"], "lines": before["lines"], "empty": True,
                          "json_attempts": 0, "json_failed": False, "ops_total": 0, "ops_applied": 0,
                          "ops_dropped": {}})

    def startup(self) -> None:
        """켤 때: 정리 대기 세션 다시 정리, 꺼지기 전 열린 세션이 30분 넘었으면 정리, 하루 기록·백업."""
        self.process_pending()
        self.tick()
        self.daily_and_backup()

    def shutdown(self) -> None:
        """Ctrl+C: 열린 세션을 정리하고 끝낸다."""
        self.close_session("shutdown")

    def daily_and_backup(self) -> None:
        now = self.clock()
        today = now.date().isoformat()
        if self.state["last_daily"] != today:  # 설계 3-11: 날마다 기억 줄 수 (그날 처음 켤 때·자정 뒤 첫 정리 때)
            self._append(self.data / "daily.jsonl", {"date": today, "ts": now.isoformat(timespec="seconds"),
                                                     "current_lines": len(self._snapshot_lines()),
                                                     "done_upto": self.state["done_upto"],
                                                     "pending": list(self.state["pending"])})
            self.state["last_daily"] = today
            self._save_state()
        if self.state["last_backup"] == today:
            return
        if not self.settings.backup_dir:
            if not self._backup_note_shown:
                print("백업 건너뜀: live/data/settings.json의 backup_dir이 비어 있음", flush=True)
                self._backup_note_shown = True
            return
        target = Path(self.settings.backup_dir) / today
        try:
            shutil.copytree(self.data, target, dirs_exist_ok=True)
        except OSError as error:  # 예: Google Drive 앱이 꺼져 G: 드라이브가 없음. 봇은 계속, 다음 정리 때 다시
            print(f"백업 실패: {type(error).__name__}", flush=True)
            self._error({"error": f"backup: {type(error).__name__}"})
            return
        self.state["last_backup"] = today
        self._save_state()
        print(f"백업: {target}", flush=True)

    # --- 명령어 (대화 턴이 아니다. 메모 AI·자비스 대화 기록에 넣지 않는다) ---
    def _command(self, when, text: str, message_id: int, reply_to, replied: dict | None) -> None:
        name = command_name(text)
        self._log(when, "hyeokjun", text, "command", message_id, reply_to, self.state["open"])
        if name == "/start":  # 텔레그램이 봇을 처음 열 때 보낸다. LLM 호출 없음
            self._reply_system(when, START_TEXT, "command", message_id)
        elif name == "/기억":
            self._reply_system(when, self._memory_text(), "command", message_id)
        elif name == "/틀림":
            target = self._jarvis_message(reply_to) if reply_to is not None else None
            if target is None:
                self._reply_system(when, FLAG_NEED_REPLY, "command", message_id)
                return
            keyboard = {"inline_keyboard": [[{"text": label, "callback_data": f"f:{reply_to}:{index}"}]
                                            for index, label in enumerate(FLAG_TYPES)]}
            self._reply_system(when, FLAG_ASK, "command", message_id, reply_markup=keyboard)
        elif name == "/끝":
            had_open = self.state["open"] is not None
            self.close_session("command")
            lines = len(self._snapshot_lines())
            if self.state["pending"]:
                answer = f"정리하지 못해서 정리 대기로 두었어요. 다음에 다시 할게요 (기억 {lines}줄)"
            elif had_open:
                answer = f"정리했어요 (기억 {lines}줄)"
            else:
                answer = f"정리할 대화가 없어요 (기억 {lines}줄)"
            self._reply_system(when, answer, "command", message_id)
        elif name == "/비용":
            spent = self.client.spend()
            month = self.clock().month
            answer = (f"이번 달({month}월) 사용액 추정: ${spent:.4f}\n"
                      f"한도 ${self.settings.budget_limit:g}, 지킴이 기준 ${self.settings.budget_guard:g} "
                      f"(넘으면 답하지 않고 기록만 해요)\n로컬 기록 추정, 정확한 값은 Groq 콘솔")
            self._reply_system(when, answer, "command", message_id)
        else:
            self._reply_system(when, UNKNOWN_TEXT, "command", message_id)

    def _memory_text(self) -> str:
        lines = self._snapshot_lines()
        rows = []
        for line in lines:
            mark = CHOSEN_MARK if line["source"] == "user_chose" else (
                " (자비스 추천만)" if line["source"] == "jarvis_only" else "")
            rows.append(f"{line['id']}. {date_prefix(line['date'])}[{line['kind']}] {line['text']}{mark}")
        head = f"지금 기억 {len(lines)}줄 (세션 {self.state['done_upto']}까지 정리)"
        if self.state["pending"]:
            head += f", 정리 대기 세션 {len(self.state['pending'])}개"
        return "\n".join([head, *rows]) if rows else head + "\n아직 기억이 없어요"

    def _jarvis_message(self, message_id: int) -> dict | None:
        for path in sorted((self.data / "logs").glob("*.jsonl"), reverse=True):
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            for entry in jsonl_records(lines, path, self._bad_line):
                if entry.get("speaker") == "jarvis" and message_id in entry.get("tg_message_ids", []):
                    return entry
        return None

    def handle_callback(self, query: dict) -> None:
        message = query.get("message") or {}
        chat = (message.get("chat") or {}).get("id")
        if self.chat_id is None:
            return
        if chat != self.chat_id:
            self._reject(chat, len(query.get("data") or ""), "callback")
            return
        data = query.get("data") or ""
        parts = data.split(":")
        if (len(parts) != 3 or parts[0] != "f" or not parts[1].isdigit() or not parts[2].isdigit()
                or int(parts[2]) >= len(FLAG_TYPES)):
            self.api.answer_callback_query(query["id"])
            return
        button_message = message.get("message_id")
        if button_message in self.state["flagged_buttons"]:
            self.api.answer_callback_query(query["id"], FLAG_AGAIN)
            return
        target_id, flag_type = int(parts[1]), FLAG_TYPES[int(parts[2])]
        target = self._jarvis_message(target_id) or {}
        now = self.clock()
        self._log(now, "hyeokjun", flag_type, "flag", button_message, target_id, self.state["open"],
                  flag={"target_message_id": target_id, "target_session": target.get("session"),
                        "target_turn": target.get("turn"), "type": flag_type,
                        "snapshot_then": target.get("snapshot"), "snapshot_now": self.state["done_upto"]})
        self.state["flagged_buttons"].append(button_message)
        self._save_state()
        self.api.answer_callback_query(query["id"], "표시했어요")
        try:
            self.api.remove_buttons(self.chat_id, button_message)
        except TelegramError:
            pass
        ids = self._reply_system(now, FLAG_DONE, "flag", target_id)
        self.state["note_targets"][str(ids[0])] = target_id
        self._save_state()

    def _note(self, when, text: str, message_id: int, reply_to: int) -> None:
        target = self.state["note_targets"][str(reply_to)]
        self._log(when, "hyeokjun", text, "note", message_id, reply_to, self.state["open"],
                  flag_target_message_id=target)
        self._reply_system(when, NOTE_DONE, "note", message_id)


def pid_alive(pid: int) -> bool:
    """그 PID의 프로세스가 살아 있는가. Windows에서 os.kill(pid, 0)은 프로세스를 끝내 버리므로 쓰지 않는다."""
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ctypes.get_last_error() == 5  # 권한 없음 = 프로세스는 있다
        try:
            code = ctypes.c_ulong()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return True
            return code.value == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def acquire_lock(path: Path) -> bool:
    """잠금 파일(PID 기록)을 만든다. 이미 있고 그 PID가 살아 있으면 False. 죽어 있으면 지우고 새로 만든다."""
    path.parent.mkdir(parents=True, exist_ok=True)
    for _ in range(2):
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            try:
                pid = int(path.read_text(encoding="utf-8").strip())
            except (OSError, ValueError):
                pid = 0
            if pid_alive(pid):
                return False
            path.unlink(missing_ok=True)
            continue
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            out.write(str(os.getpid()))
        return True
    return False


def release_lock(path: Path) -> None:
    """내 PID가 적힌 잠금 파일만 지운다."""
    try:
        if path.read_text(encoding="utf-8").strip() == str(os.getpid()):
            path.unlink()
    except OSError:
        pass


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    if not acquire_lock(LOCK_PATH):  # 두 번 실행 막기 (.env를 읽기 전에)
        print(RUNNING_TEXT, flush=True)
        return 1
    try:
        return _run()
    finally:
        release_lock(LOCK_PATH)


def _run() -> int:
    from dotenv import load_dotenv

    load_dotenv(CODE_ROOT / ".env", override=True)  # 값은 화면에 내지 않는다
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        raise SystemExit("TELEGRAM_BOT_TOKEN이 .env에 없습니다. 넣은 뒤 다시 켜 주세요.")
    raw_chat = (os.environ.get("TELEGRAM_CHAT_ID") or "").strip()
    chat_id = int(raw_chat) if raw_chat else None
    settings = load_settings()
    api = TelegramApi(token, settings.poll_timeout)
    inner = None
    if chat_id is not None:
        from groq_client import GroqClient

        inner = GroqClient(LiveRun())
    bot = Bot(api, chat_id, settings, inner_client=inner)
    if chat_id is None:
        print("등록 모드: TELEGRAM_CHAT_ID가 없습니다. 봇에게 아무 말이나 보내면 chat_id가 여기에 나옵니다.", flush=True)
    else:
        print("자비스 봇을 켰습니다. 끌 때는 Ctrl+C (열린 세션을 정리한 뒤 끝납니다).", flush=True)
        bot.startup()
    return serve(bot, chat_id)


class StopRequested(KeyboardInterrupt):
    """정지 요청 파일: Ctrl+C와 같은 길로 끝낸다."""


def serve(bot: Bot, chat_id: int | None, stop_path: Path | None = None, sleep=time.sleep) -> int:
    """롱 폴링 반복. Ctrl+C 또는 정지 요청 파일(live/data/stop.request)이 있으면 열린 세션을 정리하고 끝낸다.

    정지 요청 파일은 poll_once가 끝날 때마다 본다 (롱 폴링 때문에 최대 약 50초 늦을 수 있다, 2026-12-02).
    """
    stop_path = stop_path or STOP_PATH
    if stop_path.exists():  # 예전 요청 때문에 켜자마자 꺼지지 않게
        stop_path.unlink(missing_ok=True)
        print("켤 때 남아 있던 정지 요청 파일을 지웠습니다.", flush=True)
    try:
        while True:
            try:
                bot.poll_once()
            except TelegramError as error:
                print(f"텔레그램 오류: {error}. 5초 뒤 다시", flush=True)
                sleep(5)
            if stop_path.exists():
                stop_path.unlink(missing_ok=True)
                print("정지 요청 파일을 보고 끕니다", flush=True)
                raise StopRequested
    except KeyboardInterrupt:
        if chat_id is not None:
            print("끄는 중: 열린 세션 정리", flush=True)
            bot.shutdown()
        print("꺼졌습니다.", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
