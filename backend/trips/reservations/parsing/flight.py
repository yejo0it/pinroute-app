"""
항공권 예약 확인서 텍스트(텍스트 PDF) -> 예약 정보 원본(AI 응답과 같은 모양) 규칙 기반 추출.

확실하게 읽은 경우에만 결과를 돌려주고, 조금이라도 불확실하면 실패 사유 코드를 돌려준다(호출하는 쪽이 AI로 넘긴다).

읽는 형식
- 라벨 형식: '출발 2026년 3월 8일 08:35, 인천국제공항 T1' / '도착 ...' 줄이 출발·도착 순서로 번갈아 나오고,
  편명은 구간마다 하나씩 구간 근처에 적혀 있다(예: '항공사 티웨이항공 TW241').
- 한 줄 형식: 'KE 703 Incheon ICN 2026-11-10 09:05 -> Tokyo Narita NRT 2026-11-10 11:20'

추측하지 않는 것
- 연도가 없는 날짜, 한 칸에 시각이 둘 이상인 경우, 공항 코드를 하나로 정할 수 없는 경우.
- 문서에 나온 편명 수와 읽은 구간 수가 다르면(놓친 구간이 있을 수 있다) 결과를 쓰지 않는다.
- 시각은 각 공항의 현지 시각 그대로다(시차를 계산하지 않는다). 도착이 출발보다 하루 넘게 빠르거나 이틀 넘게 늦으면 쓰지 않는다.

문서 내용은 어디에도 기록하지 않는다.
"""

import re
import unicodedata
from datetime import date, datetime, timedelta

from ..merge import infer_directions
from ..validate import MAX_SEGMENTS, check, normalize
from ..schemas import FLIGHT
from . import ParseOutcome, airports

# 사유 코드(로그·테스트용, 문서 내용을 담지 않는다)
NO_SEGMENTS = "no_segments"
AMBIGUOUS = "ambiguous"  # 출발·도착 짝이 맞지 않거나 형식이 섞여 있다.
FLIGHT_COUNT = "flight_count"  # 편명 수와 구간 수가 다르다.
INCOMPLETE = "incomplete"  # 필수값(공항 코드·날짜·시각)을 읽지 못했다.
INVALID = "invalid"  # 기존 검증(validate.check)에서 오류가 났다.
OUT_OF_RANGE = "out_of_range"  # 날짜가 너무 과거·미래이거나 비행시간이 비정상이다.
DUPLICATE = "duplicate"
CONNECTION = "connection"  # 경유(24시간 안에 이어지는 구간)인데 공항이 이어지지 않는다.

# 날짜 허용 범위(오늘 기준). 지난 여행 기록을 올리는 경우를 위해 과거도 1년까지 받는다.
PAST_DAYS, FUTURE_DAYS = 366, 731
# 비행 한 구간의 현지 시각 기준 도착-출발 차이(시차·날짜 변경선 포함) 허용 범위
MIN_DURATION, MAX_DURATION = timedelta(days=-1), timedelta(days=2)
CONNECTION_WINDOW = timedelta(hours=24)

MONTHS = {name: number for number, name in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), start=1)}

