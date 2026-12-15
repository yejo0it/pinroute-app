"""
일본 대중교통 경로: NAVITIME Route(totalnavi, RapidAPI).

Google Routes API는 일본(도쿄) 대중교통 경로를 돌려주지 않아서, 일본 대중교통 구간만 이 서비스에서 가져온다.
- 무료 요금제는 월 500건 하드 리밋이다. 그래서 여행 상세에서 사용자가 대중교통 상세 경로를 펼친 구간만 한 건씩 호출한다
  (AI 일정 생성·재구성, 상세 화면 진입, 일정 수정 때는 호출하지 않는다. trips.legs.load_transit_leg).
- 실제 호출 수는 PostgreSQL(NavitimeUsage)에서 원자적으로 센다: 월 상한 · 사용자별 하루 상한 · 분 단위 상한.
  응답 헤더의 월 남은 횟수가 예비분(NAVITIME_RESERVE) 이하이거나 429가 오면 그 달(또는 그 분)의 호출을 막는다.
- NAVITIME_MOCK=1(개발 기본값)이면 외부로 호출하지 않고 개발용 모의 경로를 돌려준다(호출 수를 세지 않는다).
  DEBUG가 꺼진 운영 환경에서는 NAVITIME_MOCK을 켜도 모의 경로를 쓰지 않는다.
- 응답이 없거나 경로를 못 찾으면 None이다. 시간을 추정해서 채우지 않는다.
- 이용규약(제5조 제5항)에 따라 응답을 캐시·저장하지 않는다. 화면에 보여줄 동안만 요청 처리 안에서 쓰고 버린다.
  DB에는 호출 수(NavitimeUsage)만 남긴다.
"""

import hashlib
import json
import os
import uuid
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import F
from django.utils import timezone

from . import routes, station_names
from .itinerary_planner import distance_km
from .models import NavitimeLock, NavitimeUsage

HOST = "navitime-route-totalnavi.p.rapidapi.com"

# 호출하지 못한 이유(화면 안내·대체 링크에 쓴다)
DISABLED = "disabled"  # 키가 없거나 꺼짐
MONTHLY_LIMIT = "limit"  # 이번 달 호출 한도 소진
USER_LIMIT = "user_limit"  # 오늘 이 사용자의 호출 한도 소진
BUSY = "busy"  # 분당 호출 한도(잠시 뒤 다시)
IN_PROGRESS = "in_progress"  # 같은 구간을 다른 요청이 조회 중


class TransitBudgetExceeded(Exception):
    """호출 수 상한에 닿았다. reason: MONTHLY_LIMIT · USER_LIMIT · BUSY"""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def api_key():
    return os.environ.get("NAVITIME_RAPIDAPI_KEY", "")


def mock():
    """개발용 모의 경로를 쓰는지. 운영(DEBUG 꺼짐)에서는 설정과 관계없이 쓰지 않는다."""
    return bool(settings.NAVITIME_MOCK) and bool(settings.DEBUG)


def enabled():
    """대중교통 상세 경로를 조회할 수 있는지(모의 경로 포함)."""
    return bool(settings.NAVITIME_ENABLED) and (mock() or bool(api_key()))


# --------------------------------------------------------------------------- #
# 호출 수 (PostgreSQL)
# --------------------------------------------------------------------------- #


def _now():
    return timezone.localtime()


def _month_key(now):
    return f"month:{now:%Y-%m}"


def exhausted():
    """이번 달 실제 호출 한도를 다 썼는지(모의 경로는 한도와 상관없다)."""
    if mock():
        return False
    usage = NavitimeUsage.objects.filter(key=_month_key(_now())).first()
    return usage is not None and usage.count >= settings.NAVITIME_MONTHLY_REQUESTS


def reserve(user_id):
    """
    실제 호출 한 건을 예약한다: 월 · 사용자별 하루 · 분 단위 상한을 한 트랜잭션에서 모두 지킬 때만 1씩 올린다.
    하나라도 넘으면 아무것도 올리지 않고 TransitBudgetExceeded. 동시 요청이 와도 한도를 넘지 않는다(조건부 UPDATE).
    """
    now = _now()
    limits = [
        (_month_key(now), settings.NAVITIME_MONTHLY_REQUESTS, MONTHLY_LIMIT),
        (f"user:{user_id}:{now:%Y-%m-%d}", settings.NAVITIME_USER_DAILY_REQUESTS, USER_LIMIT),
        (f"minute:{now:%Y-%m-%dT%H:%M}", settings.NAVITIME_PER_MINUTE, BUSY),
    ]
    with transaction.atomic():
        for key, limit, reason in limits:
            NavitimeUsage.objects.get_or_create(key=key)
            if not NavitimeUsage.objects.filter(key=key, count__lt=limit).update(count=F("count") + 1):
                raise TransitBudgetExceeded(reason)
    # 지난 분·지난 날의 행은 더 쓰지 않는다(월 행은 기록으로 남긴다).
    NavitimeUsage.objects.filter(key__startswith="minute:", updated_at__lt=now - timedelta(hours=1)).delete()
    NavitimeUsage.objects.filter(key__startswith="user:", updated_at__lt=now - timedelta(days=2)).delete()


