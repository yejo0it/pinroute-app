"""
일정 카드 사이 이동 구간 상세(여행 상세의 '이동 경로' 표시). 방문 순서는 정하지 않고, 저장된 순서의 이어지는 카드 사이를 계산한다.

구간마다 한 가지 수단만 고른다:
1. 도보 20분 이하(Google Routes 도보) → 도보
2. 일본 → NAVITIME 대중교통(노선·승하차역·시각·요금). 월 500건 무료 한도 때문에 처음에는 '상세 경로 확인하기'(lazy)로만 두고,
   사용자가 그 구간을 펼칠 때 그 구간 하나만 조회한다(load_transit_leg). 조회할 수 없으면(한도·장애·키 없음) 아래 3과
   Google 지도 대중교통 경로 링크(maps_url)를 준다.
   그 밖의 지원 지역 → Google Routes 대중교통(노선·승하차 정류장·정류장 수)
3. 대중교통 정보가 없으면 자동차(택시) 이동 시간, 그것도 없으면 도보, 모두 없으면 '경로 없음'
이동 시간·노선은 Google·NAVITIME이 돌려준 값만 쓰고, 정보가 없으면 만들어 채우지 않는다.

출발 시각: 일반 일정은 정한 시간(또는 예상 도착) + 체류 시간이다. 등록된 가는 편 항공편 다음 구간은 도착 공항의 현지 도착 일시다
(카드의 time은 출발 공항 기준 출발 시각이라 쓰지 않는다). 도착 일시를 모르면 출발 시각으로 대신하지 않고 '시각 모름'으로 둔다.

비용·약관: 구간 결과는 DB에 저장하지 않고 서버 메모리에 짧게(ROUTES_CACHE_TTL_SECONDS) 캐시한다. 호출 수는 기존 한도
(Google 요소 수·NAVITIME 호출 수)를 함께 쓰며, 한도에 닿으면 남은 구간은 도보/자동차 또는 '경로 없음'으로 보인다.
"""

import re
import threading
from contextlib import contextmanager
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from django.conf import settings
from django.core.cache import cache
from django.db import DatabaseError

from . import routes
from . import transit as navitime
from .itinerary_planner import entry_point, exit_point, stay_minutes
from .line_names import korean_line_and_type
from .station_names import (
    display_station,
    korean_company,
    korean_gateway,
    korean_station,
    normalize,
    station_labels,
)

WALK_ONLY_MAX_MIN = 20  # 이 시간 이하면 도보만 보여준다
DEFAULT_LINE_COLOR = "#64748b"
NOT_FOUND = "not_found"
DEFAULT_DEPART_MIN = 11 * 60  # 출발 시각을 모르면 시간표 조회에 쓰는 대표 시각(표시하지 않음)


def format_distance(meters):
    return f"{round(meters / 10) * 10}m" if meters < 1000 else f"{meters / 1000:.1f}km"


def _hhmm(value):
    """'2026-10-22T10:04:00+09:00' -> '10:04' (현지 시각 그대로)."""
    return value[11:16] if isinstance(value, str) and len(value) >= 16 else ""


def _clock(minutes):
    return f"{minutes // 60 % 24:02d}:{minutes % 60:02d}"


def _walk_step(minutes, meters, start="", target=""):
    text = f"도보 {minutes}분" + (f" · {format_distance(meters)}" if meters else "")
    if target:
        text += f" · {target}까지"
    return {"type": "walk", "minutes": minutes, "meters": meters, "start_time": start, "description": text}


# --------------------------------------------------------------------------- #
# 응답 해석 (순수 함수)
# --------------------------------------------------------------------------- #




def _coord(point):
    coord = point.get("coord") or {}
    return coord.get("lat"), coord.get("lon")


def _is_station(point):
    return "station" in (point.get("node_types") or [])


def _translate_names():
    """
    NAVITIME 응답의 역·노선·운영사·출구 이름을 한국어로 바꿀지. 기본은 원문 그대로다(NAVITIME_TRANSLATE_NAMES=0):
    이용규약 제5조 제7항이 데이터의 개변·번역을 금지해, 허용 여부를 확인할 때까지 변환 기능은 두되 적용하지 않는다.
    """
    return bool(getattr(settings, "NAVITIME_TRANSLATE_NAMES", False))


