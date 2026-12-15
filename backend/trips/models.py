import uuid

from django.conf import settings
from django.db import models, transaction
from django.db.models import F, Q
from django.db.models.signals import post_delete
from django.dispatch import receiver
from django.utils import timezone

from .storage import private_storage


class TimeStampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True

class Airline(models.Model):
    """항공사 정보. IATA 코드 기반."""

    name_ko = models.CharField("국문 항공사명", max_length=100)
    iata_code = models.CharField("iata 코드", max_length=2, unique=True)
    country = models.CharField("국가", max_length=100, blank=True, null=True)

    class Meta:
        verbose_name = "항공사"
        verbose_name_plural = "항공사"
        ordering = ("name_ko",)

    def __str__(self) -> str:
        return f"[{self.iata_code}] {self.name_ko}"

class TripQuerySet(models.QuerySet):
    def accessible_to(self, user):
        """회원이 보고 편집할 수 있는 여행: 직접 만든 여행 + 초대받아 함께하는 여행."""
        return self.filter(
            Q(owner=user) | Q(pk__in=TripMember.objects.filter(user=user).values("trip_id"))
        )


class Trip(TimeStampedModel):
    """온보딩 Step 1(목적지) + Step 2(항공권/날짜)의 결과물."""

    class DateSource(models.TextChoices):
        FLIGHT = "flight", "항공권 기반"
        MANUAL = "manual", "날짜만 등록"

    class Color(models.TextChoices):
        """캘린더에 표시할 여행 색. 기본 색상 + 서비스 대표색(인디고)."""

        INDIGO = "indigo", "인디고"
        RED = "red", "빨강"
        ORANGE = "orange", "주황"
        YELLOW = "yellow", "노랑"
        GREEN = "green", "초록"
        BLUE = "blue", "파랑"
        PURPLE = "purple", "보라"
        GRAY = "gray", "회색"

    # [{"city": "도쿄", "city_code": "tokyo"}, {"city": "오사카", "city_code": "osaka"}]
    # city_code는 서비스 자체 도시 id(backend/data/cities.json)다. IATA 코드가 없는 소도시도 있다.
    # 도시 이동 순서를 그대로 유지하므로 list 순서가 곧 여행 동선이다.
    destinations = models.JSONField(
        "여행지",
        default=list,
        blank=True,
        help_text='[{"city": "도시명", "city_code": "도시코드"}] 형태의 목록',
    )
    start_date = models.DateField("여행 시작일")
    end_date = models.DateField("여행 종료일")
    date_source = models.CharField(
        "날짜 출처", max_length=10, choices=DateSource.choices, default=DateSource.MANUAL
    )
    # Step 2에서 항공권을 입력하지 않으면 null.
    # {"airline": "KE", "flight_number": "KE001", "departure_at": "...", "arrival_at": "...",
    #  "return_flight_number": "KE002", "return_departure_at": "...", "return_arrival_at": "..."}
    flight_info = models.JSONField("항공권 정보", null=True, blank=True)
    # 비어 있으면 프론트가 여행마다 팔레트에서 자동으로 고른다.
    color = models.CharField("색상", max_length=10, choices=Color.choices, blank=True, default="")
    # 여행을 만든 회원. 회원 연결 전에 만든 여행은 비어 있어 누구의 목록에도 나오지 않는다.
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="회원",
        related_name="trips",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
    )
    # 상세 화면을 처음 열 때 항공편·숙소로 일정 카드를 한 번 만들었는지
    itinerary_initialized = models.BooleanField("일정 초기화 여부", default=False)
    # 짐싸기 노트를 처음 열 때 기본 준비물을 한 번 넣었는지 (지운 기본 항목이 다시 생기지 않도록)
    packing_initialized = models.BooleanField("짐싸기 노트 초기화 여부", default=False)
    # 예약 정보로 만들 때 화면이 보낸 요청 번호. 같은 요청이 두 번 와도 여행을 하나만 만든다(직접 등록은 비어 있다).
    creation_key = models.CharField("생성 요청 번호", max_length=64, null=True, blank=True, unique=True)

    objects = TripQuerySet.as_manager()

    class Meta:
        verbose_name = "여행"
        verbose_name_plural = "여행"
        ordering = ("-start_date", "-id")
        constraints = [
            models.CheckConstraint(
                condition=Q(end_date__gte=F("start_date")),
                name="trip_end_date_gte_start_date",
            )
        ]

    def __str__(self) -> str:
        return f"{self.destination_label} ({self.start_date} ~ {self.end_date})"

    @property
    def city_names(self) -> list[str]:
        """destinations에서 도시명만 순서대로 뽑아낸다."""
        return [
            entry["city"]
            for entry in (self.destinations or [])
            if isinstance(entry, dict) and entry.get("city")
        ]

    @property
    def destination_label(self) -> str:
        """`도쿄 → 나고야 → 오사카` 형태의 사람이 읽는 동선 표기."""
        return " → ".join(self.city_names) or "목적지 미정"

    @property
    def nights(self) -> int:
        return (self.end_date - self.start_date).days

    @property
    def has_flight(self) -> bool:
        return bool(self.flight_info)


