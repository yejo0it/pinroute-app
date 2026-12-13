"""
이미지 여러 장에서 읽은 예약 정보를 하나로 정리한다(정규화된 예약 정보 객체를 받는다).

항공권
- 같은 항공편(편명 + 출발 날짜)이 여러 번 나오면 하나만 남긴다. 한쪽에만 있는 값은 채우고,
  양쪽 값이 서로 다르면 앞의 값을 두고 그 칸을 '충돌'로 알려 준다(사용자가 확인한다).
- 업로드 순서와 관계없이 예약은 첫 출발 순서로, 구간은 출발 순서로 정렬한다.
- 가는 편·오는 편 표시가 비었거나 앞뒤가 맞지 않으면(오는 편이 가는 편보다 먼저 출발 등) 지우고,
  여행 만들기와 같은 규칙(trips.flatten_segments: 왕복이면 가장 오래 머문 곳 뒤를 오는 편)으로 다시 정한다.

숙소
- 이름과 체크인 날짜가 같으면(이름 표기가 달라도 주소와 체크인 날짜가 같으면) 같은 예약으로 보고 하나만 남긴다.
  빈 값 채우기·충돌 안내는 항공권과 같다. 같은 숙소라도 체크인 날짜가 다르면 다른 예약이다.
- 체크인 날짜를 읽지 못한 조각은 이름(또는 주소)이 같은 예약이 하나뿐일 때만 합친다. 어느 예약인지 알 수 없으면
  추측하지 않고 따로 두어 사용자가 확인한다.
"""

import unicodedata

from .schemas import FLIGHT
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


STAY_CONFLICT_FIELDS = ("name", "check_out_date", "check_in_time", "check_out_time")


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


def infer_directions(document):
    """가는 편·오는 편 표시가 비었거나 앞뒤가 맞지 않으면 여행 만들기와 같은 규칙으로 다시 정한다(규칙 기반 추출도 쓴다)."""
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


def _absorb(target, source, conflict_fields):
    """같은 예약의 값을 target에 더한다: 빈 값은 채우고, 서로 다른 값은 앞의 값을 두고 그 칸 이름들을 돌려준다."""
    conflicts = set()
    for field, value in source.items():
        if field == "notes":
            target["notes"] = (target["notes"] + [n for n in value if n not in target["notes"]])[:3]
        elif target.get(field) is None and value is not None:
            target[field] = value
        elif field in conflict_fields and value is not None and value != target[field]:
            conflicts.add(field)
    return conflicts


def combine(kind, document):
    """정규화된 예약 정보 -> (정리한 예약 정보, 충돌 경고 목록). 입력은 바꾸지 않는다."""
    return (_combine_flights if kind == FLIGHT else _combine_stays)(document)


def _text_key(value):
    """이름·주소 비교용: 전각·대소문자·띄어쓰기·문장 부호 차이를 없앤다."""
    return "".join(ch for ch in unicodedata.normalize("NFKC", value or "").casefold() if ch.isalnum())


def _same_text(a, b, field):
    return bool(_text_key(a[field])) and _text_key(a[field]) == _text_key(b[field])


def _same_place(a, b):
    # 주소는 번지(숫자)까지 있을 때만 근거로 쓴다: '도쿄'처럼 도시만 적힌 주소로 다른 숙소를 합치지 않는다.
    return _same_text(a, b, "name") or (_same_text(a, b, "address") and any(ch.isdigit() for ch in a["address"]))


def _fits(target, fragment):
    """체크인 날짜가 없는 조각을 target에 합쳐도 날짜가 어긋나지 않는지."""
    if not _same_place(target, fragment):
        return False
    if fragment["check_out_date"] and target["check_out_date"]:
        return fragment["check_out_date"] == target["check_out_date"]
    if fragment["check_out_date"] and target["check_in_date"]:
        return fragment["check_out_date"] > target["check_in_date"]
    return True


def _combine_stays(document):
    stays, conflicts = [], {}  # conflicts: id(숙소) -> 충돌 칸 이름 집합

    def absorb(target, stay):
        fields = _absorb(target, stay, STAY_CONFLICT_FIELDS)
        if _same_text(target, stay, "name"):
            fields.discard("name")  # 띄어쓰기·대소문자만 다른 이름
        conflicts.setdefault(id(target), set()).update(fields)

    # 날짜가 있는 예약을 먼저 정리해야 날짜 없는 조각이 어느 예약의 것인지 하나로 정해지는지 알 수 있다.
    for stay in (s for s in document["stays"] if s["check_in_date"]):
        target = next((s for s in stays if s["check_in_date"] == stay["check_in_date"] and _same_place(s, stay)), None)
        if target:
            absorb(target, stay)
        else:
            stays.append(dict(stay))
    for fragment in (s for s in document["stays"] if not s["check_in_date"]):
        candidates = [s for s in stays if _fits(s, fragment)]
        if len(candidates) == 1:
            absorb(candidates[0], fragment)
        else:
            stays.append(dict(fragment))

    stays.sort(key=lambda s: s["check_in_date"] if is_valid_date(s["check_in_date"]) else "9999-99-99")
    warnings = [
        {"path": f"stays.{index}.{field}", "message": CONFLICT_MESSAGE}
        for index, stay in enumerate(stays)
        for field in sorted(conflicts.get(id(stay), ()))
    ]
    return {"stays": stays}, warnings


def _combine_flights(document):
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
                conflicts.setdefault(id(target), set()).update(_absorb(target, segment, CONFLICT_FIELDS))
                continue
            if key:
                seen[key] = segment
            kept.append(segment)
        if kept or not itinerary["segments"]:
            itineraries.append({**itinerary, "segments": sorted(kept, key=_order)})

    itineraries.sort(key=lambda item: min((_order(s) for s in item["segments"]), default=("9999-99-99", "99:99")))
    merged = {"itineraries": itineraries}
    infer_directions(merged)

    warnings = [
        {"path": f"itineraries.{index}.segments.{number}.{field}", "message": CONFLICT_MESSAGE}
        for index, itinerary in enumerate(itineraries)
        for number, segment in enumerate(itinerary["segments"])
        for field in sorted(conflicts.get(id(segment), ()))
    ]
    return merged, warnings
