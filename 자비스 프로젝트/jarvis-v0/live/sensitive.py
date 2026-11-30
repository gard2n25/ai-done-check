"""민감정보로 보이는 숫자 찾기 (2026-11-30). 보이면 봇은 그 메시지를 Groq·원문·세션에 넣지 않는다.

- 카드번호: 13~19자리 숫자 (사이에 공백·- 허용), Luhn 검사 통과
- 주민등록번호 꼴: 6자리-7자리
- 계좌번호로 보이는 긴 숫자열: 10자리 이상 연속. 전화번호 꼴·날짜 꼴·금액(앞에 $·₩, 뒤에 원·만·억 등)은 뺀다
"""
from __future__ import annotations

import re

CARD = re.compile(r"(?<!\d)\d(?:[ -]?\d){12,18}(?!\d)")
RESIDENT = re.compile(r"(?<!\d)\d{6}-\d{7}(?!\d)")
LONG = re.compile(r"(?<![\d.,])\d{10,}(?![\d.,])")
PHONE = re.compile(r"^(?:01[016789]\d{7,8}|02\d{7,8}|0[3-6][1-5]\d{7,8}|070\d{8}|050\d{8,9})$")
DATE = re.compile(r"^(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])(?:\d{2}){0,3}$")  # 날짜(+시분초)
MONEY_AFTER = re.compile(r"^\s*(?:원|만|억|천|조|달러|불|엔|위안|유로|won|krw|usd)", re.I)
MONEY_BEFORE = re.compile(r"[$₩￦]\s*$")


def luhn_ok(digits: str) -> bool:
    total = 0
    for index, ch in enumerate(reversed(digits)):
        n = int(ch)
        if index % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


def looks_sensitive(text: str) -> bool:
    for match in CARD.finditer(text):
        digits = re.sub(r"\D", "", match.group())
        if 13 <= len(digits) <= 19 and luhn_ok(digits):
            return True
    if RESIDENT.search(text):
        return True
    for match in LONG.finditer(text):
        run = match.group()
        if PHONE.match(run) or DATE.match(run):
            continue
        if MONEY_AFTER.match(text[match.end():]) or MONEY_BEFORE.search(text[:match.start()]):
            continue
        return True
    return False