class Hotel(TimeStampedModel):
    """온보딩 Step 3. Skip 가능하므로 Trip 당 0개 이상."""

    trip = models.ForeignKey(Trip, related_name="hotels", on_delete=models.CASCADE)
    name = models.CharField("숙소명", max_length=150)
    # 예약 확인서에 주소가 없을 수 있어 비워 둘 수 있다.
    address = models.CharField("주소", max_length=255, blank=True, default="")
    # Google Places에서 고른 숙소. 직접 입력한 숙소는 비어 있다.
    place_id = models.CharField("Google Place ID", max_length=255, blank=True, default="")
    latitude = models.FloatField("위도", null=True, blank=True)
    longitude = models.FloatField("경도", null=True, blank=True)
    # Google Places 전화번호 (여행 상세 숙소 카드에 표시)
    phone = models.CharField("전화번호", max_length=40, blank=True, default="")
    # 이 숙소가 속한 여행지(Trip.destinations의 city_code)
    city_code = models.CharField("도시코드", max_length=32, blank=True, default="")
    check_in = models.DateField("체크인")
    # 체크아웃 미정(막날 공항 이동 등)인 경우를 위해 Nullable.
    check_out = models.DateField("체크아웃", null=True, blank=True)
    # 예약 확인서에 적힌 체크인·체크아웃 시각(현지). 확정된 시각이라 경로 카드에 그대로 보여 주고 바꾸지 않는다.
    check_in_time = models.TimeField("체크인 시각", null=True, blank=True)
    check_out_time = models.TimeField("체크아웃 시각", null=True, blank=True)

    class Meta:
        verbose_name = "숙소"
        verbose_name_plural = "숙소"
        ordering = ("check_in", "id")
        constraints = [
            models.CheckConstraint(
                condition=Q(check_out__isnull=True) | Q(check_out__gte=F("check_in")),
                name="hotel_check_out_gte_check_in",
            )
        ]

    def __str__(self) -> str:
        return f"{self.name} @ {self.trip.destination_label}"

    @property
    def nights(self):
        if self.check_out is None:
            return None
        return (self.check_out - self.check_in).days


class FlightSegment(TimeStampedModel):
    """
    예약 정보로 만든 여행의 비행 구간(왕복·편도·경유·다구간을 구간마다 하나씩). 시각은 각 공항의 현지 시각이다.
    Trip.flight_info는 기존 화면·AI 기능을 위해 이 구간들의 요약(첫 가는 편·마지막 오는 편)으로 함께 저장한다.
    구간이 있는 여행의 항공편은 예약 정보로 관리하므로 AI·경로 카드로 바꾸지 않는다.
    직접 등록한 여행에는 구간이 없다(flight_info만 있다).
    """

    class Direction(models.TextChoices):
        OUTBOUND = "outbound", "가는 편"
        RETURN = "return", "오는 편"

    trip = models.ForeignKey(Trip, related_name="flight_segments", on_delete=models.CASCADE)
    order = models.PositiveSmallIntegerField("순서")
    direction = models.CharField("방향", max_length=8, choices=Direction.choices, default=Direction.OUTBOUND)
    airline_name = models.CharField("항공사", max_length=60, blank=True, default="")
    flight_number = models.CharField("항공편명", max_length=12)
    departure_airport_code = models.CharField("출발 공항 코드", max_length=3)
    departure_airport_name = models.CharField("출발 공항 이름", max_length=80, blank=True, default="")
    arrival_airport_code = models.CharField("도착 공항 코드", max_length=3)
    arrival_airport_name = models.CharField("도착 공항 이름", max_length=80, blank=True, default="")
    departure_date = models.DateField("출발 날짜(현지)")
    departure_time = models.TimeField("출발 시각(현지)")
    arrival_date = models.DateField("도착 날짜(현지)", null=True, blank=True)
    arrival_time = models.TimeField("도착 시각(현지)", null=True, blank=True)
    status = models.CharField("예약 상태", max_length=40, blank=True, default="")

    class Meta:
        verbose_name = "비행 구간"
        verbose_name_plural = "비행 구간"
        ordering = ("order", "id")
        constraints = [models.UniqueConstraint(fields=("trip", "order"), name="flight_segment_order_unique")]

    def __str__(self) -> str:
        return f"{self.trip_id} #{self.order} {self.flight_number}"


