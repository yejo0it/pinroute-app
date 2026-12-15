"""
일정 카드 사이 이동 구간 상세(trips.legs) 테스트. Google Routes·NAVITIME은 모두 모킹하고,
응답 해석은 응답 형식을 따른 고정 데이터로 확인한다(NAVITIME 고정 데이터의 node_id·좌표는 가상 값이다).
"""

from datetime import date, time, timedelta
from unittest import mock
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from .. import legs, routes, transit
from ..models import FlightSegment, ItineraryItem, NavitimeUsage, Trip

User = get_user_model()

SHIBUYA = (35.6580, 139.7016)
TOKYO_TOWER = (35.6586, 139.7454)
NARITA = (35.7720, 140.3929)
FAR_AWAY = (13.7563, 100.5018)  # 방콕: 지원 지역 밖

# NAVITIME route_transit 응답 형식(공식 사양의 구조)을 따른 가상 경로. 역·행선지 이름, node_id, 좌표, 시각, 소요 시간, 요금,
# 거리, 노선색, 역 번호는 모두 지어낸 값이다(실제 응답에서 가져온 값 없음). 노선·운영사 이름은 이 프로젝트의 노선·운영사
# 사전(trips.line_names·station_names.COMPANIES, 독립적으로 작성)에 있는 이름을 써서 한국어 변환 기능도 확인한다.
NAVITIME_ROUTE = {
    "items": [
        {
            "summary": {
                "move": {
                    "time": 33, "distance": 9300, "transit_count": 1,
                    "reference_fare": {"lowest_total_ticket": 310.0, "lowest_total_ic": 304.0},
                }
            },
            "sections": [
                {"type": "point", "name": "start", "coord": {"lat": 35.6000, "lon": 139.7000}},
                {"type": "move", "move": "walk", "from_time": "2030-01-07T09:00:00+09:00", "time": 3, "distance": 210},
                {"type": "point", "name": "架空台", "node_id": "TEST0001", "node_types": ["station"], "gateway": "北口",
                 "coord": {"lat": 35.6010, "lon": 139.7010},
                 "numbering": {"departure": [{"symbol": "XA", "number": "03"}]}},
                {"type": "move", "move": "local_train", "next_transit": True, "transfer_seconds": 240,
                 "from_time": "2030-01-07T09:05:00+09:00", "time": 7, "line_name": "ＪＲ京葉線",
                 "transport": {"name": "ＪＲ京葉線", "color": "#3366CC", "company": {"id": "T1", "name": "ＪＲ東日本"},
                               "links": [{"name": "ＪＲ京葉線", "direction": "up",
                                          "destination": {"id": "TEST0009", "name": "模擬浜"},
                                          "from": {"id": "TEST0001", "name": "架空台"}, "to": {"id": "TEST0002", "name": "仮想橋"}}]}},
                {"type": "point", "name": "仮想橋", "node_id": "TEST0002", "node_types": ["station"],
                 "coord": {"lat": 35.6150, "lon": 139.7150},
                 "numbering": {"arrival": [{"symbol": "XA", "number": "05"}], "departure": [{"symbol": "XB", "number": "01"}]}},
                {"type": "move", "move": "local_train", "from_time": "2030-01-07T09:16:00+09:00", "time": 9,
                 "line_name": "東京メトロ銀座線",
                 "transport": {"name": "東京メトロ銀座線", "color": "#CC6633", "company": {"id": "T2", "name": "東京地下鉄"},
                               "links": [{"name": "東京メトロ銀座線", "destination": {"id": "TEST0010", "name": "試験終点"},
                                          "from": {"id": "TEST0002", "name": "仮想橋"}, "to": {"id": "TEST0003", "name": "試験町"}}]}},
                {"type": "point", "name": "試験町", "node_id": "TEST0003", "node_types": ["station"], "gateway": "B2口",
                 "coord": {"lat": 35.6300, "lon": 139.7300}, "numbering": {"arrival": [{"symbol": "XB", "number": "04"}]}},
                {"type": "move", "move": "walk", "from_time": "2030-01-07T09:25:00+09:00", "time": 8, "distance": 612},
                {"type": "point", "name": "goal", "coord": {"lat": 35.6350, "lon": 139.7350}},
            ],
        }
    ]
}

GOOGLE_ROUTE = {
    "routes": [
        {
            "duration": "2246s", "distanceMeters": 7147,
            "legs": [{"steps": [
                {"distanceMeters": 227, "staticDuration": "228s", "travelMode": "WALK"},
                {"distanceMeters": 1671, "staticDuration": "311s", "travelMode": "TRANSIT",
                 "transitDetails": {
                     "stopDetails": {"arrivalStop": {"name": "시청역"}, "arrivalTime": "2026-10-22T02:19:55Z",
                                     "departureStop": {"name": "국립민속박물관"}, "departureTime": "2026-10-22T02:14:44Z"},
                     "transitLine": {"name": "서울 마을버스", "color": "#0abb0c", "nameShort": "종로11"}, "stopCount": 4}},
                {"distanceMeters": 215, "staticDuration": "215s", "travelMode": "WALK"},
                {"staticDuration": "60s", "travelMode": "WALK"},
                {"staticDuration": "0s", "travelMode": "WALK"},
                {"distanceMeters": 4879, "staticDuration": "600s", "travelMode": "TRANSIT",
                 "transitDetails": {
                     "stopDetails": {"arrivalStop": {"name": "홍대입구"}, "arrivalTime": "2026-10-22T02:37:00Z",
                                     "departureStop": {"name": "시청"}, "departureTime": "2026-10-22T02:27:00Z"},
                     "transitLine": {"name": "서울 지하철 2호선", "color": "#35b12b", "nameShort": "2호선"}, "stopCount": 5}},
                {"distanceMeters": 82, "staticDuration": "83s", "travelMode": "WALK"},
            ]}],
        }
    ]
}


# 한국어 역 이름 데이터(실제로는 data/station_names_ja_ko.json). 테스트에서는 몇 개만 주입한다.
STATION_INDEX = {  # 가상 역(NAVITIME_ROUTE)의 한국어 이름 데이터(테스트용으로 지어낸 값)
    "架空台": [(35.6012, 139.7008, "가쿠다이역")],
    "仮想橋": [(35.6152, 139.7148, "가소바시역")],
    "試験町": [(35.6298, 139.7302, "시켄마치역")],
    "模擬浜": [(35.6500, 139.7500, "모기하마역")],
}


def with_station_data(index=STATION_INDEX):
    return mock.patch("trips.station_names._load_index", return_value=index)


class ParseNavitimeOriginalNamesTests(SimpleTestCase):
    """기본값: NAVITIME 응답의 역·노선·운영사·출구 이름을 원문 그대로 보여준다(이용규약 제5조 제7항 개변·번역 금지)."""

    def test_names_are_shown_as_given(self):
        with with_station_data():  # 한국어 데이터가 있어도 쓰지 않는다
            route = legs.parse_navitime(NAVITIME_ROUTE, with_times=True)
        walk1, jr, metro, walk2 = route["steps"]
        self.assertEqual(walk1["description"], "도보 3분 · 210m · 架空台 北口까지")
        self.assertEqual((jr["line_name"], jr["train_type"], jr["operator"]), ("ＪＲ京葉線", "", "ＪＲ東日本"))
        self.assertEqual((jr["from_stop"], jr["to_stop"], jr["direction"]), ("架空台", "仮想橋", "模擬浜行"))
        self.assertEqual((jr["from_stop_ja"], jr["line_name_ja"]), ("架空台", "ＪＲ京葉線"))
        self.assertEqual((metro["line_name"], metro["operator"], metro["to_stop"]), ("東京メトロ銀座線", "東京地下鉄", "試験町"))
        self.assertEqual(walk2["description"], "試験町 B2口에서 도보 8분 · 610m")
        self.assertEqual((jr["from_number"], route["fare_label"]), ("XA03", "¥304"))