YMD = re.compile(r"(?<!\d)(\d{4})\s*(?:[-./]|년)\s*(\d{1,2})\s*(?:[-./]|월)\s*(\d{1,2})(?!\d)\s*일?")
DMY = re.compile(r"(?<![A-Za-z0-9])(\d{1,2})\s?([A-Za-z]{3,9})\.?,?\s?(\d{4}|\d{2})(?![0-9])")
MDY = re.compile(r"(?<![A-Za-z])([A-Za-z]{3,9})\.?\s+(\d{1,2}),?\s+(\d{4})(?!\d)")
MERIDIEM = r"오전|오후|AM|PM|A\.M\.|P\.M\."
TIME = re.compile(
    rf"(?:(?P<before>{MERIDIEM})\s*)?(?<!\d)(?P<hour>\d{{1,2}})\s*(?::|시\s*)(?P<minute>\d{{2}})(?!\d)\s*분?"
    rf"(?:\s*(?P<after>{MERIDIEM})(?![A-Za-z]))?",
    re.IGNORECASE,
)
PLUS_DAYS = re.compile(r"\(?\s*\+\s*([1-3])\s*(?:일|days?|d)?\s*\)?", re.IGNORECASE)
WEEKDAY = re.compile(
    r"\(\s*(?:[월화수목금토일](?:요일)?|(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*\.?)\s*\)"
    r"|(?<![A-Za-z])(?:mon|tues?|wed|thur?s?|fri|sat|sun)(?:day)?\b\.?,?"
    r"|[월화수목금토일]요일",
    re.IGNORECASE,
)
# 편명: 항공사 코드(영문 2자 또는 영문·숫자 1자씩) + 숫자 1~4자. 터미널 표기(T1 등)는 항공사 코드로 보지 않는다.
FLIGHT_NUMBER = re.compile(r"(?<![A-Za-z0-9])(?!T\d)([A-Z]{2}|[A-Z]\d|\d[A-Z])[ ]?(\d{1,4})(?![A-Za-z0-9])")
ARROW = re.compile(r"\s*(?:->|→|⇒|➔|➝|>>)\s*")
DEPART_LABEL = r"출발|departure|departs?|departing"
ARRIVE_LABEL = r"도착|arrival|arrives?|arriving"
LABEL_LINE = re.compile(
    rf"^\s*(?:(?P<departure>{DEPART_LABEL})|(?P<arrival>{ARRIVE_LABEL}))(?![A-Za-z가-힣])\s*[:：]?\s*(?P<rest>.*)$",
    re.IGNORECASE,
)
# 편명 앞에 붙는 말(항공사 이름만 남기려고 뺀다)
AIRLINE_LABEL = re.compile(r"운항\s*항공사|항공사|항공편명?|편명|operated\s+by|airline|carrier|flight(?:\s+no\.?)?", re.IGNORECASE)
LEADING_TAG = re.compile(r"^\s*[A-Za-z가-힣]+\s*[:：]\s*")


def _normalize(text):
    text = unicodedata.normalize("NFKC", text or "")
    return [re.sub(r"[ \t ]+", " ", line).strip() for line in text.splitlines()]


def _month(word):
    word = word.lower()
    number = MONTHS.get(word[:3])
    full = date(2000, number, 1).strftime("%B").lower() if number else ""
    return number if number and (len(word) == 3 or full.startswith(word) or word == "sept") else None


def _year(text):
    year = int(text)
    return 2000 + year if year < 100 else year


def _find_date(text):
    """처음 나오는 연도 있는 날짜 -> (YYYY-MM-DD, 위치). 없거나 날짜가 아니면 (None, None)."""
    found = []
    for match in YMD.finditer(text):
        found.append((match.start(), match.span(), (int(match[1]), int(match[2]), int(match[3]))))
    for match in DMY.finditer(text):
        month = _month(match[2])
        if month:
            found.append((match.start(), match.span(), (_year(match[3]), month, int(match[1]))))
    for match in MDY.finditer(text):
        month = _month(match[1])
        if month:
            found.append((match.start(), match.span(), (int(match[3]), month, int(match[2]))))
    if not found:
        return None, None
    _, span, (year, month, day) = min(found)
    try:
        return date(year, month, day).isoformat(), span
    except ValueError:
        return None, None


def _find_times(text):
    times = []
    for match in TIME.finditer(text):
        hour, minute = int(match["hour"]), int(match["minute"])
        meridiem = (match["before"] or match["after"] or "").upper().replace(".", "")
        if meridiem:
            if not 1 <= hour <= 12:
                return None  # '오후 15:30' 같은 표기는 해석하지 않는다.
            hour = hour % 12 + (12 if meridiem in ("오후", "PM") else 0)
        if hour > 23 or minute > 59:
            return None
        times.append((f"{hour:02d}:{minute:02d}", match.span()))
    return times


def _cut(text, span):
    return text[: span[0]] + " " + text[span[1]:]