class ItineraryItem(TimeStampedModel):
    """
    여행 상세의 일정 카드 한 장. 날짜(day)별로 order 순서대로 보여준다.
    항공편·숙소 카드는 상세 화면을 처음 열 때 만들어지고(source=auto), 장소는 직접(manual)·AI(ai)로 추가한다.
    stops는 카드 안의 위치 목록(지도 핀): [{"kind", "caption", "label", "lat", "lng"}]
    """

    class Kind(models.TextChoices):
        FLIGHT = "flight", "항공편"
        HOTEL = "hotel", "숙소"
        AIRPORT = "airport", "공항"
        SIGHT = "sight", "관광지"
        RESTAURANT = "restaurant", "식당"
        CAFE = "cafe", "카페"

    class Source(models.TextChoices):
        AUTO = "auto", "항공편·숙소"
        MANUAL = "manual", "직접 추가"
        AI = "ai", "AI 추천"

    trip = models.ForeignKey(Trip, related_name="itinerary_items", on_delete=models.CASCADE)
    day = models.DateField("날짜")
    order = models.PositiveIntegerField("순서", default=0)
    kind = models.CharField("유형", max_length=12, choices=Kind.choices)
    source = models.CharField("추가 방법", max_length=8, choices=Source.choices, default=Source.MANUAL)
    title = models.CharField("이름", max_length=150)
    # 방문 시각(선택). 숙소 카드처럼 시각 대신 "체크인" 등을 보여줄 때는 time_label을 쓴다.
    time = models.TimeField("시간", null=True, blank=True)
    time_label = models.CharField("시간 표기", max_length=20, blank=True, default="")
    subtitle = models.CharField("부가 설명", max_length=100, blank=True, default="")
    stops = models.JSONField("위치", default=list, blank=True)
    # 예상 체류 시간(분). AI가 정한 값. 비어 있으면 모른다(일정 계산에서는 종류별 기본값을 쓴다).
    stay_minutes = models.PositiveSmallIntegerField("예상 체류 시간(분)", null=True, blank=True)
    # 예상 도착 시각. 'AI와 함께 만들기'가 이동 시간으로 계산한 값이며 추정치다. 순서·시간을 직접 바꾸면 지워진다.
    expected_arrival = models.TimeField("예상 도착 시각", null=True, blank=True)
    # 장소 상세 (Google Places)
    place_id = models.CharField("Google Place ID", max_length=255, blank=True, default="")
    address = models.CharField("주소", max_length=255, blank=True, default="")
    phone = models.CharField("전화번호", max_length=40, blank=True, default="")
    opening_hours = models.JSONField("영업시간", default=list, blank=True)

    class Meta:
        verbose_name = "일정"
        verbose_name_plural = "일정"
        ordering = ("day", "order", "id")

    def __str__(self) -> str:
        return f"{self.day} #{self.order} {self.title}"