@override_settings(NAVITIME_TRANSLATE_NAMES=True)
class ParseNavitimeTests(SimpleTestCase):
    """한국어 변환을 켠 경우(NAVITIME_TRANSLATE_NAMES=1): 기존 변환 기능은 그대로 남아 있다."""

    def test_korean_names_with_originals_templates_and_numbers(self):
        with with_station_data():
            route = legs.parse_navitime(NAVITIME_ROUTE, with_times=True)
        self.assertEqual((route["total_minutes"], route["fare_label"]), (33, "¥304"))  # IC 요금
        walk1, jr, metro, walk2 = route["steps"]
        # 도보: 한국어 템플릿 + 역 이름은 한국어(원어), 출구는 한국어로
        self.assertEqual(walk1["description"], "도보 3분 · 210m · 가쿠다이역(架空台駅) 북쪽 출구까지")
        self.assertEqual(walk1["start_time"], "09:00")
        # 탑승: 노선·운영사·행선지·역·역 번호·환승 시간
        self.assertEqual(
            {key: jr[key] for key in ("line_name", "line_name_ja", "operator", "operator_ja", "from_stop", "from_stop_ja",
                                      "to_stop", "to_stop_ja", "from_number", "to_number", "direction", "direction_ja",
                                      "transfer_minutes", "minutes", "start_time", "line_color")},
            {"line_name": "JR게이요선", "line_name_ja": "JR京葉線", "operator": "JR동일본", "operator_ja": "JR東日本",
             "from_stop": "가쿠다이역", "from_stop_ja": "架空台駅", "to_stop": "가소바시역", "to_stop_ja": "仮想橋駅",
             "from_number": "XA03", "to_number": "XA05", "direction": "모기하마행", "direction_ja": "模擬浜行",
             "transfer_minutes": 4, "minutes": 7, "start_time": "09:05", "line_color": "#3366CC"},
        )
        self.assertEqual((jr["train_type"], jr["train_type_ja"]), ("", ""))  # 보통 열차는 종별을 따로 보여주지 않는다
        self.assertEqual((metro["line_name"], metro["operator"], metro["from_stop"], metro["to_stop"], metro["transfer_minutes"]),
                         ("도쿄메트로 긴자선", "도쿄메트로", "가소바시역", "시켄마치역", None))
        self.assertEqual(metro["direction"], "試験終点行")  # 확보하지 못한 행선지는 원어 그대로
        self.assertEqual(walk2["description"], "시켄마치역(試験町駅) B2 출구에서 도보 8분 · 610m")  # 하차 후 도보

    def test_unregistered_stations_keep_the_original(self):
        with with_station_data({}):  # 데이터가 없거나 모르는 역
            route = legs.parse_navitime(NAVITIME_ROUTE, with_times=True)
        walk1, jr, _, walk2 = route["steps"]
        self.assertEqual(walk1["description"], "도보 3분 · 210m · 架空台駅 북쪽 출구까지")  # 출구는 규칙으로만 바꾼다
        self.assertEqual((jr["from_stop"], jr["from_stop_ja"], jr["to_stop"], jr["direction"]),
                         ("架空台駅", "架空台駅", "仮想橋駅", "模擬浜行"))
        self.assertEqual(walk2["description"], "試験町駅 B2 출구에서 도보 8분 · 610m")

    def test_start_times_are_hidden_when_departure_is_unknown(self):
        with with_station_data():
            route = legs.parse_navitime(NAVITIME_ROUTE, with_times=False)
        self.assertEqual({step["start_time"] for step in route["steps"]}, {""})

    def test_unreadable_response_is_none(self):
        self.assertIsNone(legs.parse_navitime({"items": []}, True))
        self.assertIsNone(legs.parse_navitime({}, True))
        self.assertIsNone(legs.parse_navitime(None, True))

    def test_default_color_when_missing(self):
        payload = {"items": [{"summary": {"move": {"time": 5}}, "sections": [
            {"type": "move", "move": "local_train", "time": 5, "line_name": "무명선", "transport": {}}]}]}
        step = legs.parse_navitime(payload, True)["steps"][0]
        self.assertEqual((step["line_color"], step["line_name"]), ("#64748b", "무명선"))  # 사전에 없는 이름은 원문 그대로
        self.assertEqual((step["from_stop"], step["direction"], step["operator"], step["transfer_minutes"]), ("", "", "", None))


class ParseGoogleTests(SimpleTestCase):
    def test_merges_walks_and_reads_lines_stops_and_counts(self):
        route = legs.parse_google_transit(GOOGLE_ROUTE, ZoneInfo("Asia/Seoul"), 11 * 60, with_times=True)
        self.assertEqual(route["total_minutes"], 37)
        kinds = [step["type"] for step in route["steps"]]
        self.assertEqual(kinds, ["walk", "transit", "walk", "transit", "walk"])  # 연속된 도보는 하나로 합친다
        bus, subway = route["steps"][1], route["steps"][3]
        self.assertEqual((bus["line_name"], bus["line_color"], bus["from_stop"], bus["to_stop"], bus["stop_count"]),
                         ("종로11", "#0abb0c", "국립민속박물관", "시청역", 4))
        self.assertEqual((subway["line_name"], subway["stop_count"], subway["minutes"], subway["start_time"]),
                         ("2호선", 5, 10, "11:27"))  # 02:27Z = 서울 11:27
        self.assertEqual(route["steps"][0]["description"], "도보 4분 · 230m · 국립민속박물관까지")
        self.assertIsNone(route["fare_label"])  # Google 응답에는 요금을 요청하지 않는다

    def test_empty_or_broken_is_none(self):
        self.assertIsNone(legs.parse_google_transit({}, ZoneInfo("Asia/Seoul"), 600, True))
        self.assertIsNone(legs.parse_google_transit({"routes": [{"duration": "60s", "legs": [{"steps": []}]}]},
                                                    ZoneInfo("Asia/Seoul"), 600, True))


def walk_matrix(seconds):
    return lambda points, mode, **kwargs: {(0, 1): routes.Leg(mode, seconds[mode], 1000) if seconds.get(mode) else None}


class FakeItem:
    def __init__(self, pk, kind, point, time_value=None, expected=None, stay=None):
        self.id, self.kind, self.time, self.expected_arrival, self.stay_minutes = pk, kind, time_value, expected, stay
        self.stops = [{"lat": point[0], "lng": point[1]}]


