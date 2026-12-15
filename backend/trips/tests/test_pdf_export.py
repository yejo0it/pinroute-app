"""
여행 일정 PDF 내보내기

- 여행을 함께 쓰는 회원(만든 회원·일행)만 내려받는다. 다른 회원에게는 여행이 없는 것(404)으로 보인다.
- 허용한 필드만 나간다(회원·경비·예약·메모·사진·연락처·좌표·이동 경로 없음).
- 한국어·영어·일본어가 깨지지 않고, 일정이 길면 여러 쪽으로 나뉜다.
- 외부 API·AI를 부르지 않는다. 요청 제한이 있다.
"""

import io
import socket
from datetime import date, time
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from pypdf import PdfReader
from rest_framework import status
from rest_framework.settings import api_settings
from rest_framework.test import APITestCase

from accounts.models import Profile

from ..models import (
    Expense,
    FlightSegment,
    Hotel,
    ItineraryItem,
    PackingItem,
    Trip,
    TripBudget,
    TripMember,
    TripSummary,
)

User = get_user_model()

# 공유·PDF에 나가면 안 되는 값들
SECRETS = [
    "owner-secret@example.com",
    "guest-secret@example.com",
    "만든이닉네임",
    "일행닉네임",
    "PNR-ZX9Q7",
    "+81-3-1111-2222",
    "+82-2-3333-4444",
    "ChIJ-secret-place",
    "ChIJ-secret-hotel",
    "비밀 경비 메모",
    "몰래 산 선물",
    "여행 요약 비밀 메모",
    "여권 챙기기 비밀",
    "35.6595",
    "139.7005",
]

def no_network():
    """외부로 나가는 연결이 생기면 실패한다(DB는 psycopg2 C 라이브러리라 영향이 없다)."""
    return mock.patch.object(socket.socket, "connect", side_effect=AssertionError("외부 연결이 생겼어요"))


class PdfTestBase(APITestCase):
    def setUp(self):
        cache.clear()
        self.owner = User.objects.create_user(username="owner-secret@example.com", email="owner-secret@example.com")
        self.guest = User.objects.create_user(username="guest-secret@example.com", email="guest-secret@example.com")
        self.stranger = User.objects.create_user(username="stranger@example.com", email="stranger@example.com")
        Profile.objects.create(user=self.owner, nickname="만든이닉네임", phone="01012345678")
        Profile.objects.create(user=self.guest, nickname="일행닉네임")
        self.trip = Trip.objects.create(
            owner=self.owner,
            destinations=[{"city": "도쿄", "city_code": "tokyo"}],
            start_date=date(2027, 3, 10),
            end_date=date(2027, 3, 12),
            itinerary_initialized=True,
            flight_info={"flight_number": "KE703", "booking_reference": "PNR-ZX9Q7"},
        )
        TripMember.objects.create(trip=self.trip, user=self.guest)
        self.hotel = Hotel.objects.create(
            trip=self.trip, name="ホテル京阪 浅草", address="東京都台東区浅草1-1", phone="+82-2-3333-4444",
            place_id="ChIJ-secret-hotel", latitude=35.7111, longitude=139.7966,
            check_in=date(2027, 3, 10), check_out=date(2027, 3, 12),
            check_in_time=time(15, 0), check_out_time=time(11, 0),
        )
        self.item = ItineraryItem.objects.create(
            trip=self.trip, day=date(2027, 3, 10), order=0, kind="sight", title="渋谷駅 Shibuya Crossing 시부야",
            time=time(10, 0), address="東京都渋谷区道玄坂2-1", phone="+81-3-1111-2222", place_id="ChIJ-secret-place",
            opening_hours=["月曜日: 9時00分～18時00分"],
            stops=[{"kind": "place", "caption": "", "label": "渋谷", "lat": 35.6595, "lng": 139.7005}],
        )
        ItineraryItem.objects.create(
            trip=self.trip, day=date(2027, 3, 10), order=1, kind="restaurant", title="Ichiran 一蘭",
            expected_arrival=time(12, 30), stay_minutes=60,
        )
        FlightSegment.objects.create(
            trip=self.trip, order=0, flight_number="KE703", departure_airport_code="ICN", arrival_airport_code="NRT",
            departure_date=date(2027, 3, 10), departure_time=time(8, 0), status="PNR-ZX9Q7",
        )
        TripBudget.objects.create(trip=self.trip, amount_krw=1234567)
        Expense.objects.create(
            trip=self.trip, title="몰래 산 선물", amount=Decimal("5000"), currency="JPY", amount_krw=45000,
            spent_on=date(2027, 3, 10), memo="비밀 경비 메모", payer=self.owner,
        )
        TripSummary.objects.create(trip=self.trip, memo="여행 요약 비밀 메모")
        PackingItem.objects.create(trip=self.trip, text="여권 챙기기 비밀")

    def as_user(self, user):
        self.client.force_authenticate(user)


