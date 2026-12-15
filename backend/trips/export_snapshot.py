"""
여행 일정 PDF 내보내기에 쓰는 일정 요약(허용한 필드만). 여기에 없는 값은 PDF에 나가지 않는다.

- 넣는 것: 여행지·기간, 숙소 이름·주소·체크인/체크아웃 날짜와 시각, 날짜별 일정(방문 순서·시간·장소명·주소·종류)
- 빼는 것: 회원·일행 정보(이메일·닉네임·전화), 항공권 원본 정보(flight_info·항공편 구간·예약 상태), 경비·예산·정산,
  여행 요약 메모·사진, 짐싸기 노트, 장소 전화번호·영업시간·Google Place ID·좌표, 이동 경로(NAVITIME·Google Routes 결과)
- 저장된 값만 읽는다. 외부 API·AI를 부르지 않는다.
"""

from datetime import timedelta

from .models import ItineraryItem, Trip

KIND_LABELS = dict(ItineraryItem.Kind.choices)


def _hhmm(value):
    return value.strftime("%H:%M") if value else None


def trip_title(trip: Trip) -> str:
    return f"{trip.destination_label} 여행"


def itinerary_snapshot(trip: Trip) -> dict:
    """PDF에 쓰는 여행 일정. 날짜는 여행 기간의 모든 날을 순서대로 담는다(일정이 없는 날도)."""
    items_by_day: dict = {}
    items = trip.itinerary_items.filter(day__gte=trip.start_date, day__lte=trip.end_date).order_by("day", "order", "id")
    for item in items:
        day_items = items_by_day.setdefault(item.day, [])
        day_items.append(
            {
                "order": len(day_items) + 1,
                "kind": item.kind,
                "kind_label": KIND_LABELS.get(item.kind, ""),
                "title": item.title,
                "time": _hhmm(item.time),
                "time_label": item.time_label,
                "subtitle": item.subtitle,
                "expected_arrival": _hhmm(item.expected_arrival),
                "address": item.address,
            }
        )

    days = []
    day = trip.start_date
    while day <= trip.end_date:
        days.append({"date": day.isoformat(), "items": items_by_day.get(day, [])})
        day += timedelta(days=1)

    hotels = [
        {
            "name": hotel.name,
            "address": hotel.address,
            "check_in": hotel.check_in.isoformat(),
            "check_out": hotel.check_out.isoformat() if hotel.check_out else None,
            "check_in_time": _hhmm(hotel.check_in_time),
            "check_out_time": _hhmm(hotel.check_out_time),
        }
        for hotel in trip.hotels.order_by("check_in", "id")
    ]

    return {
        "title": trip_title(trip),
        "destinations": trip.city_names,
        "start_date": trip.start_date.isoformat(),
        "end_date": trip.end_date.isoformat(),
        "nights": trip.nights,
        "hotels": hotels,
        "days": days,
    }