def _side(text):
    """출발 또는 도착 한쪽('2026년 3월 8일 08:35, 인천국제공항 T1') -> 값 사전. 시각이 정확히 하나가 아니면 None."""
    day, span = _find_date(text)
    if span:
        text = _cut(text, span)
    times = _find_times(text)
    if not times or len(times) != 1:
        return None
    clock, span = times[0]
    text = _cut(text, span)
    plus = PLUS_DAYS.search(text)
    if plus:
        text = _cut(text, plus.span())
    text = WEEKDAY.sub(" ", text)
    text = LEADING_TAG.sub("", text)

    written = [code for code in re.findall(r"(?<![A-Za-z])([A-Z]{3})(?![A-Za-z])", text) if code in airports.codes()]
    distinct = list(dict.fromkeys(written))
    name = re.sub(r"\(\s*[A-Z]{3}\s*\)", " ", text)
    for code in distinct:
        name = re.sub(rf"(?<![A-Za-z]){code}(?![A-Za-z])", " ", name)
    name = re.sub(r"\s+", " ", name).strip(" ,|·/-–—:()")
    if len(distinct) > 1:
        code = None  # 코드가 둘 이상 적혀 있으면 어느 쪽인지 정하지 않는다.
    else:
        code = distinct[0] if distinct else airports.resolve_code(name)
    return {
        "date": day,
        "time": clock,
        "plus_days": int(plus[1]) if plus else 0,
        "code": code,
        "name": name or None,
    }


def _segment(departure, arrival, flight_number, airline_name):
    arrival_date = arrival["date"]
    if departure["date"]:
        shifted = (date.fromisoformat(departure["date"]) + timedelta(days=arrival["plus_days"])).isoformat()
        if arrival_date is None:
            arrival_date = shifted  # 도착 날짜 없이 시각만 있으면 출발일(+N일 표기가 있으면 그만큼 뒤)이다.
        elif arrival["plus_days"] and arrival_date != shifted:
            arrival_date = "conflict"  # 날짜와 +N일 표기가 맞지 않으면 검증에서 막힌다.
    return {
        "airline_name": airline_name,
        "flight_number": flight_number,
        "departure_airport_code": departure["code"],
        "departure_airport_name": departure["name"],
        "arrival_airport_code": arrival["code"],
        "arrival_airport_name": arrival["name"],
        "departure_date": departure["date"],
        "departure_time": departure["time"],
        "arrival_date": arrival_date,
        "arrival_time": arrival["time"],
        "direction": None,
        "notes": [],
    }


def _flight_numbers(lines):
    """줄마다의 편명 -> [(줄 번호, 편명, 그 줄에서 편명 앞의 글자)]."""
    found = []
    for index, line in enumerate(lines):
        for match in FLIGHT_NUMBER.finditer(line):
            found.append((index, f"{match[1]}{match[2]}", line[: match.start()]))
    return found


def _airline_name(prefix):
    """편명 앞의 글자에서 항공사 이름만(라벨을 빼고, 짧은 이름일 때만)."""
    name = AIRLINE_LABEL.sub(" ", prefix)
    name = re.sub(r"\s+", " ", LEADING_TAG.sub("", name)).strip(" ,|·/-–—:()")
    if 2 <= len(name) <= 40 and not re.search(r"\d", name) and re.search(r"[A-Za-z가-힣ぁ-ヿ一-鿿]", name):
        return name
    return None


