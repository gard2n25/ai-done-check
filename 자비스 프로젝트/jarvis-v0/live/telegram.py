"""텔레그램 Bot API를 requests로 직접 부른다 (새 패키지 없음, 롱 폴링).

토큰은 URL 안에만 들어간다. requests 오류 글에는 URL이 들어갈 수 있으므로 오류는 종류 이름만 밖으로 낸다.
"""
from __future__ import annotations

import requests

API = "https://api.telegram.org/bot{token}/{method}"


class TelegramError(RuntimeError):
    """텔레그램 호출 실패. 글에는 토큰이 들어가지 않는다."""


class TelegramApi:
    def __init__(self, token: str, poll_timeout: int = 50):
        self._token = token
        self._poll_timeout = poll_timeout

    def _call(self, method: str, params: dict, timeout: float = 30):
        try:
            response = requests.post(API.format(token=self._token, method=method), json=params, timeout=timeout)
        except requests.RequestException as error:
            raise TelegramError(f"{method}: {type(error).__name__}") from None
        try:
            body = response.json()
        except ValueError:
            raise TelegramError(f"{method}: HTTP {response.status_code}") from None
        if not body.get("ok"):
            raise TelegramError(f"{method}: HTTP {response.status_code} {str(body.get('description', ''))[:200]}")
        return body["result"]

    def get_updates(self, offset: int | None) -> list[dict]:
        params = {"timeout": self._poll_timeout, "allowed_updates": ["message", "callback_query"]}
        if offset is not None:
            params["offset"] = offset
        return self._call("getUpdates", params, timeout=self._poll_timeout + 15)

    def send_message(self, chat_id: int, text: str, reply_markup: dict | None = None,
                     reply_to_message_id: int | None = None) -> dict:
        params = {"chat_id": chat_id, "text": text}  # parse_mode 없음 (일반 글자)
        if reply_markup:
            params["reply_markup"] = reply_markup
        if reply_to_message_id:
            params["reply_parameters"] = {"message_id": reply_to_message_id, "allow_sending_without_reply": True}
        return self._call("sendMessage", params)

    def send_chat_action(self, chat_id: int, action: str = "typing") -> None:
        self._call("sendChatAction", {"chat_id": chat_id, "action": action}, timeout=10)

    def answer_callback_query(self, callback_query_id: str, text: str = "") -> None:
        self._call("answerCallbackQuery", {"callback_query_id": callback_query_id, "text": text})

    def remove_buttons(self, chat_id: int, message_id: int) -> None:
        self._call("editMessageReplyMarkup", {"chat_id": chat_id, "message_id": message_id,
                                              "reply_markup": {"inline_keyboard": []}})


def utf16_len(text: str) -> int:
    """텔레그램은 글자 수를 UTF-16 단위로 센다 (이모지는 2)."""
    return len(text.encode("utf-16-le")) // 2


def split_text(text: str, limit: int = 4096) -> list[str]:
    """한 메시지 한도를 넘으면 나눈다. 되도록 줄바꿈에서, 없으면 공백에서, 그것도 없으면 한도에서 자른다."""
    parts = []
    rest = text
    while utf16_len(rest) > limit:
        cut = 0
        units = 0
        for index, ch in enumerate(rest):  # limit 단위 안에 들어가는 가장 긴 앞부분
            units += 2 if ord(ch) > 0xFFFF else 1
            if units > limit:
                break
            cut = index + 1
        head = rest[:cut]
        for sep in ("\n", " "):
            at = head.rfind(sep)
            if at > 0:
                head = head[:at + 1]
                break
        parts.append(head.rstrip("\n") or head)
        rest = rest[len(head):]
    if rest or not parts:
        parts.append(rest)
    return parts
