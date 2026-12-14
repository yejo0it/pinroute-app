"""
여행 지원 범위 정책.

- 국내 여행: 여행지(destinations)에 한국 도시가 들어간 여행. DOMESTIC_TRAVEL_ENABLED=0(운영 초기 출시)이면
  국내 여행을 새로 만들거나 기존 여행의 여행지에 한국 도시를 새로 넣을 수 없다.
  이미 저장된 여행·도시 데이터는 그대로 두고(조회·수정·삭제 정책은 바꾸지 않는다), 이미 들어 있던 한국 여행지는 유지할 수 있다.
- 해외 여행의 한국 출발·귀국 공항(항공편)은 여행지가 아니므로 막지 않는다.
- 프런트는 /api/v1/travel-config/로 같은 설정을 받아 국내 도시를 목록·검색에서 숨긴다(설정 불일치 방지).
"""

from django.conf import settings

from .cities import all_cities, get_city

DOMESTIC_COUNTRY = "KR"
DOMESTIC_TRAVEL_DISABLED_MESSAGE = "국내 여행은 아직 지원하지 않아요. 해외 여행지를 선택해 주세요."


def domestic_travel_enabled():
    return bool(getattr(settings, "DOMESTIC_TRAVEL_ENABLED", False))


def _domestic_names():
    """한국 도시의 이름·영문명(소문자). 도시 키 없이 이름만 보낸 여행지도 국내 여부를 가린다."""
    names = set()
    for city in all_cities():
        if city.get("country") == DOMESTIC_COUNTRY:
            names.update(name.strip().lower() for name in [city["name"], *city.get("aliases", [])] if name)
    return names


def is_domestic_destination(destination):
    """여행지 하나가 한국 도시인지. 도시 키로 먼저 찾고, 모르는 키면 이름으로 찾는다."""
    city = get_city(destination.get("city_code"))
    if city is not None:
        return city.get("country") == DOMESTIC_COUNTRY
    return (destination.get("city") or "").strip().lower() in _domestic_names()


def _key(destination):
    return ((destination.get("city_code") or "").strip().lower(), (destination.get("city") or "").strip())


def blocked_domestic_destinations(destinations, existing=()):
    """
    국내 여행이 꺼져 있을 때 막을 여행지(새로 넣는 한국 도시). 켜져 있으면 빈 목록.
    existing: 기존 여행의 여행지. 이미 들어 있던 한국 여행지는 수정할 때 그대로 둘 수 있다.
    """
    if domestic_travel_enabled():
        return []
    kept = {_key(destination) for destination in existing or []}
    return [
        destination for destination in destinations
        if is_domestic_destination(destination) and _key(destination) not in kept
    ]