def _point_text(point):
    """문장용 지점 표기: 역은 '시부야역(渋谷駅) 동쪽 출구', 그 밖의 지점은 이름 그대로(정류장 등). 원문 모드는 '渋谷 東口'."""
    name = point.get("name", "")
    if not _is_station(point):
        return name
    if not _translate_names():
        gateway = point.get("gateway", "")
        return f"{name} {gateway}" if gateway else name
    lat, lng = _coord(point)
    text = display_station(name, lat, lng, point.get("node_id"))
    gateway = korean_gateway(point.get("gateway", ""))
    return f"{text} {gateway}" if gateway else text


def _numbers(point, key):
    """역 번호(JY20). 번호가 여럿이면 '·'로 잇는다."""
    items = (point.get("numbering") or {}).get(key) or []
    return "·".join(f"{item.get('symbol', '')}{item.get('number', '')}" for item in items if item.get("number"))


def _navitime_walk(index, sections, minutes, meters, start):
    """도보 안내 문장: [역에서] 도보 N분 · 거리 · [역까지] (한국어 템플릿)."""
    previous = sections[index - 1] if index > 0 else {}
    following = next((s for s in sections[index + 1:] if s.get("type") == "point"), {})
    origin = f"{_point_text(previous)}에서 " if previous.get("type") == "point" and _is_station(previous) else ""
    target = ""
    if following.get("name") and following.get("name") != "goal" and _is_station(following):
        target = f" · {_point_text(following)}까지"
    text = f"{origin}도보 {minutes}분" + (f" · {format_distance(meters)}" if meters else "") + target
    return {"type": "walk", "minutes": minutes, "meters": meters, "start_time": start, "description": text}


def _navitime_transit(section, board, alight, minutes, start):
    """탑승 구간: 노선·운영사·행선지·역·역 번호·환승 시간. 이름은 기본적으로 NAVITIME 원문 그대로다(_translate_names)."""
    transport = section.get("transport") or {}
    links = transport.get("links") or [{}]
    first, last = links[0], links[-1]
    from_name = first.get("from", {}).get("name") or board.get("name", "")
    to_name = last.get("to", {}).get("name") or alight.get("name", "")
    company = transport.get("company", {}).get("name", "")
    destination = (first.get("destination") or {}).get("name", "")
    transfer_seconds = int(section.get("transfer_seconds") or 0)
    if _translate_names():
        return _translated_transit(section, transport, first, last, board, alight, from_name, to_name, company,
                                   destination, transfer_seconds, minutes, start)
    # 원문 그대로(번역·정규화·종별 분리 없이). 행선지는 화면 문장용으로 '行'만 붙인다.
    raw_line = transport.get("name") or section.get("line_name", "")
    return {
        "type": "transit", "minutes": minutes, "start_time": start,
        "line_name": raw_line, "line_name_ja": raw_line, "train_type": "", "train_type_ja": "",
        "line_color": transport.get("color") or DEFAULT_LINE_COLOR,
        "operator": company, "operator_ja": company,
        "from_stop": from_name, "from_stop_ja": from_name, "to_stop": to_name, "to_stop_ja": to_name,
        "from_number": _numbers(board, "departure"), "to_number": _numbers(alight, "arrival"),
        "direction": f"{destination}行" if destination else "", "direction_ja": f"{destination}行" if destination else "",
        "transfer_minutes": round(transfer_seconds / 60) if transfer_seconds >= 30 else None,
        "stop_count": 0,
    }


