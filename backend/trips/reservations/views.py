"""
예약 확인서 분석 API (1단계).

- POST /api/v1/reservations/analyze/   multipart(file 또는 이미지 files 여러 장, type=flight|hotel)
                                       -> 추출·정규화·검증한 예약 정보 + notices(읽지 못한·중복된 이미지 안내)
                                       텍스트 PDF는 먼저 규칙으로 읽고(parsing), 확실할 때만 AI를 부르지 않는다
                                       (parser=rule). 불확실하거나 이미지·스캔 PDF면 기존 AI 분석이다(parser=ai).
- POST /api/v1/reservations/validate/  사용자가 고친 예약 정보를 같은 방식으로 검증(모델 호출 없음)
둘 다 검증된 '예약 정보 객체'를 같은 모양({kind, document, valid, errors, warnings})으로 돌려준다.
여행·항공편·숙소에는 아무것도 저장하지 않고, 업로드 파일도 저장하지 않는다. 문서 내용·파일 이름은 기록하지 않는다.
운영에서는 RESERVATION_ANALYSIS_ENABLED=1일 때만 열린다(꺼져 있으면 404).
"""

import logging
import time

from django.conf import settings
from django.http import Http404
from rest_framework import serializers, status
from rest_framework.exceptions import ParseError
from rest_framework.parsers import JSONParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle, UserRateThrottle
from rest_framework.views import APIView

from . import extract, files, merge, parsing, validate
from . import trips as reservation_trips
from . import attach
from .schemas import KIND_LABELS, KINDS

logger = logging.getLogger(__name__)

THROTTLE_MESSAGES = {
    "reservation_hour": "예약 확인서 분석 요청이 너무 많아요. 잠시 후 다시 시도해 주세요. (시간당 10회)",
    "reservation_day": "오늘 예약 확인서 분석 한도(30회)를 모두 썼어요. 내일 다시 시도하거나 직접 입력해 주세요.",
}


class _Throttle(UserRateThrottle):
    """
    분석 요청 제한(사용자별). 모든 제한을 통과했을 때만 한 번으로 센다
    (한 제한에 걸려 거절된 요청이 다른 제한의 횟수를 쓰지 않게).
    """

    def throttle_success(self):
        return True

    def record(self):
        self.history.insert(0, self.now)
        self.cache.set(self.key, self.history, self.duration)


class HourThrottle(_Throttle):
    scope = "reservation_hour"


class DayThrottle(_Throttle):
    scope = "reservation_day"


def check_limits(request, view):
    """
    모델을 부르기 직전에 확인한다(파일 검증에서 거절된 요청은 세지 않는다). 넘으면 429 응답, 아니면 None(이번 요청을 센다).
    """
    throttles = [HourThrottle(), DayThrottle()]
    denied = [throttle for throttle in throttles if not throttle.allow_request(request, view)]
    if denied:
        wait = max(int(throttle.wait() or 0) for throttle in denied)
        scope = "reservation_day" if any(t.scope == "reservation_day" for t in denied) else "reservation_hour"
        return Response(
            {"detail": THROTTLE_MESSAGES[scope]},
            status=status.HTTP_429_TOO_MANY_REQUESTS,
            headers={"Retry-After": str(max(wait, 1))},
        )
    for throttle in throttles:
        throttle.record()
    return None


class ReservationView(APIView):
    permission_classes = [IsAuthenticated]

    def initial(self, request, *args, **kwargs):
        if not getattr(settings, "RESERVATION_ANALYSIS_ENABLED", False):
            raise Http404
        super().initial(request, *args, **kwargs)


# 요청 본문 상한: 파일 합계 상한 + multipart 경계·필드 여유. 넘으면 본문을 읽기 전에 거절한다.
# (FILE_UPLOAD_MAX_MEMORY_SIZE와 같은 11MB라 업로드 파일은 임시 파일 없이 메모리에서만 다룬다)
MAX_ANALYZE_REQUEST_BYTES = files.MAX_TOTAL_BYTES + 1024 * 1024