@override_settings(NAVITIME_MOCK=False)
class DayLegsTests(TestCase):
    """여행 상세 진입·새로고침·일정 변경 때의 이동 구간: 일본 대중교통은 NAVITIME을 부르지 않고 '상세 경로 확인하기'로 둔다."""

    def setUp(self):
        cache.clear()
        self.day = date(2030, 1, 7)

    def run_legs(self, items, matrix, navitime=None, google=None, env=None):
        env = {"GOOGLE_ROUTES_API_KEY": "k", "NAVITIME_RAPIDAPI_KEY": "k", **(env or {})}
        with mock.patch.dict("os.environ", env), \
                mock.patch("trips.routes.travel_matrix", side_effect=matrix) as m, \
                mock.patch("trips.transit.request", return_value=navitime) as nav, \
                mock.patch("trips.routes._post_directions", return_value=google or {}) as g:
            result = legs.day_legs(items, self.day, user_id=1)
        return result, m, nav, g

    def test_short_distance_is_walk_only(self):
        items = [FakeItem(1, "sight", SHIBUYA), FakeItem(2, "sight", (35.6600, 139.7020))]
        result, _, nav, _ = self.run_legs(items, walk_matrix({"WALK": 480}))
        nav.assert_not_called()
        self.assertEqual(len(result), 1)
        leg = result[0]
        self.assertEqual((leg["from_item_id"], leg["to_item_id"], leg["status"], leg["mode"], leg["total_minutes"]),
                         (1, 2, "ok", "walk", 8))
        self.assertEqual([step["type"] for step in leg["steps"]], ["walk"])

    def test_japan_transit_is_lazy_and_never_called_on_load(self):
        items = [FakeItem(1, "sight", SHIBUYA, expected=time(9, 0), stay=60), FakeItem(2, "sight", TOKYO_TOWER)]
        result, matrix, nav, _ = self.run_legs(items, walk_matrix({"WALK": 5400, "DRIVE": 900}), navitime=NAVITIME_ROUTE)
        nav.assert_not_called()
        leg = result[0]
        self.assertEqual((leg["mode"], leg["lazy"], leg["steps"], leg["total_minutes"]), ("transit", True, [], 0))
        self.assertIn("weekday-0600", leg["transit_key"])  # 출발 = 예상 도착 9:00 + 체류 60분
        self.assertTrue(leg["maps_url"].startswith("https://www.google.com/maps/dir/?api=1&origin=35.658%2C139.7016"))
        self.assertIn("travelmode=transit", leg["maps_url"])
        self.assertNotIn("DRIVE", [call.args[1] for call in matrix.call_args_list])  # 자동차 시간도 아직 부르지 않는다

    def test_loaded_transit_is_not_kept_for_reload(self):
        # NAVITIME 응답은 캐시하지 않는다(이용규약 제5조 제5항): 조회한 뒤 다시 불러와도 '상세 경로 확인하기'다.
        items = [FakeItem(1, "sight", SHIBUYA), FakeItem(2, "sight", TOKYO_TOWER)]
        with mock.patch.dict("os.environ", {"GOOGLE_ROUTES_API_KEY": "k", "NAVITIME_RAPIDAPI_KEY": "k"}), \
                mock.patch("trips.routes.travel_matrix", side_effect=walk_matrix({"WALK": 5400})), \
                mock.patch("trips.transit.request", return_value=NAVITIME_ROUTE):
            loaded = legs.load_transit_leg(SHIBUYA, TOKYO_TOWER, self.day, None, 1, routes.Budget(1))
        result, _, nav, _ = self.run_legs(items, walk_matrix({"WALK": 5400}))
        nav.assert_not_called()
        self.assertEqual(result[0]["transit_key"], loaded["transit_key"])
        self.assertEqual((result[0]["mode"], result[0]["lazy"], result[0]["steps"]), ("transit", True, []))
        self.assertFalse([key for key in cache._cache if "navitime" in str(key)])  # 서버 메모리에도 남기지 않는다

    def test_changed_departure_needs_a_new_lookup(self):
        before = [FakeItem(1, "sight", SHIBUYA, time_value=time(10, 0), stay=60), FakeItem(2, "sight", TOKYO_TOWER)]
        after = [FakeItem(1, "sight", SHIBUYA, time_value=time(13, 0), stay=60), FakeItem(2, "sight", TOKYO_TOWER)]
        first, *_ = self.run_legs(before, walk_matrix({"WALK": 5400}))
        second, *_ = self.run_legs(after, walk_matrix({"WALK": 5400}))
        self.assertNotEqual(first[0]["transit_key"], second[0]["transit_key"])

    def test_monthly_limit_used_up_shows_taxi_and_google_maps_link(self):
        NavitimeUsage.objects.create(key=transit._month_key(transit._now()), count=450)
        items = [FakeItem(1, "sight", SHIBUYA), FakeItem(2, "sight", TOKYO_TOWER)]
        result, _, nav, _ = self.run_legs(items, walk_matrix({"WALK": 5400, "DRIVE": 600}), navitime=NAVITIME_ROUTE)
        nav.assert_not_called()
        leg = result[0]
        self.assertEqual((leg["mode"], leg["transit_error"], leg.get("lazy")), ("drive", "limit", None))
        self.assertIn("travelmode=transit", leg["maps_url"])

    def test_without_navitime_key_shows_taxi_and_google_maps_link(self):
        items = [FakeItem(1, "sight", SHIBUYA), FakeItem(2, "sight", TOKYO_TOWER)]
        result, _, nav, _ = self.run_legs(items, walk_matrix({"WALK": 5400}), env={"NAVITIME_RAPIDAPI_KEY": ""})
        nav.assert_not_called()
        self.assertEqual((result[0]["mode"], result[0]["total_minutes"], result[0]["transit_error"]), ("walk", 90, "disabled"))
        self.assertIn("maps_url", result[0])

    def test_korea_uses_google_transit_not_navitime(self):
        seoul_a, seoul_b = (37.5796, 126.9770), (37.5563, 126.9236)
        items = [FakeItem(1, "sight", seoul_a), FakeItem(2, "sight", seoul_b)]
        result, _, nav, g = self.run_legs(items, walk_matrix({"WALK": 9000}), google=GOOGLE_ROUTE)
        nav.assert_not_called()
        self.assertEqual(result[0]["mode"], "transit")
        self.assertEqual(result[0]["steps"][3]["line_name"], "2호선")
        self.assertNotIn("lazy", result[0])
        self.assertNotIn("maps_url", result[0])  # 일본 밖은 기존과 같다

    def test_korea_without_transit_falls_back_to_taxi_then_walk_then_not_found(self):
        seoul_a, seoul_b = (37.5796, 126.9770), (37.5563, 126.9236)
        items = [FakeItem(1, "sight", seoul_a), FakeItem(2, "sight", seoul_b)]
        result, *_ = self.run_legs(items, walk_matrix({"WALK": 5400, "DRIVE": 900}))
        self.assertEqual((result[0]["mode"], result[0]["total_minutes"]), ("drive", 15))
        self.assertIn("택시·차량 15분", result[0]["steps"][0]["description"])
        cache.clear()
        result, *_ = self.run_legs(items, walk_matrix({"WALK": 5400}))
        self.assertEqual((result[0]["mode"], result[0]["total_minutes"]), ("walk", 90))
        cache.clear()
        result, *_ = self.run_legs(items, walk_matrix({}))
        self.assertEqual((result[0]["status"], result[0]["steps"]), ("not_found", []))  # 만들어 채우지 않는다

    def test_flights_and_unsupported_regions(self):
        flight = FakeItem(2, "flight", NARITA)
        flight.stops = [{"lat": 37.46, "lng": 126.44}, {"lat": NARITA[0], "lng": NARITA[1]}]  # 인천 -> 나리타
        items = [FakeItem(1, "sight", SHIBUYA), flight, FakeItem(3, "sight", TOKYO_TOWER),
                 FakeItem(4, "sight", FAR_AWAY)]
        result, *_ = self.run_legs(items, walk_matrix({"WALK": 5400}), navitime=NAVITIME_ROUTE)
        pairs = [(leg["from_item_id"], leg["to_item_id"]) for leg in result]
        self.assertNotIn((1, 2), pairs)  # 항공편 앞에는 구간이 없다
        self.assertIn((2, 3), pairs)  # 항공편 다음 카드는 도착 공항에서 출발한다
        self.assertNotIn((3, 4), pairs)  # 지원 지역 밖은 표시하지 않는다

    def test_without_routes_key_returns_nothing(self):
        items = [FakeItem(1, "sight", SHIBUYA), FakeItem(2, "sight", TOKYO_TOWER)]
        result, m, *_ = self.run_legs(items, walk_matrix({"WALK": 60}), env={"GOOGLE_ROUTES_API_KEY": ""})
        self.assertEqual(result, [])
        m.assert_not_called()


