"""
예약 정보로 여행을 만들 때, 사용자가 위치를 고르지 않은 숙소의 좌표를 찾는다(지도 마커·이동 구간에 필요하다).

- 화면의 숙소 검색과 같은 경로(Google Places 자동완성 → 상세)를 서버가 숙소마다 한 번 쓴다. 숙소 이름과 여행 도시만 보낸다.
- 여행 도시 주변의 숙소 중 이름이 맞는 곳이 하나로 정해질 때만 연결한다. 비슷한 이름(다른 지점)은 추측하지 않는다.
- 부가 정보라 실패하거나 늦으면 위치 없이 저장한다(여행 만들기를 막지 않는다).
"""

import re
import unicodedata
import uuid
from concurrent.futures import ThreadPoolExecutor, wait

from .. import cities, places

MAX_WORKERS = 5
TOTAL_SECONDS = 6  # 화면의 요청 제한(10초) 안에 끝나야 한다.
# 한쪽 이름이 다른 쪽에 들어 있을 때 같은 숙소로 보는 길이 비율('○○ 호텔'과 '○○ 호텔 ○○점'을 가른다)
SIMILAR_RATIO = 0.7

_HANGUL = re.compile(r"[가-힣]")
_LOCAL_LANGUAGES = {"JP": "ja", "CN": "zh-CN", "TW": "zh-TW", "HK": "zh-HK"}


def _clean(name):
    """괄호 속 다른 언어 표기·안내를 뺀 이름(괄호뿐이면 그대로)"""
    return re.sub(r"\s*[(\[（【][^)\]）】]*[)\]）】]", "", name).strip() or name


def _key(name):
    return "".join(ch for ch in unicodedata.normalize("NFKC", _clean(name)).casefold() if ch.isalnum())


def _language(name, city):
    """검색 결과 이름을 예약서의 이름과 견줄 수 있도록 같은 언어로 받는다."""
    if _HANGUL.search(name):
        return "ko"
    if name.isascii():
        return "en"
    return _LOCAL_LANGUAGES.get(city["country"], "en" if not re.search(r"[぀-ヿ一-鿿]", name) else "ko")


def _match(name, candidates):
    """이름이 맞는 후보가 하나뿐이면 그 후보, 없거나 여럿이면 None"""
    key = _key(name)
    if not key:
        return None
    keyed = [(candidate, _key(candidate["name"])) for candidate in candidates]
    exact = [candidate for candidate, other in keyed if other == key]
    if exact:
        return exact[0] if len(exact) == 1 else None
    similar = [
        candidate for candidate, other in keyed
        if other and (key in other or other in key) and min(len(key), len(other)) >= SIMILAR_RATIO * max(len(key), len(other))
    ]
    return similar[0] if len(similar) == 1 else None


def find(name, city_code):
    """숙소 이름 + 여행 도시 -> {place_id, address, latitude, longitude, phone}. 하나로 정해지지 않으면 None."""
    city = cities.get_city(city_code)
    if not city:
        return None  # 도시를 모르면 근처 숙소인지 확인할 수 없다.
    session = str(uuid.uuid4())
    try:
        candidates = places.autocomplete_places(
            _clean(name), session, city_code=city_code, kind="hotel", language=_language(_clean(name), city)
        )
        match = _match(name, candidates)
        detail = match and places.hotel_details(match["place_id"], session)
    except places.PlacesError:
        return None
    return detail if detail and detail["latitude"] is not None and detail["longitude"] is not None else None


def find_all(queries):
    """[(숙소 이름, 도시 키)] -> {(이름, 도시 키): 위치}. 같은 숙소는 한 번만, 동시에 찾고 제한 시간 안에 끝난 것만 쓴다."""
    queries = list(dict.fromkeys(queries))
    if not queries:
        return {}
    pool = ThreadPoolExecutor(max_workers=MAX_WORKERS)
    try:
        jobs = {pool.submit(find, *query): query for query in queries}
        done, _ = wait(jobs, timeout=TOTAL_SECONDS)
        return {jobs[job]: job.result() for job in done if job.result()}
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