class AnalyzeView(ReservationView):
    """
    `file` 한 개(PDF·JPG·PNG) 또는 이미지 `files` 여러 장(JPG·PNG, 최대 4장·합계 10MB)을 받는다.
    여러 장은 모델을 한 번만 부르고 같은 항공편·숙소 예약을 하나로 합친 뒤, 읽지 못한·중복된 이미지를 notices로 알려 준다.
    """

    parser_classes = [MultiPartParser]

    def initial(self, request, *args, **kwargs):
        # 인증(세션 인증의 CSRF 확인은 본문을 읽는다)보다 먼저, 본문을 읽지 않고 크기만 확인한다.
        if getattr(settings, "RESERVATION_ANALYSIS_ENABLED", False):
            try:
                length = int(request.META.get("CONTENT_LENGTH") or 0)
            except ValueError:
                length = 0
            if length > MAX_ANALYZE_REQUEST_BYTES:
                raise ParseError("파일은 합계 10MB 이하로 올려 주세요.")
        super().initial(request, *args, **kwargs)

    def post(self, request):
        kind = request.data.get("type")
        uploads = request.FILES.getlist("files") or ([request.FILES["file"]] if "file" in request.FILES else [])
        if kind not in KINDS:
            return Response({"detail": "예약 종류(항공권·숙소)를 선택해 주세요."}, status=status.HTTP_400_BAD_REQUEST)
        if not uploads:
            return Response({"detail": "파일을 선택해 주세요."}, status=status.HTTP_400_BAD_REQUEST)

        indexes = [0]
        try:
            if len(uploads) == 1:
                prepared = files.prepare(uploads[0])
            else:
                documents, indexes = files.prepare_many(uploads)
                prepared = documents if len(documents) > 1 else documents[0]
        except files.ReservationFileError as exc:
            body = {"detail": str(exc)}
            if exc.index is not None:
                body["file_index"] = exc.index
            return Response(body, status=status.HTTP_400_BAD_REQUEST)

        notices = [
            f"{index + 1}번째 이미지는 앞의 이미지와 같은 파일이라 한 번만 읽었어요."
            for index in range(len(uploads)) if index not in indexes
        ]
        started = time.monotonic()
        # 텍스트 PDF는 규칙으로 먼저 읽는다. 확실하게 읽은 경우에만 쓰고, 그때는 AI를 부르지 않아 분석 한도도 쓰지 않는다.
        text_pdf = not isinstance(prepared, list) and prepared.method == files.PDF_TEXT
        outcome = parsing.parse(kind, prepared.text) if text_pdf else None
        if outcome and outcome.document:
            result = validate.build_result(kind, outcome.document)
            method, pages, parser = prepared.method, prepared.pages, "rule"
            return self._respond(kind, result, method, pages, parser, None, notices, uploads, started)

        limited = check_limits(request, self)
        if limited:
            return limited

        try:
            parsed = extract.extract(kind, prepared)
        except extract.ReservationAiError as exc:
            return Response({"detail": str(exc)}, status=exc.status_code)

        if isinstance(prepared, list):
            raw = parsed.model_dump()
            unreadable = sorted({n for n in raw.pop("unreadable_images", []) if isinstance(n, int) and 1 <= n <= len(indexes)})
            notices += [f"{indexes[n - 1] + 1}번째 이미지에서 {KIND_LABELS[kind]} 정보를 찾지 못했어요." for n in unreadable]
            document, conflicts = merge.combine(kind, validate.normalize(kind, raw))
            result = validate.build_result(kind, document)
            result["warnings"] += conflicts
            method, pages = files.IMAGE, len(prepared)
        else:
            result = validate.build_result(kind, parsed.model_dump())
            method, pages = prepared.method, prepared.pages
        fallback = outcome.reason if outcome else None
        return self._respond(kind, result, method, pages, "ai", fallback, notices, uploads, started)

    @staticmethod
    def _respond(kind, result, method, pages, parser, fallback, notices, uploads, started):
        # 문서 내용·편명·예약번호는 기록하지 않는다(종류·방식·사유 코드·처리 시간만).
        logger.info(
            "reservation analyzed kind=%s method=%s parser=%s fallback=%s pages=%d files=%d valid=%s elapsed_ms=%d",
            kind, method, parser, fallback or "-", pages, len(uploads), result["valid"],
            round((time.monotonic() - started) * 1000),
        )
        return Response({**result, "method": method, "pages": pages, "parser": parser, "notices": notices})