@override_settings(NAVITIME_MOCK=False, NAVITIME_MONTHLY_REQUESTS=450, NAVITIME_USER_DAILY_REQUESTS=20, NAVITIME_PER_MINUTE=50)
class LoadTransitLegTests(TestCase):
    """펼친 구간 하나만 NAVITIME으로 조회: 해석·재사용·실패와 대체 링크·호출 수."""

    def setUp(self):
        cache.clear()
        self.day = date(2030, 1, 7)

    def load(self, navitime=NAVITIME_ROUTE, minute=10 * 60, env=None, matrix=None, user_id=1):
        env = {"GOOGLE_ROUTES_API_KEY": "k", "NAVITIME_RAPIDAPI_KEY": "k", **(env or {})}
        with mock.patch.dict("os.environ", env), \
                mock.patch("trips.routes.travel_matrix", side_effect=matrix or walk_matrix({"WALK": 5400, "DRIVE": 900})), \
                mock.patch("trips.transit.request", return_value=navitime) as nav:
            leg = legs.load_transit_leg(SHIBUYA, TOKYO_TOWER, self.day, minute, user_id, routes.Budget(user_id))
        return leg, nav

    def month_count(self):
        usage = NavitimeUsage.objects.filter(key=transit._month_key(transit._now())).first()
        return usage.count if usage else 0

    def test_loads_route_with_times(self):
        leg, nav = self.load()
        nav.assert_called_once()
        self.assertTrue(nav.call_args.args[2].endswith("T10:00:00"))
        self.assertEqual((leg["mode"], leg["total_minutes"], leg["fare_label"]), ("transit", 33, "¥304"))
        self.assertEqual([s["type"] for s in leg["steps"]], ["walk", "transit", "transit", "walk"])
        self.assertEqual(leg["steps"][1]["start_time"], "09:05")
        self.assertIn("maps_url", leg)
        self.assertEqual(self.month_count(), 1)

    def test_unknown_departure_hides_step_times(self):
        leg, nav = self.load(minute=None)
        self.assertTrue(nav.call_args.args[2].endswith("T11:00:00"))  # 대표 시각으로 노선만 찾는다
        self.assertEqual({step["start_time"] for step in leg["steps"]}, {""})

    def test_every_open_is_a_new_lookup(self):
        # 응답을 캐시하지 않으므로 다시 펼치면 새로 조회한다(실제 호출 수도 그만큼 센다).
        self.load()
        _, nav = self.load()
        nav.assert_called_once()
        self.assertEqual(self.month_count(), 2)

    def test_no_route_falls_back_without_being_remembered(self):
        leg, _ = self.load(navitime={"items": []})
        self.assertEqual((leg["mode"], leg["total_minutes"], leg["transit_error"]), ("drive", 15, "not_found"))
        self.assertIn("travelmode=transit", leg["maps_url"])
        _, nav = self.load(navitime={"items": []})
        nav.assert_called_once()

    def test_failure_or_timeout_falls_back_but_can_be_tried_again(self):
        leg, _ = self.load(navitime=None)
        self.assertEqual((leg["mode"], leg["transit_error"]), ("drive", "error"))
        leg, nav = self.load()
        nav.assert_called_once()
        self.assertEqual(leg["mode"], "transit")

    def test_no_key_does_not_call(self):
        leg, nav = self.load(env={"NAVITIME_RAPIDAPI_KEY": ""})
        nav.assert_not_called()
        self.assertEqual(leg["transit_error"], "disabled")

    def test_monthly_user_and_minute_limits(self):
        with override_settings(NAVITIME_MONTHLY_REQUESTS=1):
            self.load()
            cache.clear()
            leg, nav = self.load()
        nav.assert_not_called()
        self.assertEqual(leg["transit_error"], "limit")

        NavitimeUsage.objects.all().delete()
        cache.clear()
        with override_settings(NAVITIME_USER_DAILY_REQUESTS=1):
            self.load(user_id=1)
            cache.clear()
            leg, nav = self.load(user_id=1)
            self.assertEqual(leg["transit_error"], "user_limit")
            nav.assert_not_called()
            cache.clear()
            _, nav = self.load(user_id=2)  # 다른 사용자는 조회할 수 있다
            nav.assert_called_once()

        NavitimeUsage.objects.all().delete()
        cache.clear()
        with override_settings(NAVITIME_PER_MINUTE=1):
            self.load(user_id=1)
            cache.clear()
            leg, _ = self.load(user_id=2)
            self.assertEqual(leg["transit_error"], "busy")


@override_settings(NAVITIME_MOCK=False)
class NavitimeUsageTests(TestCase):
    """실제 호출 수는 DB에서 원자적으로 센다. 한도를 넘으면 아무것도 올리지 않는다."""

    def count(self, key):
        usage = NavitimeUsage.objects.filter(key=key).first()
        return usage.count if usage else 0

    @override_settings(NAVITIME_MONTHLY_REQUESTS=2, NAVITIME_USER_DAILY_REQUESTS=1, NAVITIME_PER_MINUTE=50)
    def test_failed_limit_rolls_back_other_counters(self):
        now = transit._now()
        transit.reserve(1)
        with self.assertRaises(transit.TransitBudgetExceeded) as raised:
            transit.reserve(1)  # 사용자 하루 한도
        self.assertEqual(raised.exception.reason, "user_limit")
        self.assertEqual(self.count(transit._month_key(now)), 1)  # 월 수는 올라가지 않았다
        transit.reserve(2)
        with self.assertRaises(transit.TransitBudgetExceeded) as raised:
            transit.reserve(3)
        self.assertEqual(raised.exception.reason, "limit")
        self.assertEqual(self.count(transit._month_key(now)), 2)
        self.assertTrue(transit.exhausted())

    @override_settings(NAVITIME_MONTHLY_REQUESTS=450, NAVITIME_RESERVE=20, NAVITIME_PER_MINUTE=50, NAVITIME_MOCK=False)
    def test_response_headers_and_429_block_further_calls(self):
        transit._record_response(200, 300)
        self.assertFalse(transit.exhausted())
        transit._record_response(200, 15)  # 월 남은 횟수가 예비분 이하
        self.assertTrue(transit.exhausted())
        NavitimeUsage.objects.all().delete()
        transit._record_response(429, None)  # 분당 제한: 이번 분만 막는다
        self.assertFalse(transit.exhausted())
        with self.assertRaises(transit.TransitBudgetExceeded) as raised:
            transit.reserve(1)
        self.assertEqual(raised.exception.reason, "busy")

    @override_settings(NAVITIME_MOCK=False)
    def test_request_is_never_sent_while_testing(self):
        with mock.patch("urllib.request.urlopen") as urlopen:
            self.assertIsNone(transit.request(SHIBUYA, TOKYO_TOWER, "2030-01-07T10:00:00"))
        urlopen.assert_not_called()