def _translated_transit(section, transport, first, last, board, alight, from_name, to_name, company, destination,
                        transfer_seconds, minutes, start):
    """한국어 변환을 켠 경우(NAVITIME_TRANSLATE_NAMES=1): 역(Wikidata 데이터)·노선(사전)·운영사 이름을 한국어로 바꾼다."""
    from_lat, from_lng = _coord(board)
    to_lat, to_lng = _coord(alight)
    from_ko, from_ja = station_labels(from_name, from_lat, from_lng, board.get("node_id") or first.get("from", {}).get("id"))
    to_ko, to_ja = station_labels(to_name, to_lat, to_lng, alight.get("node_id") or last.get("to", {}).get("id"))
    line = korean_line_and_type(transport.get("name") or section.get("line_name", ""), transport.get("type", ""))
    dest_ko = korean_station(destination) if destination else None
    return {
        "type": "transit",
        "minutes": minutes,
        "start_time": start,
        # 노선명·운영사·역 이름은 한국어(사전·데이터에 있을 때)와 원어를 함께 준다. 확보하지 못하면 원어 그대로다.
        "line_name": line["line_name"],
        "line_name_ja": line["line_name_ja"],
        # 열차 종별(쾌속·신쾌속·특급 …)은 노선명과 따로 준다. 보통(각역 정차)은 비워 둔다.
        "train_type": line["train_type"],
        "train_type_ja": line["train_type_ja"],
        "line_color": transport.get("color") or DEFAULT_LINE_COLOR,
        "operator": korean_company(company),
        "operator_ja": normalize(company),
        "from_stop": from_ko,
        "from_stop_ja": from_ja,
        "to_stop": to_ko,
        "to_stop_ja": to_ja,
        "from_number": _numbers(board, "departure"),
        "to_number": _numbers(alight, "arrival"),
        "direction": (f"{dest_ko[:-1] if dest_ko.endswith('역') else dest_ko}행" if dest_ko else f"{normalize(destination)}行") if destination else "",
        "direction_ja": f"{normalize(destination)}行" if destination else "",
        "transfer_minutes": round(transfer_seconds / 60) if transfer_seconds >= 30 else None,
        "stop_count": 0,  # NAVITIME 응답에는 통과 역 수가 없다
    }


def parse_navitime(payload, with_times):
    """NAVITIME route_transit 응답의 첫 경로 -> {"total_minutes", "meters", "fare_label", "steps"}. 해석할 수 없으면 None."""
    try:
        item = payload["items"][0]
        move = item["summary"]["move"]
        sections = item["sections"]
        total = int(move["time"])
    except (KeyError, IndexError, TypeError, ValueError):
        return None

    def point_after(index):
        for section in sections[index + 1:]:
            if section.get("type") == "point":
                return section
        return {}

    def point_before(index):
        for section in reversed(sections[:index]):
            if section.get("type") == "point":
                return section
        return {}

    steps = []
    for index, section in enumerate(sections):
        if section.get("type") != "move":
            continue
        minutes = int(section.get("time", 0))
        meters = int(section.get("distance", 0))
        start = _hhmm(section.get("from_time")) if with_times else ""
        if section.get("move") == "walk":
            if minutes == 0 and meters == 0:
                continue
            steps.append(_navitime_walk(index, sections, minutes, meters, start))
            continue
        steps.append(_navitime_transit(section, point_before(index), point_after(index), minutes, start))
    if not steps:
        return None
    fare = (move.get("reference_fare") or {})
    amount = fare.get("lowest_total_ic") or fare.get("lowest_total_ticket")
    return {
        "total_minutes": total,
        "meters": int(move.get("distance", 0)),
        "fare_label": f"¥{int(amount):,}" if amount else None,
        "steps": steps,
    }


def _seconds(value):
    try:
        return int(float(str(value).rstrip("s")))
    except (TypeError, ValueError):
        return 0


def _local_minutes(iso_utc, tz):
    try:
        moment = datetime.fromisoformat(iso_utc.replace("Z", "+00:00")).astimezone(tz)
    except (AttributeError, ValueError):
        return None
    return moment.hour * 60 + moment.minute


