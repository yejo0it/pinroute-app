"""
항공권 이미지 여러 장에서 읽은 예약 정보를 하나로 정리한다(정규화된 예약 정보 객체를 받는다).

- 같은 항공편(편명 + 출발 날짜)이 여러 번 나오면 하나만 남긴다. 한쪽에만 있는 값은 채우고,
  양쪽 값이 서로 다르면 앞의 값을 두고 그 칸을 '충돌'로 알려 준다(사용자가 확인한다).
- 업로드 순서와 관계없이 예약은 첫 출발 순서로, 구간은 출발 순서로 정렬한다.
- 가는 편·오는 편 표시가 비었거나 앞뒤가 맞지 않으면(오는 편이 가는 편보다 먼저 출발 등) 지우고,
  여행 만들기와 같은 규칙(trips.flatten_segments: 왕복이면 가장 오래 머문 곳 뒤를 오는 편)으로 다시 정한다.
"""

from .trips import flatten_segments
from .validate import is_valid_date, is_valid_time

CONFLICT_FIELDS = (
    "airline_name",
    "departure_airport_code",
    "arrival_airport_code",
    "departure_date",
    "departure_time",
    "arrival_date",
    "arrival_time",
)
CONFLICT_MESSAGE = "여러 이미지에서 읽은 값이 서로 달라요. 예약 확인서를 보고 확인해 주세요."


def _key(segment):
    if segment["flight_number"] and segment["departure_date"]:
        return segment["flight_number"], segment["departure_date"]
    return None


def _order(segment):
    """정렬 기준(형식이 틀리거나 빈 값은 뒤로)."""
    day = segment["departure_date"] if is_valid_date(segment["departure_date"]) else "9999-99-99"
    clock = segment["departure_time"] if is_valid_time(segment["departure_time"]) else "99:99"
    return day, clock


def _directions_consistent(segments):
    directions = [segment["direction"] for segment in segments]
    if None in directions or "return" not in directions or "outbound" not in directions:
        return False
    last_outbound = max(_order(s) for s in segments if s["direction"] == "outbound")
    first_return = min(_order(s) for s in segments if s["direction"] == "return")
    return last_outbound < first_return


def _infer_directions(document):
    segments = [segment for itinerary in document["itineraries"] for segment in itinerary["segments"]]
    if not segments or _directions_consistent(segments):
        return
    for segment in segments:
        segment["direction"] = None
    dates_ok = all(
        is_valid_date(s["departure_date"])
        and (s["departure_time"] is None or is_valid_time(s["departure_time"]))
        and (s["arrival_date"] is None or is_valid_date(s["arrival_date"]))
        and (s["arrival_time"] is None or is_valid_time(s["arrival_time"]))
        for s in segments
    )
    if not dates_ok:
        return  # 날짜가 불완전하면 '구분 안 함'으로 두고 사용자가 고른다.
    inferred = flatten_segments(document)  # 출발 순서로 정렬된 사본(같은 기준으로 정렬해 짝을 맞춘다)
    for segment, result in zip(sorted(segments, key=lambda s: (s["departure_date"], s["departure_time"] or "00:00")), inferred):
        segment["direction"] = result["direction"]


def combine(document):
    """정규화된 항공권 예약 정보 -> (정리한 예약 정보, 충돌 경고 목록). 입력은 바꾸지 않는다."""
    seen = {}
    conflicts = {}  # id(구간) -> 충돌 칸 이름 집합
    itineraries = []
    for itinerary in document["itineraries"]:
        kept = []
        for segment in itinerary["segments"]:
            segment = dict(segment)
            key = _key(segment)
            if key and key in seen:
                target = seen[key]
                for field, value in segment.items():
                    if field == "notes":
                        target["notes"] = (target["notes"] + [n for n in value if n not in target["notes"]])[:3]
                    elif target.get(field) is None and value is not None:
                        target[field] = value
                    elif field in CONFLICT_FIELDS and value is not None and value != target[field]:
                        conflicts.setdefault(id(target), set()).add(field)
                continue
            if key:
                seen[key] = segment
            kept.append(segment)
        if kept or not itinerary["segments"]:
            itineraries.append({**itinerary, "segments": sorted(kept, key=_order)})

    itineraries.sort(key=lambda item: min((_order(s) for s in item["segments"]), default=("9999-99-99", "99:99")))
    merged = {"itineraries": itineraries}
    _infer_directions(merged)

    warnings = [
        {"path": f"itineraries.{index}.segments.{number}.{field}", "message": CONFLICT_MESSAGE}
        for index, itinerary in enumerate(itineraries)
        for number, segment in enumerate(itinerary["segments"])
        for field in sorted(conflicts.get(id(segment), ()))
    ]
    return merged, warnings