class PackingItem(TimeStampedModel):
    """짐싸기 노트의 준비물. 기본 준비물로 시작하고 사용자가 직접 더하거나 지운다."""

    class Category(models.TextChoices):
        """화면에도 이 순서대로 나온다."""

        TODO = "todo", "해야 할 일"
        ESSENTIALS = "essentials", "필수 준비물"
        TOILETRIES = "toiletries", "세면도구/화장품"
        CLOTHING = "clothing", "의류"
        ELECTRONICS = "electronics", "전자제품"
        MEDICINE = "medicine", "상비약"
        ETC = "etc", "기타"

    trip = models.ForeignKey(Trip, related_name="packing_items", on_delete=models.CASCADE)
    category = models.CharField("분류", max_length=12, choices=Category.choices, default=Category.ETC)
    text = models.CharField("준비물", max_length=100)
    done = models.BooleanField("챙김", default=False)
    is_default = models.BooleanField("기본 준비물", default=False)

    class Meta:
        verbose_name = "짐싸기 준비물"
        verbose_name_plural = "짐싸기 준비물"
        ordering = ("created_at", "id")

    def __str__(self) -> str:
        return self.text


class TripMember(models.Model):
    """
    초대 링크로 여행에 함께하는 일행. 만든 회원(Trip.owner)은 포함하지 않는다.
    일정·장소·항공·숙소·AI·짐싸기 노트는 만든 회원과 똑같이 편집하고,
    여행 삭제·초대 링크 발급·일행 내보내기는 만든 회원만 한다.
    """

    # 만든 회원을 빼고 함께할 수 있는 일행 수
    MAX_PER_TRIP = 10

    trip = models.ForeignKey(Trip, related_name="members", on_delete=models.CASCADE)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, related_name="trip_memberships", on_delete=models.CASCADE
    )
    joined_at = models.DateTimeField("참여일", auto_now_add=True)

    class Meta:
        verbose_name = "여행 일행"
        verbose_name_plural = "여행 일행"
        ordering = ("joined_at", "id")
        constraints = [
            models.UniqueConstraint(fields=("trip", "user"), name="trip_member_unique"),
        ]

    def __str__(self) -> str:
        return f"{self.user} @ {self.trip_id}"


class TripInvitation(models.Model):
    """
    여행 초대 링크(/trips/invite/{token}). 여행마다 하나이고 만든 뒤 7일 동안 쓸 수 있다.
    새 링크를 만들면 토큰을 바꿔 저장하므로 이전 링크는 바로 쓸 수 없게 된다.
    """

    VALID_DAYS = 7

    trip = models.OneToOneField(Trip, related_name="invitation", on_delete=models.CASCADE)
    token = models.CharField("토큰", max_length=64, unique=True)
    created_at = models.DateTimeField("발급일")
    expires_at = models.DateTimeField("만료일")

    class Meta:
        verbose_name = "여행 초대 링크"
        verbose_name_plural = "여행 초대 링크"

    def __str__(self) -> str:
        return f"{self.trip_id} ~{self.expires_at:%Y-%m-%d}"

    @property
    def is_valid(self) -> bool:
        return self.expires_at > timezone.now()


class TripBudget(TimeStampedModel):
    """여행 전체 예산(원). 여행마다 하나이며, 만든 회원과 일행이 함께 보고 고친다."""

    # 예산과 지출 한 건의 최대 금액(원). 지출 통화와 관계없이 예산은 원화로 관리한다.
    MAX_AMOUNT_KRW = 99_999_999_999

    trip = models.OneToOneField(Trip, related_name="budget", on_delete=models.CASCADE)
    amount_krw = models.PositiveBigIntegerField("총예산(원)")

    class Meta:
        verbose_name = "여행 예산"
        verbose_name_plural = "여행 예산"

    def __str__(self) -> str:
        return f"{self.trip_id}: {self.amount_krw:,}원"


