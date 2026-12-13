"""
항공권 예약 확인서 규칙 기반 추출(trips.reservations.parsing)과 분석 API의 AI 대체 흐름.

샘플은 실제 발행 형식(트립닷컴 전자항공권 등)을 흉내 낸 가상 텍스트다. 이름·예약번호는 모두 지어낸 값이다.
"""

import json
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.core.cache import cache
from django.test import SimpleTestCase, override_settings
from rest_framework.test import APITestCase

from ..reservations import parsing, validate
from ..reservations.parsing import airports, flight
from .test_reservations import User, fake_client, image_bytes, parsed_flight, text_pdf, upload

TODAY = date(2026, 12, 13)

# 트립닷컴 전자항공권 구조(라벨 형식, 공항 코드 없이 이름만, 편명은 구간 아래)
TRIPCOM = """전자항공권
예약 정보
원활한 출국 절차 및 여행을 위해, 전자항공권을 미리 인쇄하여 전 여행기간 동안 소지하시기 바랍니다.
트립닷컴 예약번호 0000111122223333
서울 - 도쿄
탑승객 이름 좌석 등급 항공사 예약번호(PNR)
HONG (성) GILDONG (이름) 일반석 ABC1D2
도쿄 - 서울
탑승객 이름 좌석 등급 항공사 예약번호(PNR)
HONG (성) GILDONG (이름) 일반석 XYZ9W8
항공편 정보
서울 - 도쿄
출발 2027년 3월 8일 08:35, 인천국제공항 T1
도착 2027년 3월 8일 10:55, 나리타 국제 공항 T2
항공사 티웨이항공 TW241
도쿄 - 서울
출발 2027년 3월 12일 19:05, 나리타 국제 공항 T1
도착 2027년 3월 12일 22:05, 인천국제공항 T2
항공사 에어부산 BX165
수하물 허용량
"""

# 한 줄 형식(편명 출발 -> 도착)
ARROW = """E-TICKET RECEIPT
Passenger: HONG GILDONG  Booking reference: ABC123  Passport M12345678
Outbound: KE 703  Incheon ICN 2027-01-10 09:05  ->  Tokyo Narita NRT 2027-01-10 11:20
Return:   KE 704  Tokyo Narita NRT 2027-01-14 18:40  ->  Incheon ICN 2027-01-14 21:15
"""


def parse(text, today=TODAY):
    return flight.parse(text, today=today)


def segments(outcome):
    return outcome.document["itineraries"][0]["segments"]


def brief(segment):
    return (
        segment["flight_number"], segment["departure_airport_code"], segment["arrival_airport_code"],
        f"{segment['departure_date']} {segment['departure_time']}", f"{segment['arrival_date']} {segment['arrival_time']}",
        segment["direction"],
    )


class AirportCodeTests(SimpleTestCase):
    def test_names_and_aliases_resolve_to_one_code(self):
        cases = {
            "인천국제공항 T1": "ICN", "나리타 국제 공항 T2": "NRT", "Tokyo Narita": "NRT", "Incheon International Airport": "ICN",
            "Osaka (KIX)": "KIX", "KIX": "KIX", "成田国際空港": "NRT", "Haneda Airport Terminal 3": "HND",
        }
        for name, code in cases.items():
            with self.subTest(name=name):
                self.assertEqual(airports.resolve_code(name), code)

    def test_unknown_or_ambiguous_names_are_not_guessed(self):
        for name in ("Atlantis Airport", "오클랜드 공항", "", None):
            with self.subTest(name=name):
                self.assertIsNone(airports.resolve_code(name))

    def test_frontend_airport_list_is_generated_from_the_backend_source(self):
        # 원본은 backend/data/airports.json, 프론트 파일은 scripts/generate_airports.py로 만든다.
        frontend = Path(settings.BASE_DIR).parent / "frontend" / "src" / "data" / "airports.json"
        if not frontend.exists():
            self.skipTest("frontend 폴더가 없는 환경(백엔드 컨테이너). 호스트에서 python scripts/generate_airports.py --check")
        backend = Path(settings.BASE_DIR) / "data" / "airports.json"
        self.assertEqual(json.loads(frontend.read_text(encoding="utf-8")), json.loads(backend.read_text(encoding="utf-8")))