def parse_google_transit(payload, tz, depart_minute, with_times):
    """Google computeRoutes(TRANSIT) 응답의 첫 경로 -> NAVITIME과 같은 모양. 해석할 수 없으면 None."""
    try:
        route = payload["routes"][0]
        raw_steps = route["legs"][0]["steps"]
        total = max(1, round(_seconds(route["duration"]) / 60))
    except (KeyError, IndexError, TypeError):
        return None

    # 연속된 도보 구간은 하나로 합치고, 0분·0m인 짧은 구간은 버린다.
    merged = []
    for step in raw_steps:
        if step.get("travelMode") == "TRANSIT" and step.get("transitDetails"):
            merged.append(step)
        elif step.get("travelMode") == "WALK":
            seconds, meters = _seconds(step.get("staticDuration")), int(step.get("distanceMeters", 0))
            if merged and merged[-1].get("travelMode") == "WALK":
                merged[-1]["_seconds"] += seconds
                merged[-1]["_meters"] += meters
            else:
                merged.append({"travelMode": "WALK", "_seconds": seconds, "_meters": meters})

    steps, clock = [], depart_minute
    for index, step in enumerate(merged):
        if step["travelMode"] == "WALK":
            minutes = round(step["_seconds"] / 60)
            if minutes == 0 and step["_meters"] == 0:
                continue
            following = next((s for s in merged[index + 1:] if s["travelMode"] == "TRANSIT"), None)
            target = following["transitDetails"]["stopDetails"]["departureStop"].get("name", "") if following else ""
            steps.append(_walk_step(minutes, step["_meters"], _clock(clock) if with_times and clock is not None else "", target))
            if clock is not None:
                clock += minutes
            continue
        details = step["transitDetails"]
        stops = details.get("stopDetails", {})
        line = details.get("transitLine", {})
        departed = _local_minutes(stops.get("departureTime"), tz)
        arrived = _local_minutes(stops.get("arrivalTime"), tz)
        minutes = round(_seconds(step.get("staticDuration")) / 60)
        if departed is not None and arrived is not None:
            minutes = (arrived - departed) % (24 * 60) or minutes
        steps.append(
            {
                "type": "transit",
                "minutes": max(1, minutes),
                "start_time": _clock(departed) if with_times and departed is not None else "",
                "line_name": line.get("nameShort") or line.get("name", ""),
                "line_color": line.get("color") or DEFAULT_LINE_COLOR,
                "from_stop": stops.get("departureStop", {}).get("name", ""),
                "to_stop": stops.get("arrivalStop", {}).get("name", ""),
                "stop_count": int(details.get("stopCount", 0)),
            }
        )
        if arrived is not None:
            clock = arrived
    if not steps:
        return None
    return {"total_minutes": total, "meters": int(route.get("distanceMeters", 0)), "fare_label": None, "steps": steps}


# --------------------------------------------------------------------------- #
# 구간 하나
# --------------------------------------------------------------------------- #


def maps_transit_url(origin, destination):
    """Google 지도 대중교통 경로 링크(Maps URLs: API 키·과금 없음). NAVITIME으로 조회하지 못한 일본 구간의 대체 안내."""
    query = urllib.parse.urlencode({
        "api": 1, "origin": f"{origin[0]},{origin[1]}", "destination": f"{destination[0]},{destination[1]}",
        "travelmode": "transit",
    })
    return f"https://www.google.com/maps/dir/?{query}"


def transit_key(origin, destination, day, minute, with_times, exact=False):
    """
    NAVITIME 상세 경로 한 건의 구분 키(응답 캐시용이 아니다). 화면은 이 값이 바뀌면 펼쳐 둔 상세 경로를 버리고,
    서버는 같은 구간 동시 조회를 막는 잠금에 쓴다.
    출발지·도착지·출발 시각(평일/토/일 + 30분 단위, 항공편 도착 직후는 정확한 일시)이 바뀌면 다른 키가 된다.
    """
    depart = minute if minute is not None else DEFAULT_DEPART_MIN
    daytype = "weekday" if day.weekday() < 5 else ("sat" if day.weekday() == 5 else "sun")
    bucket = f"{day.isoformat()}T{depart}" if exact else f"{daytype}-{depart // 30 * 30:04d}"
    return f"navitime:{origin[0]:.5f},{origin[1]:.5f}:{destination[0]:.5f},{destination[1]:.5f}:{bucket}:{int(with_times)}"