class Expense(TimeStampedModel):
    """
    여행 지출 내역. 금액은 Decimal/정수로만 다룬다(부동소수점 오차 없음).
    - amount·currency: 입력한 금액과 통화. amount_krw: 원화 환산 금액(정수 원).
    - rate_per_krw: 지출 당시 적용한 환율(1원당 현지 통화 금액). 원화 지출은 비어 있다.
      저장해 두므로 환율 API가 멈춰도 기존 내역은 그대로 조회된다.
    - payer: 결제한 회원. 회원이 탈퇴해도 내역과 정산이 어긋나지 않게 이름(payer_name)과 번호(payer_ref)를 함께 남긴다.
    - shares: 비용을 나누는 인원(ExpenseShare). 비어 있으면 정산하지 않는 지출이다(분담 인원을 정하기 전의 내역).
    """

    class Category(models.TextChoices):
        TRANSPORT = "transport", "교통"
        LODGING = "lodging", "숙박"
        FOOD = "food", "식비"
        SIGHTSEEING = "sightseeing", "관광"
        SHOPPING = "shopping", "쇼핑"
        ETC = "etc", "기타"

    class SplitMethod(models.TextChoices):
        EQUAL = "equal", "균등 분할"
        CUSTOM = "custom", "직접 입력"

    # 한 여행에 둘 수 있는 지출 수
    MAX_PER_TRIP = 500
    MAX_AMOUNT_KRW = TripBudget.MAX_AMOUNT_KRW

    trip = models.ForeignKey(Trip, related_name="expenses", on_delete=models.CASCADE)
    title = models.CharField("지출명", max_length=60)
    amount = models.DecimalField("금액", max_digits=14, decimal_places=2)
    currency = models.CharField("통화", max_length=3, default="KRW")
    rate_per_krw = models.DecimalField("적용 환율(1원당)", max_digits=24, decimal_places=12, null=True, blank=True)
    amount_krw = models.PositiveBigIntegerField("원화 환산 금액")
    spent_on = models.DateField("지출일")
    category = models.CharField("분류", max_length=12, choices=Category.choices, default=Category.ETC)
    memo = models.CharField("메모", max_length=200, blank=True, default="")
    payer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        related_name="paid_expenses",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
    )
    payer_name = models.CharField("결제자 이름", max_length=30, blank=True, default="")
    # 분담 방식: 균등 분할 또는 사람마다 금액을 직접 입력(ExpenseShare.custom_amount)
    split_method = models.CharField("분담 방식", max_length=6, choices=SplitMethod.choices, default="equal")
    # 결제자의 회원 번호 사본. 회원이 탈퇴해 payer가 비어도 정산에서 같은 사람으로 계속 구분한다.
    payer_ref = models.PositiveIntegerField("결제자 번호", null=True, blank=True)

    class Meta:
        verbose_name = "여행 지출"
        verbose_name_plural = "여행 지출"
        ordering = ("-spent_on", "-id")
        indexes = [models.Index(fields=("trip", "spent_on"), name="expense_trip_spent_on_idx")]

    def __str__(self) -> str:
        return f"{self.spent_on} {self.title} {self.amount_krw:,}원"


class ExpenseShare(models.Model):
    """
    지출을 나누는 인원 한 명. 지출 금액은 이 인원끼리 균등하게 나눈다(계산은 trips.settlement).
    균등 분할의 부담액은 저장하지 않고 읽을 때 계산하므로 지출 금액·인원이 바뀌면 정산도 바로 다시 계산된다.
    직접 입력은 사람마다 입력한 금액(custom_amount)의 비율로 원화 부담액을 읽을 때 계산한다.
    회원이 탈퇴해도 번호(user_ref)와 이름(user_name)이 남아 내역과 정산이 유지된다.
    """

    expense = models.ForeignKey(Expense, related_name="shares", on_delete=models.CASCADE)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        related_name="expense_shares",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
    )
    user_ref = models.PositiveIntegerField("회원 번호")
    user_name = models.CharField("이름", max_length=30, blank=True, default="")
    # 분담 방식이 직접 입력일 때 이 사람이 부담하는 금액(지출 통화 기준). 균등 분할이면 비어 있다.
    custom_amount = models.DecimalField("직접 입력 금액", max_digits=14, decimal_places=2, null=True, blank=True)

    class Meta:
        verbose_name = "지출 분담 인원"
        verbose_name_plural = "지출 분담 인원"
        ordering = ("user_ref",)
        constraints = [
            models.UniqueConstraint(fields=("expense", "user_ref"), name="expense_share_unique"),
        ]

    def __str__(self) -> str:
        return f"{self.expense_id} - {self.user_name}"


def trip_photo_upload_to(instance, filename):
    """여행마다 폴더를 나누고, 파일 이름은 추측할 수 없는 값으로 새로 만든다(원래 이름은 쓰지 않는다)."""
    return f"trips/{instance.trip_id}/{uuid.uuid4().hex}.jpg"