def _block(key, limit):
    usage, _ = NavitimeUsage.objects.get_or_create(key=key)
    NavitimeUsage.objects.filter(pk=usage.pk, count__lt=limit).update(count=limit)


def _record_response(status, remaining):
    """응답 헤더·상태로 남은 한도를 맞춘다: 월 남은 횟수가 예비분 이하면 이번 달, 분당 제한(429)이면 이번 분을 막는다."""
    now = _now()
    if remaining is not None and remaining <= settings.NAVITIME_RESERVE:
        _block(_month_key(now), settings.NAVITIME_MONTHLY_REQUESTS)
    elif status == 429:
        _block(f"minute:{now:%Y-%m-%dT%H:%M}", settings.NAVITIME_PER_MINUTE)


# --------------------------------------------------------------------------- #
# 같은 구간 동시 조회 잠금 (여러 worker, PostgreSQL 고유 키 임대)
# --------------------------------------------------------------------------- #

# 잠금 유지 시간. 조회 한 건은 이보다 짧다: urlopen 타임아웃(NAVITIME_TIMEOUT_SECONDS, 기본 8초)이 연결·응답 읽기에 각각
# 걸리고 응답은 한 번에 오는 작은 JSON이며, 재시도는 하지 않는다. worker가 죽어 남은 잠금은 이 시간이 지나면 넘겨받는다.
LOCK_SECONDS = 30


def lock_name(key):
    """구간 키 -> 잠금 행 키(해시: 좌표 등 구간 정보도 그대로 남기지 않는다)."""
    return hashlib.blake2b(key.encode(), digest_size=16).hexdigest()


def acquire_lock(key):
    """
    잠금을 잡으면 소유 토큰, 다른 요청이 잡고 있으면 None. 기다리지 않는다.
    - 새 잠금: 고유 키 INSERT. 여러 worker가 동시에 넣어도 PostgreSQL 고유 제약으로 하나만 성공한다.
    - 만료된 잠금: expires_at < 지금인 행만 조건부 UPDATE로 넘겨받는다. 동시에 넘겨받으려 해도 먼저 바꾼 쪽만
      성공한다(나중 UPDATE는 행 잠금을 기다린 뒤 조건을 다시 보고, 이미 미래 시각이라 0행).
    - 오래 남은 만료 행(1시간 이상)은 잡을 때마다 지운다(죽은 worker의 행이 쌓이지 않도록).
    """
    name, now, owner = lock_name(key), timezone.now(), uuid.uuid4().hex
    until = now + timedelta(seconds=LOCK_SECONDS)
    NavitimeLock.objects.filter(expires_at__lt=now - timedelta(hours=1)).delete()
    try:
        with transaction.atomic():
            NavitimeLock.objects.create(key=name, owner=owner, expires_at=until)
        return owner
    except IntegrityError:
        taken = NavitimeLock.objects.filter(key=name, expires_at__lt=now).update(owner=owner, expires_at=until)
        return owner if taken else None


def release_lock(key, owner):
    """자기 토큰의 잠금만 푼다(만료 뒤 다른 worker가 넘겨받았으면 건드리지 않는다)."""
    NavitimeLock.objects.filter(key=lock_name(key), owner=owner).delete()


# --------------------------------------------------------------------------- #
# 호출
# --------------------------------------------------------------------------- #


