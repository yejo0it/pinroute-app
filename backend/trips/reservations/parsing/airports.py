"""
예약 확인서의 공항 이름 -> IATA 코드 (backend/data/airports.json).

프론트 frontend/src/onboarding/airports.ts의 matchAirports·resolveAirportCode와 같은 규칙이다.
- 이름에 목록의 코드가 '(NRT)'처럼 괄호 안에 있거나 이름이 코드뿐이면 그 공항이다.
- 아니면 공항 이름·별칭으로 찾는다. 라틴 문자는 단어 단위, 한중일 문자는 글자열 단위로 '공항·국제·터미널' 같은 말을 빼고 비교한다.
- 후보가 정확히 하나일 때만 코드를 정한다(없거나 여러 개면 None — 추측하지 않는다).
"""

import re
import unicodedata
from functools import lru_cache

from ...reference_data import load

# 다른 도시의 공항과 이름이 같아 자동으로 정하지 않는 이름(오클랜드: 뉴질랜드 AKL·미국 OAK)
AMBIGUOUS_NAMES = ("오클랜드",)

LATIN_STOPWORDS = {
    "airport", "international", "intl", "int", "terminal", "aeropuerto", "aeroporto", "aeroport", "flughafen",
    "lufthavn", "flygplats", "lentoasema", "luchthaven", "havalimani", "lotnisko", "letiste", "repuloter",
}
CJK_STOPWORDS = re.compile(r"국제공항|여객터미널|터미널|공항|국제|国際空港|国际机场|國際機場|空港|机场|機場|国際|国际|國際|제\d|第\d")
CJK = re.compile(r"[぀-ヿ㐀-鿿가-힯]")
CODE_IN_PARENS = re.compile(r"\(\s*([A-Z]{3})\s*\)")


def latin_key(text):
    """비교용 라틴 문자열: 악센트·문장부호를 없애고 소문자 단어로(공항·국제 같은 말과 숫자·터미널 번호는 뺀다)."""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(char for char in text if not unicodedata.combining(char)).lower().replace("ı", "i")
    text = re.sub(r"['’.]", "", text)
    words = re.split(r"[\W_]+", text)
    return " ".join(word for word in words if word and word not in LATIN_STOPWORDS and not re.fullmatch(r"\d+|t\d", word))


def cjk_key(text):
    """비교용 한중일 문자열: 공백·문장부호·숫자와 '공항·국제·터미널' 같은 말을 뺀다."""
    return re.sub(r"[\W\d_]+", "", CJK_STOPWORDS.sub("", unicodedata.normalize("NFKC", text)))


@lru_cache(maxsize=None)
def airports():
    return tuple(load("airports.json"))


@lru_cache(maxsize=None)
def codes():
    return frozenset(airport["code"] for airport in airports())


@lru_cache(maxsize=None)
def _matchers():
    blocked = {cjk_key(name) for name in AMBIGUOUS_NAMES}
    matchers = []

    def add(code, alias, contains):
        cjk = bool(CJK.search(alias))
        key = cjk_key(alias) if cjk else latin_key(alias)
        if key and not (cjk and key in blocked):
            matchers.append((code, key, cjk, contains))

    for airport in airports():
        for alias in airport.get("aliases") or []:
            add(airport["code"], alias, True)
        for alias in airport.get("exactAliases") or []:
            add(airport["code"], alias, False)
        # 한국어 공항 이름('나리타공항' -> '나리타')은 그 이름만 적혀 있을 때 찾는다.
        add(airport["code"], airport["name"], False)
    return tuple(matchers)


def match_codes(name):
    """공항 이름 -> 후보 코드(문서 순서, 중복 없음)."""
    text = (name or "").strip()
    if not text:
        return []
    written = [text] if re.fullmatch(r"[A-Z]{3}", text) else CODE_IN_PARENS.findall(text)
    found = [code for code in dict.fromkeys(written) if code in codes()]
    if found:
        return found
    latin, cjk = f" {latin_key(text)} ", cjk_key(text)
    for code, key, is_cjk, contains in _matchers():
        if is_cjk:
            hit = key in cjk if contains else cjk == key
        else:
            hit = f" {key} " in latin if contains else latin.strip() == key
        if hit and code not in found:
            found.append(code)
    return found


def resolve_code(name):
    """공항 이름으로 코드를 하나로 정할 수 있을 때만 그 코드."""
    candidates = match_codes(name)
    return candidates[0] if len(candidates) == 1 else None