class TripPdfTests(PdfTestBase):
    def pdf_url(self, trip=None):
        return f"/api/v1/trips/{(trip or self.trip).id}/export/pdf/"

    def download(self, user, trip=None):
        self.as_user(user)
        return self.client.get(self.pdf_url(trip))

    @staticmethod
    def read(response):
        reader = PdfReader(io.BytesIO(response.content))
        return reader, "\n".join(page.extract_text() for page in reader.pages)

    def test_owner_and_member_download_a_pdf(self):
        for user in (self.owner, self.guest):
            response = self.download(user)
            self.assertEqual(response.status_code, status.HTTP_200_OK)
            self.assertEqual(response["Content-Type"], "application/pdf")
            self.assertTrue(response.content.startswith(b"%PDF"))
            self.assertIn("attachment;", response["Content-Disposition"])
            self.assertIn("filename*=UTF-8''", response["Content-Disposition"])
            self.assertIn("no-store", response["Cache-Control"])

    def test_others_cannot_download(self):
        self.assertEqual(self.download(self.stranger).status_code, status.HTTP_404_NOT_FOUND)
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get(self.pdf_url()).status_code, status.HTTP_401_UNAUTHORIZED)

    def test_pdf_is_read_only(self):
        self.as_user(self.owner)
        for method in ("post", "put", "patch", "delete"):
            response = getattr(self.client, method)(self.pdf_url(), {}, format="json")
            self.assertEqual(response.status_code, status.HTTP_405_METHOD_NOT_ALLOWED, method)

    def test_contents_and_multilingual_text(self):
        reader, text = self.read(self.download(self.owner))
        for expected in ("트립, 트립!", "도쿄 여행", "2027년 3월 10일 (수) ~ 3월 12일 (금) · 2박 3일", "1일차", "3월 11일 (목)",
                         "渋谷駅 Shibuya Crossing 시부야", "東京都渋谷区道玄坂2-1", "ホテル京阪 浅草", "15:00", "11:00",
                         "10:00", "예상 12:30", "Ichiran 一蘭", "등록된 일정이 없어요."):
            self.assertIn(expected, text)
        fonts = {str(font.get_object()["/BaseFont"]).split("+")[-1]
                 for page in reader.pages for font in page["/Resources"]["/Font"].values()}
        self.assertTrue({"NanumGothic", "NanumGothicBold", "IPAGothic"} <= fonts)  # 일본식 한자(駅·渋)는 IPA고딕으로
        self.assertEqual(reader.metadata.title, "도쿄 여행 일정")
        self.assertEqual(reader.metadata.author, "트립, 트립!")

    def test_no_sensitive_values(self):
        _, text = self.read(self.download(self.owner))
        for secret in SECRETS:
            self.assertNotIn(secret, text)

    def test_long_itinerary_spans_pages(self):
        ItineraryItem.objects.bulk_create(
            ItineraryItem(trip=self.trip, day=date(2027, 3, 11), order=index, kind="sight",
                          title=f"浅草寺 Senso-ji 센소지 {index}", address="東京都台東区浅草2-3-1")
            for index in range(60)
        )
        reader, text = self.read(self.download(self.owner))
        self.assertGreater(len(reader.pages), 1)
        self.assertIn("浅草寺 Senso-ji 센소지 59", text)
        self.assertIn(f"{len(reader.pages)}쪽", reader.pages[-1].extract_text())

    def test_no_external_calls(self):
        with no_network(), mock.patch("trips.ai_planner.propose") as ai, mock.patch("trips.transit.request") as navitime:
            self.assertEqual(self.download(self.owner).status_code, status.HTTP_200_OK)
        ai.assert_not_called()
        navitime.assert_not_called()

    def test_rate_limited(self):
        with mock.patch.dict(api_settings.DEFAULT_THROTTLE_RATES, {"trip_pdf": "2/hour"}):
            cache.clear()
            codes = [self.download(self.owner).status_code for _ in range(3)]
        self.assertEqual(codes, [200, 200, 429])