@override_settings(NAVITIME_MOCK=True, DEBUG=True, NAVITIME_TRANSLATE_NAMES=True)
class NavitimeMockTests(TestCase):
    """개발 기본값: 모의 경로를 돌려주고 외부로 호출하지 않으며 호출 수를 세지 않는다."""

    def setUp(self):
        cache.clear()

    def load(self, origin=SHIBUYA, destination=TOKYO_TOWER):
        with mock.patch.dict("os.environ", {"GOOGLE_ROUTES_API_KEY": "k", "NAVITIME_RAPIDAPI_KEY": ""}), \
                mock.patch("trips.routes.travel_matrix", side_effect=walk_matrix({"WALK": 5400})), \
                mock.patch("urllib.request.urlopen") as urlopen:
            self.assertTrue(transit.enabled())
            leg = legs.load_transit_leg(origin, destination, date(2030, 1, 7), 600, 1, routes.Budget(1))
        urlopen.assert_not_called()
        return leg

    def test_mock_route_without_key_or_counting(self):
        leg = self.load()
        self.assertEqual((leg["mode"], leg["mock"]), ("transit", True))
        self.assertEqual([step["type"] for step in leg["steps"]], ["walk", "transit", "walk"])
        self.assertFalse(NavitimeUsage.objects.exists())

    def test_mock_uses_stations_near_the_real_origin_and_destination(self):
        index = {"渋谷": [(35.6580, 139.7016, "시부야역")], "神谷町": [(35.6629, 139.7451, "가미야초역")],
                 "上野": [(35.7138, 139.7773, "우에노역")]}
        with with_station_data(index):
            near = self.load()
            far = self.load(SHIBUYA, (35.7148, 139.7967))  # 아사쿠사: 멀어서 한 번 갈아탄다
        ride = near["steps"][1]
        self.assertEqual((ride["from_stop"], ride["to_stop"]), ("시부야역", "가미야초역"))
        self.assertEqual([step["type"] for step in far["steps"]], ["walk", "transit", "transit", "walk"])
        self.assertEqual((far["steps"][1]["from_stop"], far["steps"][2]["to_stop"]), ("시부야역", "우에노역"))
        self.assertTrue(far["steps"][1]["transfer_minutes"])
        self.assertGreater(far["total_minutes"], near["total_minutes"])

    def test_mock_is_never_used_in_production(self):
        with override_settings(DEBUG=False):
            self.assertFalse(transit.mock())
            with mock.patch.dict("os.environ", {"NAVITIME_RAPIDAPI_KEY": ""}):
                self.assertFalse(transit.enabled())  # 키가 없으면 꺼진다(모의 경로로 대신하지 않는다)

    def test_concurrent_opens_call_once_and_others_do_not_wait_to_call_again(self):
        import threading
        from django.db import connection as db_connection
        calls, results = [], []
        release = threading.Event()
        original = transit.mock_payload

        def slow(origin, destination, start_time):
            calls.append(start_time)
            release.wait(5)
            return original(origin, destination, start_time)

        def open_leg():
            try:
                results.append(legs.load_transit_leg(SHIBUYA, TOKYO_TOWER, date(2030, 1, 7), 600, 1, routes.Budget(1)))
            finally:
                db_connection.close()

        with mock.patch.dict("os.environ", {"GOOGLE_ROUTES_API_KEY": "k"}), \
                mock.patch("trips.routes.travel_matrix", side_effect=walk_matrix({"WALK": 5400})), \
                mock.patch("trips.transit.mock_payload", side_effect=slow):
            first = threading.Thread(target=open_leg)
            first.start()
            while not calls:
                threading.Event().wait(0.01)
            others = [threading.Thread(target=open_leg) for _ in range(3)]
            for thread in others:
                thread.start()
            for thread in others:
                thread.join()
            release.set()
            first.join()
        self.assertEqual(len(calls), 1)
        self.assertEqual(sorted(result.get("transit_error", "ok") for result in results), ["in_progress"] * 3 + ["ok"])
        self.assertEqual(legs._inflight, set())


@override_settings(NAVITIME_MOCK=False)
class WorkerLockTests(TestCase):
    """여러 Gunicorn worker에서도 같은 구간을 한 번만 조회하고(DB 고유 키 임대 잠금), 실패해도 잠금을 푼다."""

    def setUp(self):
        cache.clear()
        self.day = date(2030, 1, 7)
        self.key = legs.transit_key(SHIBUYA, TOKYO_TOWER, self.day, 600, True)

    def load(self, **patch):
        with mock.patch.dict("os.environ", {"GOOGLE_ROUTES_API_KEY": "k", "NAVITIME_RAPIDAPI_KEY": "k"}), \
                mock.patch("trips.routes.travel_matrix", side_effect=walk_matrix({"WALK": 5400, "DRIVE": 900})), \
                mock.patch("trips.transit.request", **patch) as nav:
            return legs.load_transit_leg(SHIBUYA, TOKYO_TOWER, self.day, 600, 1, routes.Budget(1)), nav

    def test_other_worker_holding_the_lock_means_no_call(self):
        until = transit.acquire_lock(self.key)  # 다른 worker가 조회 중
        self.assertIsNone(transit.acquire_lock(self.key))
        leg, nav = self.load(return_value=NAVITIME_ROUTE)
        nav.assert_not_called()
        self.assertEqual(leg["transit_error"], "in_progress")
        self.assertFalse(NavitimeUsage.objects.exists())  # 부르지 않았으니 호출 수도 그대로
        transit.release_lock(self.key, until)  # 그 worker가 끝나면 조회할 수 있다
        leg, nav = self.load(return_value=NAVITIME_ROUTE)
        nav.assert_called_once()
        self.assertEqual(leg["mode"], "transit")

    def test_lock_left_by_a_crashed_worker_expires(self):
        from ..models import NavitimeLock

        NavitimeLock.objects.create(key=transit.lock_name(self.key), expires_at=timezone.now() - timedelta(seconds=1))
        leg, nav = self.load(return_value=NAVITIME_ROUTE)
        nav.assert_called_once()
        self.assertFalse(NavitimeLock.objects.exists())

    def test_only_the_lock_key_hash_is_stored(self):
        until = transit.acquire_lock(self.key)
        from ..models import NavitimeLock

        row = NavitimeLock.objects.get()
        self.assertEqual(len(row.key), 32)
        self.assertNotIn("35.6", row.key)
        transit.release_lock(self.key, until)

    def test_lock_is_released_after_success_failure_timeout_and_crash(self):
        from ..models import NavitimeLock

        for patch in ({"return_value": NAVITIME_ROUTE}, {"return_value": None}, {"side_effect": RuntimeError("boom")}):
            with self.subTest(patch=list(patch)):
                try:
                    self.load(**patch)
                except RuntimeError:
                    pass
                self.assertFalse(NavitimeLock.objects.exists())
                self.assertEqual(legs._inflight, set())
        with mock.patch("urllib.request.urlopen", side_effect=TimeoutError()), override_settings(TESTING=False):
            self.assertIsNone(transit.request(SHIBUYA, TOKYO_TOWER, "2030-01-07T10:00:00"))
        with mock.patch("urllib.request.urlopen", side_effect=ConnectionResetError()), override_settings(TESTING=False):
            self.assertIsNone(transit.request(SHIBUYA, TOKYO_TOWER, "2030-01-07T10:00:00"))