class TripSummary(TimeStampedModel):
    """여행 요약의 한 줄 메모. 여행마다 하나이며, 여행 시작일부터 만든 회원과 일행이 함께 쓴다."""

    MEMO_MAX = 300

    trip = models.OneToOneField(Trip, related_name="summary", on_delete=models.CASCADE)
    memo = models.CharField("한 줄 메모", max_length=MEMO_MAX, blank=True, default="")

    class Meta:
        verbose_name = "여행 요약"
        verbose_name_plural = "여행 요약"

    def __str__(self) -> str:
        return f"{self.trip_id}: {self.memo[:20]}"


class TripPhoto(TimeStampedModel):
    """
    여행 요약 사진. 여행당 최대 3장이고 order 순서대로 보여 준다.
    이미지는 DB에 넣지 않고 공개하지 않는 저장소(trips.storage)에 파일로 두며, DB에는 경로와 메타데이터만 둔다.
    """

    MAX_PER_TRIP = 3

    trip = models.ForeignKey(Trip, related_name="photos", on_delete=models.CASCADE)
    image = models.ImageField("사진", upload_to=trip_photo_upload_to, storage=private_storage)
    order = models.PositiveSmallIntegerField("순서", default=0)
    width = models.PositiveIntegerField("너비")
    height = models.PositiveIntegerField("높이")
    size_bytes = models.PositiveIntegerField("파일 크기")

    class Meta:
        verbose_name = "여행 사진"
        verbose_name_plural = "여행 사진"
        ordering = ("order", "id")

    def __str__(self) -> str:
        return f"{self.trip_id} #{self.order}"


@receiver(post_delete, sender=TripPhoto)
def delete_trip_photo_file(sender, instance, **kwargs):
    """사진 행이 지워지면(여행을 지울 때 포함) 파일도 지운다. 지워진 내용이 커밋된 뒤에 지운다."""
    name, storage = instance.image.name, instance.image.storage
    if name:
        transaction.on_commit(lambda: storage.delete(name))


class PlacePhotoUsage(models.Model):
    """장소 사진 과금 호출(Google Place Photos) 월별 사용량. 월 상한(PLACE_PHOTO_MONTHLY_LIMIT)을 넘기 전에 막는 데 쓴다."""

    month = models.CharField("월(태평양 시간 기준)", max_length=7, unique=True)
    count = models.PositiveIntegerField("과금 호출 수", default=0)

    class Meta:
        verbose_name = "장소 사진 사용량"
        verbose_name_plural = "장소 사진 사용량"

    def __str__(self) -> str:
        return f"{self.month}: {self.count}"


class NavitimeUsage(models.Model):
    """
    NAVITIME(RapidAPI) 실제 호출 수. 월·사용자별 하루·분 단위 상한을 PostgreSQL에서 원자적으로 센다(trips.transit).
    키 예: "month:2026-12", "user:7:2026-12-15", "minute:2026-12-15T10:31". 분 단위 행은 호출할 때 오래된 것을 지운다.
    """

    key = models.CharField("구분 키", max_length=64, unique=True)
    count = models.PositiveIntegerField("호출 수", default=0)
    updated_at = models.DateTimeField("갱신 시각", auto_now=True)

    class Meta:
        verbose_name = "NAVITIME 사용량"
        verbose_name_plural = "NAVITIME 사용량"

    def __str__(self) -> str:
        return f"{self.key}: {self.count}"


class NavitimeLock(models.Model):
    """
    같은 구간의 NAVITIME 조회를 여러 Gunicorn worker에 걸쳐 하나만 실행하기 위한 임대(lease) 잠금(trips.transit).
    구간 키의 해시만 저장하고 NAVITIME 응답은 저장하지 않는다. 조회가 끝나면 지우고, worker가 죽어 남은 행은 만료 후 다시 잡을 수 있다.
    owner: 잡은 요청의 무작위 토큰. 푸는 쪽은 자기 토큰의 행만 지운다(만료 뒤 넘겨받은 다른 worker의 잠금을 지우지 않도록).
    """

    key = models.CharField("구간 키 해시", max_length=32, unique=True)
    owner = models.CharField("소유 토큰", max_length=32, default="")
    expires_at = models.DateTimeField("만료 시각")

    class Meta:
        verbose_name = "NAVITIME 조회 잠금"
        verbose_name_plural = "NAVITIME 조회 잠금"
