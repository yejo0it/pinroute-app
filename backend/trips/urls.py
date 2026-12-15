from django.urls import include, path
from rest_framework.routers import DefaultRouter

from . import expense_views as expense
from . import invitation_views as invitation
from . import place_photo_views as place_photo
from . import export_views as export
from .reservations import views as reservation
from . import summary_views as summary
from . import itinerary_views as itinerary
from .views import (
    AirlineViewSet,
    ExchangeRateView,
    HotelDetailView,
    HotelSearchView,
    HotelViewSet,
    TravelConfigView,
    TripViewSet,
    WeatherView,
)

router = DefaultRouter()
router.register("trips", TripViewSet, basename="trip")
router.register("hotels", HotelViewSet, basename="hotel")
router.register("airlines", AirlineViewSet, basename="airline")

urlpatterns = [
    path("places/hotels/", HotelSearchView.as_view(), name="hotel-search"),
    path("places/photo/", place_photo.PlacePhotoView.as_view(), name="place-photo"),
    # 예약 확인서 분석(1단계: 추출·검증만 하고 저장하지 않는다)
    path("reservations/analyze/", reservation.AnalyzeView.as_view(), name="reservation-analyze"),
    path("reservations/validate/", reservation.ValidateView.as_view(), name="reservation-validate"),
    path("reservations/config/", reservation.ReservationConfigView.as_view(), name="reservation-config"),
    path("trips/from-reservations/", reservation.TripFromReservationView.as_view(), name="trip-from-reservations"),
    path("trips/<int:pk>/reservations/preview/", reservation.TripReservationPreviewView.as_view(), name="trip-reservation-preview"),
    path("trips/<int:pk>/reservations/apply/", reservation.TripReservationApplyView.as_view(), name="trip-reservation-apply"),
    path("trips/<int:pk>/flight-segments/<int:order>/", reservation.FlightSegmentView.as_view(), name="trip-flight-segment"),
    path("places/hotels/<str:place_id>/", HotelDetailView.as_view(), name="hotel-detail"),
    path("travel-config/", TravelConfigView.as_view(), name="travel-config"),
    path("travel-info/weather/", WeatherView.as_view(), name="travel-weather"),
    path("travel-info/exchange-rates/", ExchangeRateView.as_view(), name="travel-exchange-rates"),
    # 여행 상세 일정 (router의 trips/{pk}/ 보다 먼저 둔다)
    path("trips/<int:pk>/itinerary/", itinerary.ItineraryView.as_view(), name="trip-itinerary"),
    path("trips/<int:pk>/itinerary/init/", itinerary.ItineraryInitView.as_view(), name="trip-itinerary-init"),
    path("trips/<int:pk>/itinerary/reorder/", itinerary.ItineraryReorderView.as_view(), name="trip-itinerary-reorder"),
    path("trips/<int:pk>/packing-note/", itinerary.PackingNoteView.as_view(), name="trip-packing-note"),
    path("trips/<int:pk>/hotels/<int:hotel_id>/", itinerary.TripHotelView.as_view(), name="trip-hotel"),
    # 여행 경비 (router의 trips/{pk}/ 보다 먼저 둔다)
    path("trips/<int:pk>/expenses/", expense.ExpenseListView.as_view(), name="trip-expenses"),
    path("trips/<int:pk>/budget/", expense.BudgetView.as_view(), name="trip-budget"),
    path("trips/<int:pk>/expense-currencies/", expense.ExpenseCurrenciesView.as_view(), name="trip-expense-currencies"),
    path("trips/<int:pk>/settlement/", expense.SettlementView.as_view(), name="trip-settlement"),
    # 여행 요약(메모·사진)
    path("trips/<int:pk>/summary/", summary.SummaryView.as_view(), name="trip-summary"),
    path("trips/<int:pk>/photos/", summary.PhotoListView.as_view(), name="trip-photos"),
    path("trips/<int:pk>/photos/<int:photo_id>/", summary.PhotoView.as_view(), name="trip-photo"),
    path("trip-photos/<int:photo_id>/file/", summary.PhotoFileView.as_view(), name="trip-photo-file"),
    path("expenses/<int:expense_id>/", expense.ExpenseView.as_view(), name="expense"),
    path("trips/<int:pk>/ai/propose/", itinerary.AiProposeView.as_view(), name="trip-ai-propose"),
    path("trips/<int:pk>/ai/apply/", itinerary.AiApplyView.as_view(), name="trip-ai-apply"),
    # 일행 초대 (router의 trips/{pk}/ 보다 먼저 둔다)
    path("trips/<int:pk>/members/", invitation.TripMembersView.as_view(), name="trip-members"),
    path("trips/<int:pk>/members/<int:user_id>/", invitation.TripMemberView.as_view(), name="trip-member"),
    path("trips/<int:pk>/invitations/", invitation.TripInvitationCreateView.as_view(), name="trip-invitations"),
    path("trips/invitations/<str:token>/accept/", invitation.InvitationAcceptView.as_view(), name="trip-invitation-accept"),
    # 여행 일정 PDF 내보내기 (router의 trips/{pk}/ 보다 먼저 둔다)
    path("trips/<int:pk>/export/pdf/", export.TripPdfView.as_view(), name="trip-export-pdf"),
    path("trips/<int:pk>/days/<str:day>/legs/", itinerary.DayLegsView.as_view(), name="trip-day-legs"),
    path("trips/<int:pk>/days/<str:day>/legs/transit/", itinerary.TransitLegView.as_view(), name="trip-day-transit-leg"),
    path("itinerary-items/<int:item_id>/", itinerary.ItineraryItemView.as_view(), name="itinerary-item"),
    path("packing-items/<int:packing_id>/", itinerary.PackingItemView.as_view(), name="packing-item"),
    path("places/search/", itinerary.PlaceSearchView.as_view(), name="place-search"),
    path("", include(router.urls)),
]
