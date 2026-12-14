from django.db.models import TextField
from django.db.models.functions import Cast
from django.shortcuts import get_object_or_404
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from . import places, travel_info, travel_policy
from .models import Hotel, Trip, Airline
from .serializers import HotelSerializer, TripSerializer, AirlineSerializer

class AirlineViewSet(viewsets.ReadOnlyModelViewSet):
    """
    `/api/v1/airlines/` — 항공사 목록 조회. CSV import 후 DB에 저장된 항공사 정보 제공.
    """

    queryset = Airline.objects.all()
    serializer_class = AirlineSerializer


class TripViewSet(viewsets.ModelViewSet):
    """
    `/api/v1/trips/`

    - POST: 온보딩 Step 1~2만 저장하거나, `hotels: [...]`를 함께 보내 Step 1~3을 한 번에 저장.
    - PATCH: 단계별 저장 시 Step 2 결과를 이어서 갱신.
    - GET `/api/v1/trips/{id}/hotels/` · POST 로 Step 3만 따로 저장.

    로그인한 회원이 만든 여행과 초대받아 함께하는 여행을 조회·수정할 수 있고,
    만든 여행은 요청한 회원의 것으로 저장한다. 여행 삭제는 만든 회원만 할 수 있다.
    홈 캘린더가 여행 전체를 한 번에 그리므로 목록은 페이지로 나누지 않는다.
    """

    queryset = Trip.objects.prefetch_related("hotels", "flight_segments")
    serializer_class = TripSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = None

    def get_queryset(self):
        queryset = super().get_queryset().accessible_to(self.request.user)
        destination = self.request.query_params.get("destination")
        if destination:
            # destinations는 JSONField(list)이므로 text로 캐스팅해 부분 검색한다.
            # 도시명("도쿄")과 도시코드("TYO") 모두로 찾을 수 있다.
            queryset = queryset.annotate(
                destinations_text=Cast("destinations", TextField())
            ).filter(destinations_text__icontains=destination)
        return queryset

    def perform_create(self, serializer):
        serializer.save(owner=self.request.user)

    def perform_destroy(self, instance):
        if instance.owner_id != self.request.user.id:
            raise PermissionDenied("여행을 만든 회원만 삭제할 수 있어요.")
        instance.delete()

    @action(detail=True, methods=["get", "post"], url_path="hotels")
    def hotels(self, request, pk=None):
        trip = self.get_object()
        if request.method == "GET":
            serializer = HotelSerializer(trip.hotels.all(), many=True)
            return Response(serializer.data)

        many = isinstance(request.data, list)
        serializer = HotelSerializer(
            data=request.data, many=many, context={**self.get_serializer_context(), "trip": trip}
        )
        serializer.is_valid(raise_exception=True)
        serializer.save(trip=trip)
        return Response(serializer.data, status=status.HTTP_201_CREATED)


class HotelViewSet(viewsets.ModelViewSet):
    """`/api/v1/hotels/` — Step 3 단독 저장/수정/삭제. `?trip={id}`로 필터링."""

    queryset = Hotel.objects.select_related("trip")
    serializer_class = HotelSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        # 내가 만들었거나 함께하는 여행의 숙소만 다룬다.
        queryset = super().get_queryset().filter(trip__in=Trip.objects.accessible_to(self.request.user))
        trip_id = self.request.query_params.get("trip")
        if trip_id:
            # 숫자가 아니면 DB 조회에서 ValueError(500, 입력값이 traceback에 남음)가 나므로 먼저 거른다.
            if not (trip_id.isascii() and trip_id.isdigit()):
                raise ValidationError({"trip": ["여행 ID가 올바르지 않습니다."]})
            queryset = queryset.filter(trip_id=trip_id)
        return queryset

    def get_serializer_context(self):
        context = super().get_serializer_context()
        trip_id = self.request.data.get("trip") if hasattr(self.request, "data") else None
        if trip_id:
            context["trip"] = get_object_or_404(Trip.objects.accessible_to(self.request.user), pk=trip_id)
        return context


class HotelSearchView(APIView):
    """
    `/api/v1/places/hotels/?input=신주쿠&session_token=...&city=도쿄&city_code=TYO`

    Step 3 숙소 자동완성. session_token은 프론트가 숙소 입력 세션마다 만든 UUID다.
    """

    permission_classes = [AllowAny]

    def get(self, request):
        query = request.query_params.get("input", "").strip()
        session_token = request.query_params.get("session_token", "")
        if len(query) < 2 or not session_token:
            return Response([])
        try:
            hotels = places.autocomplete_hotels(
                query,
                session_token,
                city=request.query_params.get("city", "").strip(),
                city_code=request.query_params.get("city_code", "").strip(),
            )
        except places.PlacesError as exc:
            return Response({"detail": str(exc)}, status=exc.status_code)
        return Response(hotels)


class HotelDetailView(APIView):
    """`/api/v1/places/hotels/{place_id}/?session_token=...` — 선택한 숙소의 주소·좌표."""

    permission_classes = [AllowAny]

    def get(self, request, place_id):
        session_token = request.query_params.get("session_token", "")
        try:
            hotel = places.hotel_details(place_id, session_token)
        except places.PlacesError as exc:
            return Response({"detail": str(exc)}, status=exc.status_code)
        return Response(hotel)


class TravelConfigView(APIView):
    """
    `GET /api/v1/travel-config/` — 여행 지원 범위 설정. 프런트가 이 값으로 국내 도시를 여행지 목록·검색에서 숨긴다.
    백엔드 설정(DOMESTIC_TRAVEL_ENABLED) 하나만 보므로 프런트를 다시 빌드하지 않아도 같은 값이 된다.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response({"domestic_travel_enabled": travel_policy.domestic_travel_enabled()})


class WeatherView(APIView):
    """`/api/v1/travel-info/weather/?city_code=TYO` — 홈 날씨 위젯: 현재 날씨 + 일별 예보."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        city_code = request.query_params.get("city_code", "").strip()
        if not city_code:
            return Response({"detail": "city_code가 필요합니다."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            return Response(travel_info.weather(city_code))
        except travel_info.TravelInfoError as exc:
            return Response({"detail": str(exc)}, status=exc.status_code)


class ExchangeRateView(APIView):
    """`/api/v1/travel-info/exchange-rates/?city_codes=TYO,PAR` — 홈 환율 위젯: 여행 도시의 현지 통화 환율."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        city_codes = [
            code.strip() for code in request.query_params.get("city_codes", "").split(",") if code.strip()
        ]
        try:
            return Response(travel_info.exchange_rates(city_codes))
        except travel_info.TravelInfoError as exc:
            return Response({"detail": str(exc)}, status=exc.status_code)