def start_time_for(day, minute, exact=False):
    """
    시간표 기준 출발 시각(현지, 시간대 없는 ISO). 지난 날·먼 미래는 같은 요일의 가까운 미래 날짜를 대표로 쓴다.
    30분 단위로 내리되, exact면 그대로 쓴다(항공편 도착 전 시각으로 찾지 않도록).
    """
    target = routes.representative_date(day, country="JP")
    if not exact:
        minute = minute // 30 * 30
    return datetime(target.year, target.month, target.day, minute // 60 % 24, minute % 60).isoformat()


def request(origin, destination, start_time):
    """
    route_transit 한 건. 응답 JSON(실패하면 None). 호출 수 예약(reserve)은 부르는 쪽이 먼저 한다.
    모의 모드면 외부로 나가지 않는다. 테스트 중에는 실제로 호출하지 않는다.
    """
    if mock():
        return mock_payload(origin, destination, start_time)
    if settings.TESTING:
        return None
    query = urllib.parse.urlencode(
        {"start": f"{origin[0]},{origin[1]}", "goal": f"{destination[0]},{destination[1]}", "start_time": start_time}
    )
    req = urllib.request.Request(
        f"https://{HOST}/route_transit?{query}",
        headers={"x-rapidapi-key": api_key(), "x-rapidapi-host": HOST},
    )
    try:
        with urllib.request.urlopen(req, timeout=settings.NAVITIME_TIMEOUT_SECONDS) as response:
            remaining = response.headers.get("X-RateLimit-Requests-Remaining")
            _record_response(response.status, int(remaining) if remaining is not None else None)
            return json.loads(response.read().decode())
    except urllib.error.HTTPError as exc:
        remaining = exc.headers.get("X-RateLimit-Requests-Remaining") if exc.headers else None
        _record_response(exc.code, int(remaining) if remaining is not None else None)
        return None
    except (OSError, ValueError):  # URLError·타임아웃·연결 끊김·잘못된 JSON
        return None


def mock_payload(origin, destination, start_time):
    """
    개발용 모의 경로(NAVITIME_MOCK=1): 실제 응답과 같은 모양으로 '도보 → 열차 → (환승) → 도보'를 만든다.
    출발지·도착지는 요청 좌표 그대로이고, 승하차역은 그 근처의 실제 역 이름(Wikidata 기반 역 이름 데이터)을 쓴다.
    노선·소요 시간·요금·환승은 거리로 만든 가상 값이며, 화면에는 '개발용 모의 경로'로 표시한다(trips.legs).
    """
    def station(point, fallback):
        found = station_names.nearest_station(point[0], point[1])
        if found:
            name, lat, lng = found
            return {"name": name, "lat": lat, "lon": lng}
        return {"name": fallback, "lat": point[0], "lon": point[1]}

    board, alight = station(origin, "出発地付近"), station(destination, "目的地付近")
    stops = [board]
    km = distance_km((board["lat"], board["lon"]), (alight["lat"], alight["lon"]))
    if km > 8:  # 먼 구간은 가운데에서 한 번 갈아탄다
        middle = ((board["lat"] + alight["lat"]) / 2, (board["lon"] + alight["lon"]) / 2)
        stops.append(station(middle, "乗換駅"))
    stops.append(alight)
    walk_before = max(1, round(distance_km(origin, (board["lat"], board["lon"])) * 15))
    walk_after = max(1, round(distance_km((alight["lat"], alight["lon"]), destination) * 15))
    lines = [("モック本線", "#3B82F6"), ("モック支線", "#F97316")]
    start = datetime.fromisoformat(start_time)

    def at(offset):
        return (start + timedelta(minutes=offset)).isoformat() + "+09:00"

    sections = [{"type": "point", "name": "start", "coord": {"lat": origin[0], "lon": origin[1]}},
                {"type": "move", "move": "walk", "from_time": at(0), "time": walk_before,
                 "distance": int(distance_km(origin, (board["lat"], board["lon"])) * 1000)}]
    elapsed, total_ride = walk_before, 0
    for index, (a, b) in enumerate(zip(stops, stops[1:])):
        ride = max(3, round(distance_km((a["lat"], a["lon"]), (b["lat"], b["lon"])) * 2.5))
        name, color = lines[index % len(lines)]
        transfer = 4 if index + 2 < len(stops) else 0
        sections += [
            {"type": "point", "name": a["name"], "coord": {"lat": a["lat"], "lon": a["lon"]}, "node_types": ["station"]},
            {"type": "move", "move": "local_train", "from_time": at(elapsed), "time": ride, "line_name": name,
             "transfer_seconds": transfer * 60,
             "transport": {"name": name, "color": color, "company": {"name": "モック鉄道"},
                           "links": [{"from": {"name": a["name"]}, "to": {"name": b["name"]}}]}},
        ]
        elapsed += ride + transfer
        total_ride += ride
    sections += [
        {"type": "point", "name": alight["name"], "coord": {"lat": alight["lat"], "lon": alight["lon"]}, "node_types": ["station"]},
        {"type": "move", "move": "walk", "from_time": at(elapsed), "time": walk_after,
         "distance": int(distance_km((alight["lat"], alight["lon"]), destination) * 1000)},
        {"type": "point", "name": "goal", "coord": {"lat": destination[0], "lon": destination[1]}},
    ]
    return {
        "mock": True,
        "items": [{
            "summary": {"move": {"time": elapsed + walk_after, "distance": int(distance_km(origin, destination) * 1000),
                                 "transit_count": len(stops) - 2, "reference_fare": {"lowest_total_ic": 140.0 + total_ride * 10}}},
            "sections": sections,
        }],
    }
