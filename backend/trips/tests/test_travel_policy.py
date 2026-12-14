"""
국내 여행 지원 여부(DOMESTIC_TRAVEL_ENABLED): 꺼져 있으면 한국 도시를 여행지로 새로 넣을 수 없다.
해외 여행의 한국 출발·귀국 공항, 기존 국내 여행의 조회·수정·삭제는 그대로다.
"""

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import override_settings
from rest_framework import status
from rest_framework.test import APITestCase

from .. import travel_policy
from ..models import Trip
from .test_trip_from_reservation import URL as FROM_RESERVATION_URL, TripFromReservationTestBase, body, segment

User = get_user_model()
TOKYO = {"city": "도쿄", "city_code": "tokyo"}
SEOUL = {"city": "서울", "city_code": "seoul"}
BUSAN = {"city": "부산", "city_code": "busan"}
# 해외 여행이지만 한국 공항에서 출발·귀국한다.
FLIGHT = {
    "airline": "대한항공", "flight_number": "KE703",
    "departure_airport": {"code": "ICN", "name": "인천국제공항"}, "arrival_airport": {"code": "NRT", "name": "나리타국제공항"},
    "departure_at": "2027-03-10T09:05:00+09:00", "arrival_at": "2027-03-10T11:20:00+09:00",
    "return_departure_airport": {"code": "NRT", "name": "나리타국제공항"},
    "return_arrival_airport": {"code": "ICN", "name": "인천국제공항"},
    "return_departure_at": "2027-03-12T18:40:00+09:00",
}


def trip_body(destinations, **changes):
    data = {"destinations": destinations, "start_date": "2027-03-10", "end_date": "2027-03-12",
            "date_source": "manual", "flight_info": None, "hotels": []}
    data.update(changes)
    return data


class TravelPolicyHelperTests(APITestCase):
    def test_detects_korean_cities_by_key_or_name(self):
        self.assertTrue(travel_policy.is_domestic_destination(SEOUL))
        self.assertTrue(travel_policy.is_domestic_destination({"city": "제주", "city_code": ""}))
        self.assertTrue(travel_policy.is_domestic_destination({"city": "Busan", "city_code": "unknown"}))
        self.assertTrue(travel_policy.is_domestic_destination({"city": "", "city_code": "SEL"}))  # 예전 IATA 도시 코드
        self.assertFalse(travel_policy.is_domestic_destination(TOKYO))
        self.assertFalse(travel_policy.is_domestic_destination({"city": "어딘가", "city_code": ""}))


@override_settings(DOMESTIC_TRAVEL_ENABLED=False)
class DomesticTravelDisabledTests(APITestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="policy@example.com", email="policy@example.com")
        self.client.force_authenticate(self.user)

    def test_config_reports_disabled(self):
        response = self.client.get("/api/v1/travel-config/")
        self.assertEqual(response.data, {"domestic_travel_enabled": False})

    def test_config_requires_login(self):
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get("/api/v1/travel-config/").status_code, status.HTTP_401_UNAUTHORIZED)

    def test_blocks_creating_domestic_trips(self):
        for destinations in ([SEOUL], [TOKYO, BUSAN], [{"city": "서울", "city_code": ""}]):
            response = self.client.post("/api/v1/trips/", trip_body(destinations), format="json")
            self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, destinations)
            self.assertEqual(response.data["destinations"][0], travel_policy.DOMESTIC_TRAVEL_DISABLED_MESSAGE)
        self.assertFalse(Trip.objects.exists())

    def test_overseas_trip_from_korean_airports_is_allowed(self):
        response = self.client.post("/api/v1/trips/", trip_body([TOKYO], flight_info=FLIGHT), format="json")
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        self.assertEqual(response.data["flight_info"]["departure_airport"]["code"], "ICN")

    def test_existing_domestic_trip_stays_editable_but_cannot_add_korean_cities(self):
        domestic = Trip.objects.create(owner=self.user, destinations=[SEOUL], start_date="2027-03-10", end_date="2027-03-12")
        url = f"/api/v1/trips/{domestic.pk}/"
        self.assertEqual(self.client.get(url).status_code, status.HTTP_200_OK)
        self.assertEqual(self.client.patch(url, {"end_date": "2027-03-13"}, format="json").status_code, status.HTTP_200_OK)
        self.assertEqual(self.client.patch(url, {"destinations": [SEOUL, TOKYO]}, format="json").status_code, status.HTTP_200_OK)
        blocked = self.client.patch(url, {"destinations": [SEOUL, BUSAN]}, format="json")
        self.assertEqual(blocked.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(self.client.delete(url).status_code, status.HTTP_204_NO_CONTENT)

    def test_overseas_trip_cannot_add_korean_cities(self):
        overseas = Trip.objects.create(owner=self.user, destinations=[TOKYO], start_date="2027-03-10", end_date="2027-03-12")
        response = self.client.patch(f"/api/v1/trips/{overseas.pk}/", {"destinations": [TOKYO, SEOUL]}, format="json")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        overseas.refresh_from_db()
        self.assertEqual(overseas.destinations, [TOKYO])


@override_settings(DOMESTIC_TRAVEL_ENABLED=True)
class DomesticTravelEnabledTests(APITestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="policy-on@example.com", email="policy-on@example.com")
        self.client.force_authenticate(self.user)

    def test_domestic_and_overseas_trips_are_allowed(self):
        self.assertEqual(self.client.get("/api/v1/travel-config/").data, {"domestic_travel_enabled": True})
        for destinations in ([SEOUL, BUSAN], [TOKYO]):
            response = self.client.post("/api/v1/trips/", trip_body(destinations), format="json")
            self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        overseas = Trip.objects.get(destinations=[TOKYO])
        response = self.client.patch(f"/api/v1/trips/{overseas.pk}/", {"destinations": [TOKYO, SEOUL]}, format="json")
        self.assertEqual(response.status_code, status.HTTP_200_OK)


DOMESTIC_FLIGHT = {"itineraries": [{"status": "확정", "segments": [
    segment("KE1201", "GMP", "CJU", "2026-11-10", "09:00", "2026-11-10", "10:10", "outbound"),
    segment("KE1202", "CJU", "GMP", "2026-11-14", "18:00", "2026-11-14", "19:10", "return"),
]}]}


@override_settings(DOMESTIC_TRAVEL_ENABLED=False)
class ReservationTripPolicyTests(TripFromReservationTestBase):
    """예약 정보로 여행 만들기도 같은 정책을 따른다(숙소 위치 찾기 전에 막는다)."""

    def test_blocks_domestic_trip_from_reservation(self):
        response = self.client.post(FROM_RESERVATION_URL, body(
            flight=DOMESTIC_FLIGHT, destinations=[{"city": "제주", "city_code": "jeju"}]), format="json")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn(travel_policy.DOMESTIC_TRAVEL_DISABLED_MESSAGE, str(response.data))
        self.find.assert_not_called()
        self.assertFalse(Trip.objects.exists())

    def test_overseas_trip_from_reservation_is_allowed(self):
        cache.clear()
        response = self.client.post(FROM_RESERVATION_URL, body(), format="json")
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        trip = Trip.objects.get()
        self.assertEqual(trip.destinations, [TOKYO])
        self.assertEqual(list(trip.flight_segments.values_list("departure_airport_code", flat=True)), ["ICN", "NRT"])