class ValidateView(ReservationView):
    parser_classes = [JSONParser]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "reservation_validate"

    def post(self, request):
        kind = request.data.get("type")
        if kind not in KINDS:
            return Response({"detail": "예약 종류(항공권·숙소)가 올바르지 않아요."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            return Response(validate.build_result(kind, request.data.get("document")))
        except validate.ReservationDataError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)


class TripFromReservationView(ReservationView):
    """
    `POST /api/v1/trips/from-reservations/` — 확인한 예약 정보(항공권 필수·숙소 선택)로 여행을 만든다(2단계).
    여행·비행 구간·숙소를 한 번에 저장하고(부분 저장 없음), 같은 request_id로 다시 오면 처음 만든 여행을 200으로 돌려준다.
    사용자가 위치를 고르지 않은 숙소만 Google Places에서 찾는다(찾지 못해도 만들어진다). AI는 부르지 않는다.
    """

    parser_classes = [JSONParser]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "reservation_validate"

    def post(self, request):
        serializer = reservation_trips.TripFromReservationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            trip, created = reservation_trips.create_trip(request.user, serializer.validated_data, request)
        except reservation_trips.ReservationTripError as exc:
            return Response(exc.detail, status=status.HTTP_400_BAD_REQUEST)
        from ..serializers import TripSerializer

        trip = type(trip).objects.prefetch_related("hotels", "flight_segments").get(pk=trip.pk)
        data = TripSerializer(trip, context={"request": request}).data
        return Response(data, status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


class ReservationConfigView(APIView):
    """`GET /api/v1/reservations/config/` — 예약 확인서 기능을 쓸 수 있는지(화면이 '예약 정보로 만들기'를 보일지 정한다)."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response({"enabled": bool(getattr(settings, "RESERVATION_ANALYSIS_ENABLED", False))})


def _trip_for(request, pk):
    from django.shortcuts import get_object_or_404

    from ..models import Trip

    return get_object_or_404(Trip.objects.accessible_to(request.user), pk=pk)


def _trip_and_itinerary(request, trip):
    from ..itinerary_views import itinerary_response
    from ..models import Trip
    from ..serializers import TripSerializer

    trip = Trip.objects.prefetch_related("hotels", "flight_segments").get(pk=trip.pk)
    response = itinerary_response(trip)
    response.data["trip"] = TripSerializer(trip, context={"request": request}).data
    return response


class TripReservationPreviewView(ReservationView):
    """
    `POST /api/v1/trips/{id}/reservations/preview/` — 기존 여행에 예약 정보를 넣으면 무엇이 바뀌는지(저장하지 않음):
    새 구간·숙소, 이미 있는 예약, 숙소 겹침, 여행 기간 변경, 함께 빠지는 자동 카드, 시간이 겹치는 기존 일정.
    """

    parser_classes = [JSONParser]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "reservation_validate"

    def post(self, request, pk):
        trip = _trip_for(request, pk)
        serializer = attach.AttachSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            result = attach.plan(trip, serializer.validated_data)
        except reservation_trips.ReservationTripError as exc:
            return Response(exc.detail, status=status.HTTP_400_BAD_REQUEST)
        return Response(attach.as_response(trip, result))


class ApplySerializer(attach.AttachSerializer):
    # 예약이 여행 기간 밖이면 기간을 늘리는 데 동의해야 저장한다.
    extend_dates = serializers.BooleanField(required=False, default=False)
    # False: 예약 정보만 저장(경로에 더하지 않음). True: 고른 카드를 경로에 넣고 고른 충돌 일정을 지운다.
    reflect = serializers.BooleanField(required=False, default=False)
    cards = serializers.ListField(child=serializers.DictField(), required=False, default=list, max_length=attach.MAX_CARDS)
    remove_item_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1), required=False, default=list, max_length=attach.MAX_CARDS
    )

    def validate_cards(self, value):
        from ..itinerary_views import CardSerializer

        serializer = CardSerializer(data=value, many=True)
        serializer.is_valid(raise_exception=True)
        return serializer.validated_data


class TripReservationApplyView(ReservationView):
    """
    `POST /api/v1/trips/{id}/reservations/apply/` — 예약 정보를 저장하고 승인한 변경만 경로에 반영한다(한 트랜잭션).
    바뀐 여행과 일정을 돌려준다. 같은 예약을 다시 보내면 중복으로 건너뛴다.
    """

    parser_classes = [JSONParser]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "reservation_validate"

    def post(self, request, pk):
        trip = _trip_for(request, pk)
        serializer = ApplySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            trip, _ = attach.apply(
                trip, data, data["cards"], data["remove_item_ids"], data["extend_dates"], data["reflect"]
            )
        except reservation_trips.ReservationTripError as exc:
            return Response(exc.detail, status=status.HTTP_400_BAD_REQUEST)
        return _trip_and_itinerary(request, trip)


class FlightSegmentView(APIView):
    """`DELETE /api/v1/trips/{id}/flight-segments/{order}/` — 예약 항공 구간 하나와 그 자동 카드를 지운다(화면에서 확인 후)."""

    permission_classes = [IsAuthenticated]

    def delete(self, request, pk, order):
        trip = attach.delete_segment(_trip_for(request, pk), order)
        if trip is None:
            return Response({"detail": "항공 구간을 찾을 수 없어요."}, status=status.HTTP_404_NOT_FOUND)
        return _trip_and_itinerary(request, trip)