def _cache_key(origin, destination, minute, with_times, exact_day=None):
    """exact_day: 정확한 출발 일시로 찾는 구간(항공편 도착 직후)의 날짜. 날짜·분이 바뀌면 다른 키가 되어 다시 찾는다."""
    if exact_day is not None:
        bucket = f"{exact_day.isoformat()}T{minute}"
    else:
        bucket = "x" if minute is None else str(minute // 30 * 30)
    return f"leg:{origin[0]:.5f},{origin[1]:.5f}:{destination[0]:.5f},{destination[1]:.5f}:{bucket}:{int(with_times)}"


def build_leg(origin, destination, day, minute, budget, transit_block=navitime.DISABLED, exact=False):
    """
    origin→destination 구간의 이동 정보(수단·소요·단계). 계산할 수 없으면 None(지원 지역 밖·같은 지점).
    경로를 찾지 못하면 {"status": "not_found"}.
    minute: 출발 시각(분). 모르면 None이며, 단계별 시각은 비운다.
    transit_block: 일본 대중교통을 조회할 수 없는 이유(None이면 조회할 수 있어 '상세 경로 확인하기'로 둔다).
    exact: day·minute를 30분 단위로 묶지 않고 그대로 쓴다(항공편 도착 일시).
    """
    country, destination_country = routes.service_area(origin), routes.service_area(destination)
    if country is None or destination_country is None or origin == destination:
        return None
    with_times = minute is not None
    if country != destination_country:
        country = None  # 나라를 넘는 구간은 대중교통을 찾지 않는다(자동차·도보만)
    elif country == "JP":
        return _japan_leg(origin, destination, day, minute, budget, transit_block, exact)
    key = _cache_key(origin, destination, minute, with_times, day if exact else None)
    hit = cache.get(key)
    if hit is not None:
        return hit
    depart = minute if minute is not None else DEFAULT_DEPART_MIN
    leg = _compute(origin, destination, day, depart, with_times, country, budget, exact)
    cache.set(key, leg, settings.ROUTES_CACHE_TTL_SECONDS)
    return leg


def _japan_leg(origin, destination, day, minute, budget, transit_block, exact):
    """
    일본 구간: 도보로 짧으면 도보. 아니면 NAVITIME을 부르지 않고 '상세 경로 확인하기'(lazy)로 둔다.
    NAVITIME을 쓸 수 없으면(키 없음·꺼짐·이번 달 한도 소진) 자동차·도보 + Google 지도 링크.
    NAVITIME 응답은 이용규약(제5조 제5항)에 따라 캐시하지 않으므로 여기서 이전 조회 결과를 찾지 않는다.
    """
    walk = _matrix_leg(origin, destination, "WALK", budget)
    if walk and walk.seconds <= WALK_ONLY_MAX_MIN * 60:
        return _walk_leg(walk)
    key = transit_key(origin, destination, day, minute, minute is not None, exact)
    if transit_block is None:
        return {"status": "ok", "mode": "transit", "lazy": True, "total_minutes": 0, "fare_label": None, "steps": [],
                "transit_key": key, "maps_url": maps_transit_url(origin, destination)}
    return _fallback_leg(origin, destination, walk, budget, key, transit_block)


def _walk_leg(walk):
    minutes = max(1, round(walk.seconds / 60))
    return {"status": "ok", "mode": "walk", "total_minutes": minutes, "fare_label": None,
            "steps": [_walk_step(minutes, walk.meters)]}


def _fallback_leg(origin, destination, walk, budget, key, reason):
    """NAVITIME 대신: 자동차(택시) → 도보 → 경로 없음 + Google 지도 대중교통 링크와 조회하지 못한 이유."""
    leg = _drive_or_walk(origin, destination, walk, budget)
    return {**leg, "transit_key": key, "transit_error": reason, "maps_url": maps_transit_url(origin, destination)}


def _drive_or_walk(origin, destination, walk, budget):
    drive = _matrix_leg(origin, destination, "DRIVE", budget)
    if drive:
        minutes = max(1, round(drive.seconds / 60))
        return {"status": "ok", "mode": "drive", "total_minutes": minutes, "fare_label": None,
                "steps": [{"type": "drive", "minutes": minutes, "meters": drive.meters, "start_time": "",
                           "description": f"택시·차량 {minutes}분 · {format_distance(drive.meters)}"}]}
    if walk:
        return _walk_leg(walk)
    return {"status": NOT_FOUND, "mode": "transit", "total_minutes": 0, "fare_label": None, "steps": []}


# 같은 구간을 동시에 펼쳐도(여러 탭·여러 Gunicorn worker) NAVITIME을 한 번만 부른다. 응답은 저장·공유하지 않고,
# 이미 조회 중이면 기다렸다가 다시 부르지 않고 '조회 중'(IN_PROGRESS)으로 바로 돌려준다(끝난 직후 같은 구간을 또 부르지 않도록).
_inflight_lock = threading.Lock()
_inflight = set()


@contextmanager
def _single_flight(key):
    """
    같은 구간 키의 조회를 하나만 실행한다. 잡았으면 True, 다른 요청이 조회 중이면 False.
    - 프로세스 안: 조회 중인 키 집합(DB를 거치지 않는다)
    - 여러 worker: DB 고유 키 임대 잠금(trips.transit.acquire_lock). 기다리지 않는다.
    성공·실패·타임아웃·예외 모두 finally에서 푼다. worker가 죽어 남은 잠금은 LOCK_SECONDS 뒤 만료된다.
    """
    with _inflight_lock:
        busy = key in _inflight
        if not busy:
            _inflight.add(key)
    if busy:
        yield False
        return
    owner = None
    try:
        owner = navitime.acquire_lock(key)
        yield owner is not None
    finally:
        try:
            if owner is not None:
                navitime.release_lock(key, owner)
        except DatabaseError:
            pass  # DB 장애면 잠금은 만료 시각이 지나 풀린다
        finally:
            with _inflight_lock:
                _inflight.discard(key)


def load_transit_leg(origin, destination, day, minute, user_id, budget, exact=False):
    """
    사용자가 펼친 일본 구간 하나의 NAVITIME 대중교통 경로. 펼칠 때마다 새로 조회한다(이용규약상 응답을 캐시하지 않는다).
    한도 소진·장애·타임아웃·경로 없음·키 없음·같은 구간 조회 중이면 자동차·도보 정보 + Google 지도 링크와
    이유(transit_error)를 돌려준다. 저장된 일정은 바꾸지 않는다.
    """
    with_times = minute is not None
    key = transit_key(origin, destination, day, minute, with_times, exact)

    def fallback(reason):
        return _fallback_leg(origin, destination, _matrix_leg(origin, destination, "WALK", budget), budget, key, reason)

    if not navitime.enabled():
        return fallback(navitime.DISABLED)
    with _single_flight(key) as acquired:
        if not acquired:
            return fallback(navitime.IN_PROGRESS)
        if not navitime.mock():
            try:
                navitime.reserve(user_id)
            except navitime.TransitBudgetExceeded as exc:
                return fallback(exc.reason)
        depart = minute if minute is not None else DEFAULT_DEPART_MIN
        payload = navitime.request(origin, destination, navitime.start_time_for(day, depart, exact))
    if payload is None:
        return fallback("error")
    route = parse_navitime(payload, with_times)
    if route is None:
        return fallback(NOT_FOUND)
    leg = {"status": "ok", "mode": "transit", "total_minutes": route["total_minutes"],
           "fare_label": route["fare_label"], "steps": route["steps"], "transit_key": key,
           "maps_url": maps_transit_url(origin, destination)}
    if payload.get("mock"):
        leg["mock"] = True  # 개발용 모의 경로
    else:
        leg["provider"] = "navitime"  # 화면에 '경로 정보 제공: NAVITIME' 출처 표기
    return leg


def _matrix_leg(origin, destination, mode, budget):
    try:
        result = routes.travel_matrix([origin, destination], mode, budget=budget)
    except routes.RoutesError:
        return None
    return result.get((0, 1))


def _compute(origin, destination, day, depart, with_times, country, budget, exact=False):
    """일본 밖 지원 지역: 도보 20분 이하 → 도보, 아니면 Google 대중교통 → 자동차 → 도보 → 경로 없음(기존과 같다)."""
    walk = _matrix_leg(origin, destination, "WALK", budget)
    if walk and walk.seconds <= WALK_ONLY_MAX_MIN * 60:
        return _walk_leg(walk)
    route = _google_transit(origin, destination, day, depart, with_times, country, budget) if country else None
    if route:
        return {"status": "ok", "mode": "transit", "total_minutes": route["total_minutes"],
                "fare_label": route["fare_label"], "steps": route["steps"]}
    return _drive_or_walk(origin, destination, walk, budget)


def _google_transit(origin, destination, day, depart, with_times, country, budget):
    try:
        payload = routes.compute_transit_route(origin, destination, day, depart, country, budget)
    except routes.RoutesError:
        return None
    return parse_google_transit(payload, routes._zone(country), depart, with_times) if payload else None


# --------------------------------------------------------------------------- #
# 하루 전체
# --------------------------------------------------------------------------- #


def _departure_minute(item):
    """이 일정에서 떠나는 시각(분). 정한 시간 → 예상 도착 + 체류. 모르면 None."""
    if item.time:
        return item.time.hour * 60 + item.time.minute + stay_minutes({"kind": item.kind, "stay_minutes": item.stay_minutes})
    if item.expected_arrival:
        return (item.expected_arrival.hour * 60 + item.expected_arrival.minute
                + stay_minutes({"kind": item.kind, "stay_minutes": item.stay_minutes}))
    return None


def _stamp(value):
    """
    flight_info의 일시 문자열 -> 현지 datetime. 시각이 없는 값('YYYY-MM-DD')이나 빈 값이면 None.
    입력한 공항 현지 시각에 서버 시간대가 붙어 저장되므로(+09:00), 시간대를 바꾸지 않고 적힌 날짜·시각만 읽는다.
    """
    try:
        return datetime.strptime((value or "")[:16], "%Y-%m-%dT%H:%M")
    except ValueError:
        return None


def outbound_arrivals(trip, items):
    """
    등록된 가는 편 항공편 카드 -> 도착 공항의 현지 도착 일시: {카드 id: datetime 또는 None(도착 일시를 모름)}.
    카드에 복사해 두지 않고 매번 등록 정보에서 읽으므로 항공편을 고치면 바로 반영된다. 오는 편·직접 추가한 항공편 카드는 넣지 않는다.
    """
    cards = [item for item in items if item.kind == "flight" and item.source == "auto" and item.time_label == "출국"]
    if not cards:
        return {}
    segments = list(trip.flight_segments.all())
    if not segments:
        arrival = _stamp((trip.flight_info or {}).get("arrival_at"))
        return {card.id: arrival for card in cards}
    arrivals = {}
    for card in cards:
        # 카드 제목은 '가는 편 · KE703'이고 출발 날짜에 놓인다(구간 삭제와 같은 기준).
        segment = next(
            (s for s in segments if s.departure_date == card.day and card.title.endswith(f"· {s.flight_number}")), None
        )
        known = segment and segment.arrival_date and segment.arrival_time
        arrivals[card.id] = datetime.combine(segment.arrival_date, segment.arrival_time) if known else None
    return arrivals


def leg_request(previous, current, day, arrivals=None):
    """
    '직전 카드 → 이 카드' 구간의 (출발지, 도착지, 날짜, 출발 분 또는 None, exact). 계산할 수 없으면 None.
    가는 편 항공편 다음 구간은 도착 공항의 현지 도착 일시로 찾는다(day_legs·load_transit_leg가 같은 기준을 쓴다).
    """
    if current.kind == "flight":
        return None
    origin = exit_point({"stops": previous.stops})
    destination = entry_point({"stops": current.stops})
    if origin is None or destination is None:
        return None
    if arrivals and previous.id in arrivals:
        landed = arrivals[previous.id]
        if landed is None:  # 출발 시각을 도착 시각으로 쓰지 않는다.
            return origin, destination, day, None, False
        return origin, destination, landed.date(), landed.hour * 60 + landed.minute, True
    return origin, destination, day, _departure_minute(previous), False


def day_legs(items, day, user_id=None, arrivals=None):
    """
    items: 그날 일정(순서대로). 두 번째 카드부터 '직전 카드 → 이 카드' 구간을 계산한다.
    항공편 카드 앞에는 구간이 없고, 항공편 다음 카드는 도착 공항에서 출발한다.
    arrivals: 가는 편 카드의 현지 도착 일시(outbound_arrivals). 다음 날 도착하면 도착한 날짜의 시간표로 찾는다.
    돌려주는 값: [{"from_item_id", "to_item_id", "status", "mode", "total_minutes", "fare_label", "steps"}]
    (지원 지역 밖·계산할 수 없는 구간은 빠진다)
    일본 대중교통은 여기서 NAVITIME을 부르지 않는다(펼칠 때 load_transit_leg). 이번 달 한도를 다 썼거나 쓸 수 없으면
    처음부터 자동차·도보 + Google 지도 링크로 보여준다.
    """
    if not routes.enabled():
        return []
    budget = routes.Budget(user_id)
    if not navitime.enabled():
        transit_block = navitime.DISABLED
    elif navitime.exhausted():
        transit_block = navitime.MONTHLY_LIMIT
    else:
        transit_block = None
    jobs = []
    for previous, current in zip(items, items[1:]):
        request = leg_request(previous, current, day, arrivals)
        if request is not None:
            jobs.append((previous, current, request))

    def run(job):
        origin, destination, leg_day, minute, exact = job[2]
        return build_leg(origin, destination, leg_day, minute, budget, transit_block, exact=exact)

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(run, jobs))
    return [
        {"from_item_id": previous.id, "to_item_id": current.id, **leg}
        for (previous, current, _), leg in zip(jobs, results)
        if leg is not None
    ]
