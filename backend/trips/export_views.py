"""
여행 일정 내보내기.

- GET /trips/{id}/export/pdf/   여행 일정 PDF 내려받기 — 여행을 함께 쓰는 회원(만든 회원·일행)

PDF에는 trips.export_snapshot.itinerary_snapshot이 고른 필드만 나간다. 저장된 일정만 쓰므로 외부 API·AI를 부르지 않는다.
"""

from urllib.parse import quote

from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from . import export_snapshot, pdf_export
from .models import Trip


class TripPdfView(APIView):
    """여행 일정 PDF 내려받기. 함께 쓰지 않는 회원에게는 여행이 없는 것(404)으로 보인다."""

    permission_classes = [IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "trip_pdf"

    def get(self, request, pk):
        trip = get_object_or_404(Trip.objects.accessible_to(request.user), pk=pk)
        try:
            content = pdf_export.build_itinerary_pdf(export_snapshot.itinerary_snapshot(trip))
        except pdf_export.PdfFontsUnavailable:
            return Response(
                {"detail": "지금은 PDF를 만들 수 없어요. 잠시 후 다시 시도해 주세요."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        filename = f"{export_snapshot.trip_title(trip)} 일정.pdf".replace("/", "-").replace("\\", "-")
        response = HttpResponse(content, content_type="application/pdf")
        response["Content-Disposition"] = (
            f"attachment; filename=\"trip-{trip.id}-itinerary.pdf\"; filename*=UTF-8''{quote(filename)}"
        )
        response["Cache-Control"] = "no-store, private"
        response["X-Content-Type-Options"] = "nosniff"
        return response