class FlightRuleParsingTests(SimpleTestCase):
    def test_tripcom_round_trip_with_airport_names_only(self):
        outcome = parse(TRIPCOM)
        self.assertIsNone(outcome.reason)
        self.assertEqual([brief(s) for s in segments(outcome)], [
            ("TW241", "ICN", "NRT", "2027-03-08 08:35", "2027-03-08 10:55", "outbound"),
            ("BX165", "NRT", "ICN", "2027-03-12 19:05", "2027-03-12 22:05", "return"),
        ])
        first = segments(outcome)[0]
        self.assertEqual((first["airline_name"], first["departure_airport_name"]), ("티웨이항공", "인천국제공항 T1"))
        result = validate.build_result("flight", outcome.document)
        self.assertEqual((result["valid"], result["errors"], result["warnings"]), (True, [], []))

    def test_personal_data_is_not_carried_into_the_result(self):
        dumped = json.dumps(parse(TRIPCOM).document, ensure_ascii=False) + json.dumps(parse(ARROW).document)
        for secret in ("HONG", "GILDONG", "ABC1D2", "XYZ9W8", "0000111122223333", "ABC123", "M12345678"):
            self.assertNotIn(secret, dumped)

    def test_one_line_round_trip(self):
        outcome = parse(ARROW)
        self.assertIsNone(outcome.reason)
        self.assertEqual([brief(s) for s in segments(outcome)], [
            ("KE703", "ICN", "NRT", "2027-01-10 09:05", "2027-01-10 11:20", "outbound"),
            ("KE704", "NRT", "ICN", "2027-01-14 18:40", "2027-01-14 21:15", "return"),
        ])
        self.assertEqual(segments(outcome)[0]["departure_airport_name"], "Incheon")

    def test_one_way_connection_keeps_each_leg(self):
        text = """Itinerary
KE 621 Incheon (ICN) 2027-02-01 09:00 -> Hong Kong (HKG) 2027-02-01 11:50
CX 701 Hong Kong (HKG) 2027-02-01 14:10 -> Bangkok (BKK) 2027-02-01 16:05
"""
        outcome = parse(text)
        self.assertIsNone(outcome.reason)
        self.assertEqual([brief(s) for s in segments(outcome)], [
            ("KE621", "ICN", "HKG", "2027-02-01 09:00", "2027-02-01 11:50", "outbound"),
            ("CX701", "HKG", "BKK", "2027-02-01 14:10", "2027-02-01 16:05", "outbound"),
        ])

    def test_overnight_flight_with_plus_one_day(self):
        text = "OZ 751 Incheon (ICN) 01 Feb 2027 23:50 -> Singapore (SIN) 05:20 (+1)\n"
        outcome = parse(text)
        self.assertIsNone(outcome.reason)
        self.assertEqual(brief(segments(outcome)[0])[3:5], ("2027-02-01 23:50", "2027-02-02 05:20"))

    def test_english_labels_twelve_hour_clock_and_compact_dates(self):
        text = """Flight: Korean Air KE 2708
Departure: 14DEC26 3:30 PM Tokyo Haneda (HND)
Arrival: 14DEC26 6:05 PM Seoul Gimpo (GMP)
"""
        outcome = parse(text)
        self.assertIsNone(outcome.reason)
        segment = segments(outcome)[0]
        self.assertEqual(brief(segment)[:5], ("KE2708", "HND", "GMP", "2026-12-14 15:30", "2026-12-14 18:05"))
        self.assertEqual(segment["airline_name"], "Korean Air")

    def test_date_line_crossing_arrival_before_departure_is_kept_as_written(self):
        text = """Flight JL 784
Departure 2027-03-01 21:00 Tokyo Narita (NRT)
Arrival 2027-03-01 09:30 Honolulu (HNL)
"""
        outcome = parse(text)
        self.assertIsNone(outcome.reason)
        self.assertEqual(brief(segments(outcome)[0])[3:5], ("2027-03-01 21:00", "2027-03-01 09:30"))
        result = validate.build_result("flight", outcome.document)
        self.assertTrue(result["valid"])
        self.assertTrue(result["warnings"])  # 시차 경고는 기존처럼 화면에서 알린다.

    def test_uncertain_documents_fall_back(self):
        cases = {
            # 연도가 없는 날짜는 추측하지 않는다.
            "missing_year": (TRIPCOM.replace("2027년 3월 8일", "3월 8일"), flight.INCOMPLETE),
            # 목록에 없는 공항 이름
            "unknown_airport": (TRIPCOM.replace("인천국제공항 T1", "아틀란티스 공항"), flight.INCOMPLETE),
            # 편명이 구간보다 많다(기종 표기 등): 놓친 구간이 있을 수 있다.
            "extra_flight_number": (TRIPCOM + "기종 B737\n", flight.FLIGHT_COUNT),
            "missing_flight_number": (TRIPCOM.replace("항공사 에어부산 BX165", "항공사 에어부산"), flight.FLIGHT_COUNT),
            # 도착 줄이 없다(출발·도착 짝이 맞지 않음).
            "missing_arrival": (TRIPCOM.replace("도착 2027년 3월 12일 22:05, 인천국제공항 T2\n", ""), flight.AMBIGUOUS),
            # 한 칸에 시각이 둘(탑승 시각 등)
            "two_times": (TRIPCOM.replace("08:35, 인천", "08:35 (탑승 07:55), 인천"), flight.AMBIGUOUS),
            # 날짜와 +1일 표기가 맞지 않는다.
            "plus_day_conflict": (ARROW.replace("2027-01-10 11:20", "2027-01-10 11:20 +1"), flight.INVALID),
            # 비행시간이 비정상(사흘 뒤 도착)
            "too_long": (ARROW.replace("NRT 2027-01-10 11:20", "NRT 2027-01-13 11:20"), flight.OUT_OF_RANGE),
            # 너무 먼 미래
            "far_future": (ARROW.replace("2027-01", "2031-01"), flight.OUT_OF_RANGE),
            # 경유인데 공항이 이어지지 않는다.
            "broken_connection": (ARROW.replace("2027-01-14 18:40", "2027-01-10 15:00").replace("2027-01-14 21:15", "2027-01-10 17:00")
                                  .replace("Tokyo Narita NRT 2027-01-10 15:00", "Osaka KIX 2027-01-10 15:00"), flight.CONNECTION),
            # 두 형식이 섞여 있다.
            "mixed_formats": (ARROW + TRIPCOM, flight.AMBIGUOUS),
            "no_segments": ("항공권 안내문입니다. 출발 2시간 전까지 공항에 도착해 주세요.", flight.NO_SEGMENTS),
        }
        for name, (text, reason) in cases.items():
            with self.subTest(name=name):
                outcome = parse(text)
                self.assertIsNone(outcome.document)
                self.assertEqual(outcome.reason, reason)

    def test_dispatch_and_unexpected_errors(self):
        self.assertEqual(parsing.parse("hotel", TRIPCOM).reason, parsing.UNSUPPORTED)
        self.assertEqual(parsing.parse("flight", "  ").reason, parsing.NO_TEXT)
        with mock.patch.object(flight, "parse", side_effect=RuntimeError("boom")):
            with self.assertLogs("trips.reservations.parsing", "WARNING") as logs:
                self.assertEqual(parsing.parse("flight", TRIPCOM).reason, parsing.ERROR)
        self.assertNotIn("boom", "\n".join(logs.output))