class LeaseLockConcurrencyTests(TransactionTestCase):
    """
    실제 PostgreSQL에서 여러 연결(스레드마다 별도 DB 연결 = 서로 다른 Gunicorn worker)로 잠금 경쟁을 검증한다.
    TransactionTestCase라 각 연결이 커밋한 행을 서로 본다.
    """

    KEY = "navitime:test-lock"

    def race(self, count, action):
        """count개 연결이 동시에(Barrier) action을 실행한 결과 목록."""
        import threading
        from django.db import connection as db_connection
        barrier, results, lock = threading.Barrier(count), [], threading.Lock()

        def run():
            try:
                barrier.wait(5)
                value = action()
                with lock:
                    results.append(value)
            finally:
                db_connection.close()

        threads = [threading.Thread(target=run) for _ in range(count)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        return results

    def test_only_one_connection_acquires_a_new_lock(self):
        from ..models import NavitimeLock

        results = self.race(8, lambda: transit.acquire_lock(self.KEY))
        winners = [owner for owner in results if owner]
        self.assertEqual((len(results), len(winners)), (8, 1))
        self.assertEqual(NavitimeLock.objects.get().owner, winners[0])

    def test_only_one_connection_takes_over_an_expired_lock(self):
        from ..models import NavitimeLock

        NavitimeLock.objects.create(key=transit.lock_name(self.KEY), owner="crashed", expires_at=timezone.now() - timedelta(seconds=1))
        results = self.race(8, lambda: transit.acquire_lock(self.KEY))
        winners = [owner for owner in results if owner]
        self.assertEqual(len(winners), 1)
        row = NavitimeLock.objects.get()
        self.assertEqual(row.owner, winners[0])
        self.assertGreater(row.expires_at, timezone.now())

    def test_previous_owner_cannot_release_the_new_owners_lock(self):
        from ..models import NavitimeLock

        first = transit.acquire_lock(self.KEY)
        NavitimeLock.objects.update(expires_at=timezone.now() - timedelta(seconds=1))  # 첫 요청이 30초를 넘김
        second = transit.acquire_lock(self.KEY)
        self.assertNotEqual(first, second)
        transit.release_lock(self.KEY, first)  # 늦게 끝난 첫 요청
        self.assertEqual(NavitimeLock.objects.get().owner, second)  # 넘겨받은 잠금은 그대로
        self.assertIsNone(transit.acquire_lock(self.KEY))
        transit.release_lock(self.KEY, second)
        self.assertFalse(NavitimeLock.objects.exists())

    def test_unexpired_lock_is_not_taken_over(self):
        owner = transit.acquire_lock(self.KEY)
        self.assertEqual(self.race(4, lambda: transit.acquire_lock(self.KEY)), [None] * 4)
        transit.release_lock(self.KEY, owner)

    def test_old_expired_rows_do_not_pile_up(self):
        from ..models import NavitimeLock

        old = timezone.now() - timedelta(hours=2)
        for index in range(5):  # 죽은 worker가 남긴 행
            NavitimeLock.objects.create(key=f"{index:032d}", owner="x", expires_at=old)
        recent = NavitimeLock.objects.create(key="r" * 32, owner="y", expires_at=timezone.now() - timedelta(seconds=5))
        owner = transit.acquire_lock(self.KEY)
        self.assertEqual(set(NavitimeLock.objects.values_list("key", flat=True)), {recent.key, transit.lock_name(self.KEY)})
        transit.release_lock(self.KEY, owner)


@override_settings(NAVITIME_MOCK=False)
class DayLegsApiTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(username="legs@example.com")
        self.client.force_authenticate(self.user)
        self.trip = Trip.objects.create(owner=self.user, destinations=[{"city": "도쿄", "city_code": "tokyo"}],
                                        start_date="2030-01-07", end_date="2030-01-08", itinerary_initialized=True)
        for order, (title, point) in enumerate((("시부야", SHIBUYA), ("도쿄타워", TOKYO_TOWER), ("서울", (37.5796, 126.9770)))):
            ItineraryItem.objects.create(trip=self.trip, day="2030-01-07", order=order, kind="sight", source="manual",
                                         title=title, stops=[{"kind": "place", "caption": "주소", "label": title,
                                                              "lat": point[0], "lng": point[1]}])
        self.first, self.second, self.third = list(self.trip.itinerary_items.order_by("order"))

    def call(self, method, path, data=None):
        with mock.patch.dict("os.environ", {"GOOGLE_ROUTES_API_KEY": "k", "NAVITIME_RAPIDAPI_KEY": "k"}), \
                mock.patch("trips.routes.travel_matrix", side_effect=walk_matrix({"WALK": 5400, "DRIVE": 900})), \
                mock.patch("trips.transit.request", return_value=NAVITIME_ROUTE) as nav:
            response = getattr(self.client, method)(path, data, format="json") if data is not None else getattr(self.client, method)(path)
        return response, nav

    def get(self, day="2030-01-07"):
        response, nav = self.call("get", f"/api/v1/trips/{self.trip.pk}/days/{day}/legs/")
        nav.assert_not_called()  # 상세 화면 진입·새로고침 때는 NAVITIME을 부르지 않는다
        return response

    def open_transit(self, from_id, to_id, day="2030-01-07"):
        return self.call("post", f"/api/v1/trips/{self.trip.pk}/days/{day}/legs/transit/",
                         {"from_item_id": from_id, "to_item_id": to_id})

    def test_returns_lazy_legs_in_saved_order(self):
        response = self.get()
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual([(l["from_item_id"], l["to_item_id"], l["mode"], l.get("lazy")) for l in response.data],
                         [(self.first.id, self.second.id, "transit", True), (self.second.id, self.third.id, "drive", None)])

    def test_open_loads_only_that_leg(self):
        before = list(self.trip.itinerary_items.order_by("order").values())
        response, nav = self.open_transit(self.first.id, self.second.id)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        nav.assert_called_once()
        self.assertEqual(response["Cache-Control"], "no-store")  # 브라우저·중간 캐시도 저장하지 않는다
        self.assertEqual((response.data["from_item_id"], response.data["mode"], response.data["total_minutes"]),
                         (self.first.id, "transit", 33))
        self.assertEqual(self.get().data[0]["lazy"], True)  # 조회 결과를 남기지 않는다
        _, nav = self.open_transit(self.first.id, self.second.id)
        nav.assert_called_once()  # 다시 펼치면 새로 조회한다
        self.assertEqual(list(self.trip.itinerary_items.order_by("order").values()), before)  # 일정은 바꾸지 않는다

    def test_reordered_or_unknown_leg_is_conflict(self):
        response, nav = self.open_transit(self.second.id, self.first.id)
        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        nav.assert_not_called()
        self.second.order, self.third.order = 2, 1  # 그사이 순서가 바뀜
        self.second.save()
        self.third.save()
        response, nav = self.open_transit(self.first.id, self.second.id)
        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        nav.assert_not_called()

    def test_outside_japan_is_not_loaded_here(self):
        response, nav = self.open_transit(self.second.id, self.third.id)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        nav.assert_not_called()

    def test_empty_day_and_validation_and_access(self):
        self.assertEqual(self.get("2030-01-08").data, [])
        self.assertEqual(self.get("2031-01-01").status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(self.get("not-a-date").status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(self.open_transit("x", self.second.id)[0].status_code, status.HTTP_400_BAD_REQUEST)
        self.client.force_authenticate(User.objects.create_user(username="other@example.com"))
        self.assertEqual(self.get().status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(self.open_transit(self.first.id, self.second.id)[0].status_code, status.HTTP_404_NOT_FOUND)


NEW_CHITOSE = (42.7752, 141.6923)
SAPPORO_HOTEL = (43.0554, 141.3410)
INCHEON = (37.4602, 126.4407)
TAOYUAN, TAIPEI_HOTEL = (25.0797, 121.2342), (25.0478, 121.5170)


@override_settings(NAVITIME_MOCK=False)
class FlightArrivalLegTests(APITestCase):
    """가는 편 다음 구간은 출발 시각이 아니라 도착 공항의 현지 도착 일시로 찾는다. 외부 API 요청 값으로 확인한다."""

    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(username="arrival@example.com")
        self.client.force_authenticate(self.user)
        # 대표 날짜로 바뀌지 않도록 시간표를 조회할 수 있는 가까운 미래로 둔다.
        self.day = date.today() + timedelta(days=5)
        self.trip = Trip.objects.create(
            owner=self.user, destinations=[{"city": "삿포로", "city_code": "sapporo"}],
            start_date=self.day, end_date=self.day + timedelta(days=3), itinerary_initialized=True,
        )

    def segment(self, departs="07:15", arrives="10:00", arrival_day=0, **changes):
        return FlightSegment.objects.create(**{
            "trip": self.trip, "order": 0, "direction": "outbound", "flight_number": "KE765",
            "departure_airport_code": "ICN", "arrival_airport_code": "CTS",
            "departure_date": self.day, "departure_time": departs,
            "arrival_date": self.day + timedelta(days=arrival_day), "arrival_time": arrives, **changes,
        })

    def cards(self, title="가는 편 · KE765", label="출국", source="auto", departs="07:15", start=INCHEON, airport=NEW_CHITOSE, hotel=SAPPORO_HOTEL):
        def stop(point):
            return {"kind": "airport", "caption": "", "label": "위치", "lat": point[0], "lng": point[1]}

        flight = ItineraryItem.objects.create(trip=self.trip, day=self.day, order=0, kind="flight", source=source, title=title,
                                              time=departs, time_label=label, stops=[stop(start), stop(airport)])
        ItineraryItem.objects.create(trip=self.trip, day=self.day, order=1, kind="hotel", source="auto", title="숙소",
                                     time="15:00", time_label="체크인", stops=[stop(hotel)])
        return flight

    def navitime_start(self):
        """
        legs API(NAVITIME 호출 없음)를 부른 뒤 공항 → 숙소 구간을 펼쳐 NAVITIME에 보낸 start_time을 돌려준다
        (이미 조회한 구간이라 부르지 않았으면 None). self.response는 펼친 구간의 응답이다.
        """
        with mock.patch.dict("os.environ", {"GOOGLE_ROUTES_API_KEY": "k", "NAVITIME_RAPIDAPI_KEY": "k"}), \
                mock.patch("trips.routes.travel_matrix", side_effect=walk_matrix({"WALK": 90000})), \
                mock.patch("trips.transit.request", return_value=NAVITIME_ROUTE) as nav:
            day_legs = self.client.get(f"/api/v1/trips/{self.trip.pk}/days/{self.day}/legs/")
            self.assertEqual((day_legs.status_code, len(day_legs.data)), (200, 1))
            nav.assert_not_called()
            leg = day_legs.data[0]
            self.response = self.client.post(
                f"/api/v1/trips/{self.trip.pk}/days/{self.day}/legs/transit/",
                {"from_item_id": leg["from_item_id"], "to_item_id": leg["to_item_id"]}, format="json",
            )
        self.assertEqual(self.response.status_code, 200)
        self.response.data = [self.response.data]
        if not nav.called:
            return None
        origin, destination, start_time = nav.call_args.args
        self.assertEqual((origin, destination), (NEW_CHITOSE, SAPPORO_HOTEL))
        return start_time

    def test_uses_arrival_time_not_departure_time(self):
        self.segment()
        self.cards()
        self.assertEqual(self.navitime_start(), f"{self.day}T10:00:00")
        self.assertEqual(self.response.data[0]["steps"][1]["start_time"], "09:05")

    def test_arrival_is_not_rounded_to_before_landing(self):
        self.segment(arrives="10:20")
        self.cards()
        self.assertEqual(self.navitime_start(), f"{self.day}T10:20:00")

    def test_next_day_arrival_uses_the_arrival_date(self):
        self.segment(departs="23:30", arrives="02:10", arrival_day=1)
        self.cards(departs="23:30")
        self.assertEqual(self.navitime_start(), f"{self.day + timedelta(days=1)}T02:10:00")

    def test_changed_arrival_is_searched_again(self):
        segment = self.segment()
        self.cards()
        self.assertEqual(self.navitime_start(), f"{self.day}T10:00:00")
        self.assertEqual(self.navitime_start(), f"{self.day}T10:00:00")  # 캐시하지 않으므로 다시 조회한다
        segment.arrival_time = "10:10"  # 같은 30분 안의 변경
        segment.save()
        self.assertEqual(self.navitime_start(), f"{self.day}T10:10:00")
        segment.arrival_date = self.day + timedelta(days=1)  # 날짜만 변경
        segment.save()
        self.assertEqual(self.navitime_start(), f"{self.day + timedelta(days=1)}T10:10:00")

    def test_missing_arrival_is_not_replaced_by_departure(self):
        for changes in ({"arrival_time": None}, {"arrival_date": None}):
            with self.subTest(changes=changes):
                cache.clear()
                FlightSegment.objects.all().delete()
                self.trip.itinerary_items.all().delete()
                self.segment(**changes)
                self.cards()
                # 시각을 모르는 일정과 같다: 대표 시각으로 노선만 찾고, 단계별 시각은 보여주지 않는다.
                self.assertEqual(self.navitime_start(), f"{self.day}T11:00:00")
                self.assertEqual({step.get("start_time", "") for step in self.response.data[0]["steps"]}, {""})

    def test_layover_uses_the_last_flight_of_the_day(self):
        self.segment(flight_number="KE001", arrives="08:30")
        self.segment(order=1, flight_number="KE765", departs="09:30", arrives="11:40")
        self.cards(departs="09:30")
        self.assertEqual(self.navitime_start(), f"{self.day}T11:40:00")

    def test_trip_without_segments_uses_flight_info(self):
        self.cards(title="가는 편 · KE765")
        for stamp, expected in (
            (f"{self.day}T10:05:00+09:00", f"{self.day}T10:05:00"),  # 직접 등록 형식
            (f"{self.day}T10:15", f"{self.day}T10:15:00"),  # AI 등록 형식
            (f"{self.day}", f"{self.day}T11:00:00"),  # 시각을 모름
            (None, f"{self.day}T11:00:00"),
        ):
            with self.subTest(stamp=stamp):
                cache.clear()
                self.trip.flight_info = {"flight_number": "KE765", "departure_at": f"{self.day}T07:15:00+09:00", "arrival_at": stamp}
                self.trip.save()
                self.assertEqual(self.navitime_start(), expected)

    def test_return_and_manual_flights_keep_their_behavior(self):
        self.segment(direction="return")
        for options in ({"title": "오는 편 · KE765", "label": "귀국"}, {"title": "대한항공 · KE765", "label": "", "source": "manual"}):
            with self.subTest(options=options):
                cache.clear()
                self.trip.itinerary_items.all().delete()
                self.cards(**options)
                self.assertEqual(self.navitime_start(), f"{self.day}T07:00:00")

    def test_google_transit_gets_the_local_arrival_in_utc(self):
        # 인천 09:30(UTC+9) 출발 → 타이베이 11:10(UTC+8) 도착 = 03:10Z
        self.segment(departs="09:30", arrives="11:10", arrival_airport_code="TPE")
        self.cards(departs="09:30", airport=TAOYUAN, hotel=TAIPEI_HOTEL)
        with mock.patch.dict("os.environ", {"GOOGLE_ROUTES_API_KEY": "k"}), \
                mock.patch("trips.routes.travel_matrix", side_effect=walk_matrix({"WALK": 90000})), \
                mock.patch("trips.routes._post_directions", return_value={}) as google:
            self.client.get(f"/api/v1/trips/{self.trip.pk}/days/{self.day}/legs/")
        self.assertEqual(google.call_args.args[0]["departureTime"], f"{self.day}T03:10:00Z")


class KoreanLineNameTests(SimpleTestCase):
    def test_major_lines(self):
        from ..line_names import korean_line_name as ko
        cases = {
            "ＪＲ山手線": "JR야마노테선",  # 전각 ＪＲ도 처리
            "JR中央・総武線": "JR주오·소부선",
            "ＪＲ京浜東北線": "JR게이힌도호쿠선",
            "ＪＲ湘南新宿ライン": "JR쇼난신주쿠 라인",
            "東京メトロ半蔵門線": "도쿄메트로 한조몬선",
            "東京メトロ銀座線": "도쿄메트로 긴자선",
            "都営大江戸線": "도에이 오에도선",
            "都営三田線": "도에이 미타선",
            "東急東横線": "도큐 도요코선",
            "小田急小田原線": "오다큐 오다와라선",
            "京王井の頭線": "게이오 이노카시라선",
            "京成本線": "게이세이 본선",
            "東武東京スカイツリーライン": "도부 도쿄 스카이트리 라인",
            "つくばエクスプレス": "쓰쿠바 익스프레스",
            "ゆりかもめ": "유리카모메",
            "大阪メトロ御堂筋線": "오사카메트로 미도스지선",
            "ＪＲ東海道新幹線": "JR도카이도 신칸센",
            "ＪＲ大阪環状線": "JR오사카 환상선",
        }
        for japanese, korean in cases.items():
            self.assertEqual(ko(japanese), korean, japanese)

    def test_buses(self):
        from ..line_names import korean_line_name as ko
        self.assertEqual(ko("都営バス 渋88"), "도에이버스 渋88")  # 노선 번호·행선지는 그대로
        self.assertEqual(ko("東急バス"), "도큐버스")
        self.assertEqual(ko("名もなきバス"), "名もなき버스")

    def test_unknown_names_stay_as_is_and_empty_is_empty(self):
        from ..line_names import korean_line_name as ko
        self.assertEqual(ko("ＪＲ謎線"), "JR謎線")  # 사전에 없으면 원문(전각만 정리)
        self.assertEqual(ko("未知鉄道ほげ線"), "未知鉄道ほげ線")
        self.assertEqual(ko(""), "")
        self.assertEqual(ko(None), "")


class TrainTypeAndNormalizationTests(SimpleTestCase):
    def test_train_types_are_separated_from_line_names(self):
        from ..line_names import korean_line_and_type as split

        cases = {
            ("ＪＲ京都線新快速", "快速"): ("JR교토선", "JR京都線", "신쾌속", "新快速"),
            ("ＪＲ中央線快速", "快速"): ("JR주오선", "JR中央線", "쾌속", "快速"),
            ("ＪＲ京浜東北線・根岸線快速", "普通"): ("JR게이힌도호쿠선·네기시선", "JR京浜東北線・根岸線", "쾌속", "快速"),
            ("東京モノレール空港快速", "快速"): ("도쿄모노레일", "東京モノレール", "공항쾌속", "空港快速"),
            ("京成スカイライナー", "特急"): ("게이세이 스카이라이너", "京成スカイライナー", "특급", "特急"),  # 이름에 종별이 없으면 transport.type
            ("ＪＲ山手線", "普通"): ("JR야마노테선", "JR山手線", "", ""),  # 보통은 보여주지 않는다
            ("OsakaMetro御堂筋線", "普通"): ("오사카메트로 미도스지선", "OsakaMetro御堂筋線", "", ""),
            ("ＪＲ関空快速", "快速"): ("JR간쿠 쾌속", "JR関空快速", "쾌속", "快速"),  # 사전에 통째로 있는 이름은 종별을 떼지 않는다
        }
        for (name, declared), (line_ko, line_ja, type_ko, type_ja) in cases.items():
            result = split(name, declared)
            self.assertEqual((result["line_name"], result["line_name_ja"]), (line_ko, line_ja), name)
            self.assertEqual((result["train_type"], result["train_type_ja"]), (type_ko, type_ja), name)

    def test_unknown_line_keeps_original_and_only_known_type(self):
        from ..line_names import korean_line_and_type as split

        result = split("ＪＲ謎線快速", "快速")
        self.assertEqual((result["line_name"], result["train_type"]), ("JR謎線", "쾌속"))  # 노선은 원어, 종별은 확정된 값

    def test_compound_lines_need_every_part(self):
        from ..line_names import korean_line_name as ko

        self.assertEqual(ko("ＪＲ京浜東北線・根岸線"), "JR게이힌도호쿠선·네기시선")
        self.assertEqual(ko("ＪＲ京浜東北線・謎線"), "JR京浜東北線・謎線")  # 하나라도 모르면 원어 전체