def _label_segments(lines, flights):
    events = []
    for index, line in enumerate(lines):
        match = LABEL_LINE.match(line)
        if not match:
            continue
        side = _side(match["rest"])
        if side is None:
            continue  # 시각이 없는 안내 문장('출발 2시간 전까지 ...')은 구간이 아니다.
        events.append(("departure" if match["departure"] else "arrival", index, side))
    if not events:
        return None, NO_SEGMENTS
    kinds = [kind for kind, _, _ in events]
    if len(events) % 2 or kinds != ["departure", "arrival"] * (len(events) // 2):
        return None, AMBIGUOUS
    pairs = [(events[i], events[i + 1]) for i in range(0, len(events), 2)]

    numbers = list(dict.fromkeys(number for _, number, _ in flights))
    if len(numbers) != len(pairs):
        return None, FLIGHT_COUNT
    segments = []
    for order, ((_, start, departure), (_, end, arrival)) in enumerate(pairs):
        # 편명은 문서에 처음 나온 순서대로 구간에 붙인다. 그 편명이 이 구간 근처
        # (앞 구간의 도착 줄 뒤 ~ 다음 구간의 출발 줄 앞)에 실제로 있어야 한다.
        lower = pairs[order - 1][1][1] if order else -1
        upper = pairs[order + 1][0][1] if order + 1 < len(pairs) else len(lines)
        number = numbers[order]
        nearby = [prefix for line, value, prefix in flights if value == number and lower < line < upper]
        if not nearby:
            return None, FLIGHT_COUNT
        segments.append(_segment(departure, arrival, number, _airline_name(nearby[0])))
    return segments, None


def _arrow_segments(lines):
    segments = []
    for line in lines:
        parts = ARROW.split(line, maxsplit=1)
        if len(parts) != 2:
            continue
        left, right = parts
        matches = list(FLIGHT_NUMBER.finditer(left))
        if len(matches) != 1:
            if _find_times(left) and _find_times(right):
                return None, AMBIGUOUS  # 시각이 있는 구간 줄인데 편명이 없거나 여러 개다.
            continue
        match = matches[0]
        departure, arrival = _side(_cut(left, match.span())), _side(right)
        if departure is None or arrival is None:
            continue
        segments.append(_segment(departure, arrival, f"{match[1]}{match[2]}", _airline_name(left[: match.start()])))
    return segments, None


def _moment(day, clock):
    return datetime.fromisoformat(f"{day}T{clock}")


def _check(segments, flights, today):
    if not segments:
        return NO_SEGMENTS
    if len(segments) > MAX_SEGMENTS:
        return AMBIGUOUS
    if len({number for _, number, _ in flights}) != len(segments):
        return FLIGHT_COUNT
    required = ("flight_number", "departure_airport_code", "arrival_airport_code",
                "departure_date", "departure_time", "arrival_date", "arrival_time")
    if any(not segment[field] for segment in segments for field in required):
        return INCOMPLETE
    document = normalize(FLIGHT, {"itineraries": [{"status": None, "segments": segments}]})
    errors, _ = check(FLIGHT, document)
    if errors:
        return INVALID
    keys = [(segment["flight_number"], segment["departure_date"]) for segment in segments]
    if len(set(keys)) != len(keys):
        return DUPLICATE
    ordered = sorted(segments, key=lambda s: _moment(s["departure_date"], s["departure_time"]))
    for segment in ordered:
        departed = _moment(segment["departure_date"], segment["departure_time"])
        landed = _moment(segment["arrival_date"], segment["arrival_time"])
        if not (today - timedelta(days=PAST_DAYS) <= departed.date() <= today + timedelta(days=FUTURE_DAYS)):
            return OUT_OF_RANGE
        if not MIN_DURATION <= landed - departed <= MAX_DURATION:
            return OUT_OF_RANGE
    for previous, current in zip(ordered, ordered[1:]):
        landed = _moment(previous["arrival_date"], previous["arrival_time"])
        gap = _moment(current["departure_date"], current["departure_time"]) - landed
        if gap < CONNECTION_WINDOW and previous["arrival_airport_code"] != current["departure_airport_code"]:
            return CONNECTION
    return None


def parse(text, today=None):
    lines = [line for line in _normalize(text) if line]
    flights = _flight_numbers(lines)
    arrow, reason = _arrow_segments(lines)
    if reason:
        return ParseOutcome(None, reason)
    labeled, label_reason = _label_segments(lines, flights)
    if arrow and (labeled or label_reason != NO_SEGMENTS):
        return ParseOutcome(None, AMBIGUOUS)  # 두 형식이 섞여 있으면 어느 쪽이 구간인지 정하지 않는다.
    segments = arrow or labeled
    if not segments:
        return ParseOutcome(None, label_reason or NO_SEGMENTS)
    reason = _check(segments, flights, today or date.today())
    if reason:
        return ParseOutcome(None, reason)
    segments.sort(key=lambda s: _moment(s["departure_date"], s["departure_time"]))
    document = {"itineraries": [{"status": None, "segments": segments}]}
    infer_directions(document)  # 가는 편·오는 편: 이미지 병합·여행 만들기와 같은 규칙
    return ParseOutcome(document, None)