def future_arrow_lines(days=40):
    """오늘 기준 날짜 범위 안의 한 줄 형식 왕복 항공권(PDF 글꼴이 영문만 지원)."""
    go, back = date.today() + timedelta(days=days), date.today() + timedelta(days=days + 4)
    return [
        "E-TICKET RECEIPT - SAMPLE AIRLINES",
        "Passenger: HONG GILDONG   Booking reference: ABC123",
        f"Outbound: KE 703  Incheon ICN {go} 09:05  ->  Tokyo Narita NRT {go} 11:20",
        f"Return:   KE 704  Tokyo Narita NRT {back} 18:40  ->  Incheon ICN {back} 21:15",
        "Fare rules and conditions apply. This receipt is a sample for automated testing only.",
    ]


@override_settings(RESERVATION_ANALYSIS_ENABLED=True)
class RuleParsingApiTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(username="rule@example.com", email="rule@example.com")
        self.client.force_authenticate(self.user)
        patcher = mock.patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test-key"})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.model = fake_client(parsed_flight())
        client_patcher = mock.patch("trips.reservations.extract.anthropic.Anthropic", return_value=self.model)
        client_patcher.start()
        self.addCleanup(client_patcher.stop)

    def analyze(self, data, name="ticket.pdf", kind="flight"):
        return self.client.post("/api/v1/reservations/analyze/", {"type": kind, "file": upload(data, name)}, format="multipart")

    def test_text_pdf_read_by_rules_does_not_call_the_model(self):
        with self.assertLogs("trips.reservations.views", "INFO") as logs:
            response = self.analyze(text_pdf(future_arrow_lines()))
        self.assertEqual(response.status_code, 200)
        self.assertEqual((response.data["parser"], response.data["method"], response.data["valid"]), ("rule", "pdf_text", True))
        found = response.data["document"]["itineraries"][0]["segments"]
        self.assertEqual([(s["flight_number"], s["direction"]) for s in found], [("KE703", "outbound"), ("KE704", "return")])
        self.assertEqual(self.model.messages.parse.call_count, 0)
        log = "\n".join(logs.output)
        self.assertIn("parser=rule", log)
        for secret in ("KE703", "KE704", "HONG", "ABC123", "Incheon"):
            self.assertNotIn(secret, log)  # 편명·이름·예약번호·공항 같은 문서 내용은 기록하지 않는다.

    def test_rule_parsed_documents_do_not_use_the_ai_limit(self):
        for _ in range(12):  # 시간당 AI 분석 한도(10회)를 넘겨도 규칙으로 읽은 문서는 막히지 않는다.
            self.assertEqual(self.analyze(text_pdf(future_arrow_lines())).status_code, 200)
        self.assertEqual(self.model.messages.parse.call_count, 0)

    def test_uncertain_text_pdf_falls_back_to_the_model(self):
        lines = future_arrow_lines()
        lines[2] = lines[2].replace("Incheon ICN", "Atlantis")  # 공항을 정할 수 없다.
        with self.assertLogs("trips.reservations.views", "INFO") as logs:
            response = self.analyze(text_pdf(lines))
        self.assertEqual((response.status_code, response.data["parser"]), (200, "ai"))
        self.assertEqual(self.model.messages.parse.call_count, 1)
        self.assertIn("fallback=incomplete", "\n".join(logs.output))

    def test_parser_crash_falls_back_to_the_model(self):
        with mock.patch.object(flight, "parse", side_effect=RuntimeError("boom")):
            response = self.analyze(text_pdf(future_arrow_lines()))
        self.assertEqual((response.status_code, response.data["parser"]), (200, "ai"))
        self.assertEqual(self.model.messages.parse.call_count, 1)

    def test_images_scanned_pdfs_and_hotels_still_use_the_model(self):
        with mock.patch.object(parsing, "parse", wraps=parsing.parse) as rule:
            self.assertEqual(self.analyze(image_bytes("PNG"), name="ticket.png").data["parser"], "ai")
            self.assertEqual(self.analyze(text_pdf([])).data["parser"], "ai")  # 글자 없는 PDF(스캔본)
        self.assertEqual(rule.call_count, 0)  # 텍스트 PDF가 아니면 규칙 추출을 시도하지 않는다.
        self.assertEqual(self.model.messages.parse.call_count, 2)
