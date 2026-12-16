"""
보안 테스트 샌드박스(docker-compose.security.yml)에 가상 데이터를 넣는다.

    docker compose --env-file .env.security -f docker-compose.security.yml exec backend \
        python manage.py seed_security_data [--reset]

- SECURITY 환경(PINROUTE_SECURITY_SANDBOX=1)에서만 실행된다. 개발·운영 DB에서는 바로 멈춘다.
- 가상 계정(@security.example.test) 말고 다른 회원이 있는 DB에서도 멈춘다(실제 데이터가 든 DB를 건드리지 않게).
- 만드는 것
  - 회원 A(여행 주인)·B(다른 회원, IDOR 확인용)·C(A 여행의 일행)·관리자(staff+superuser)와 로그인 토큰
  - A·B의 가상 여행(숙소·일정·경비·예산·체크리스트·요약 메모), A 여행의 초대 링크
  - 업로드 검사용 가상 파일(/app/private_media/security_fixtures): 항공권·숙소 PDF, 사진, 확장자 위장 파일, 크기 초과 파일
- 계정·토큰·ID는 화면에 출력하고 /app/private_media/security_fixtures/accounts.json에도 남긴다(가상 값만 들어 있다).
- --reset: 가상 계정과 그 데이터만 지우고 다시 만든다.
"""

import io
import json
import os
import secrets
from datetime import date, time, timedelta
from decimal import Decimal
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from accounts.authentication import start_session
from accounts.models import Profile
from trips.models import (
    Expense,
    ExpenseShare,
    Hotel,
    ItineraryItem,
    PackingItem,
    Trip,
    TripBudget,
    TripInvitation,
    TripMember,
    TripSummary,
)

User = get_user_model()

SANDBOX_ENV = "PINROUTE_SECURITY_SANDBOX"
SEED_DOMAIN = "security.example.test"
# 업로드 검사용 파일·계정 정보를 남기는 곳. 웹(nginx)이 서빙하지 않고 백엔드(app 사용자)가 쓸 수 있는 private_media 볼륨 안이다.
FIXTURE_DIR = Path(os.environ.get("SECURITY_FIXTURE_DIR", "/app/private_media/security_fixtures"))

# (역할, 이메일 앞부분, 닉네임, 가짜 휴대폰 번호, 관리자 여부)
ACCOUNTS = (
    ("A", "alice", "보안A", "01000000001", False),
    ("B", "bob", "보안B", "01000000002", False),
    ("C", "carol", "보안C", "01000000003", False),
    ("ADMIN", "admin", "보안관리자", "01000000009", True),
)


class Command(BaseCommand):
    help = "보안 테스트 샌드박스에 가상 계정·여행·업로드 파일을 만든다(SECURITY 환경 전용)."

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true", help="가상 계정과 그 데이터를 지우고 다시 만든다.")

    def handle(self, *args, reset=False, **options):
        if os.environ.get(SANDBOX_ENV) != "1":
            raise CommandError(f"SECURITY 환경 전용 명령입니다({SANDBOX_ENV}=1이 아니면 실행하지 않습니다).")
        seed_users = User.objects.filter(email__iendswith=f"@{SEED_DOMAIN}")
        if User.objects.exclude(pk__in=seed_users.values("pk")).exists():
            raise CommandError("가상 계정이 아닌 회원이 있는 DB입니다. 실제 데이터를 건드리지 않도록 멈춥니다.")
        if seed_users.exists() and not reset:
            raise CommandError("가상 데이터가 이미 있습니다. 다시 만들려면 --reset을 붙여 주세요.")

        password = os.environ.get("SECURITY_SEED_PASSWORD") or secrets.token_urlsafe(12)
        with transaction.atomic():
            seed_users.delete()  # 여행·경비·초대 등은 함께 지워진다(CASCADE)
            summary = self.seed(password)
        files = self.write_fixtures()
        summary["fixtures"] = files

        FIXTURE_DIR.mkdir(parents=True, exist_ok=True)
        out = FIXTURE_DIR / "accounts.json"
        out.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        out.chmod(0o600)
        self.report(summary, out)

    # ── 데이터 ──────────────────────────────────────────────

    def seed(self, password):
        users, accounts = {}, []
        for role, name, nickname, phone, is_admin in ACCOUNTS:
            email = f"{name}@{SEED_DOMAIN}"
            user = User.objects.create_user(username=email, email=email, password=password,
                                            is_staff=is_admin, is_superuser=is_admin)
            Profile.objects.create(user=user, nickname=nickname, phone=phone)
            users[role] = user
            accounts.append({"role": role, "id": user.id, "email": email, "password": password,
                             "token": start_session(user).key})

        start = timezone.localdate() + timedelta(days=30)
        trip_a = self.trip(users["A"], "도쿄", "tokyo", start, "보안A 여행 메모", members=[users["A"], users["C"]])
        trip_b = self.trip(users["B"], "오사카", "osaka", start + timedelta(days=7), "보안B 여행 메모",
                           members=[users["B"]])
        TripMember.objects.create(trip=trip_a, user=users["C"])
        now = timezone.now()
        invitation = TripInvitation.objects.create(trip=trip_a, token=secrets.token_urlsafe(24), created_at=now,
                                                   expires_at=now + timedelta(days=TripInvitation.VALID_DAYS))
        return {
            "base_url": os.environ.get("FRONTEND_URL", "https://localhost:8443"),
            "accounts": accounts,
            "trips": {"A": self.trip_ids(trip_a), "B": self.trip_ids(trip_b)},
            "invitation_token_A": invitation.token,
        }

    def trip(self, owner, city, city_code, start, memo, members):
        end = start + timedelta(days=2)
        trip = Trip.objects.create(owner=owner, destinations=[{"city": city, "city_code": city_code}],
                                   start_date=start, end_date=end, itinerary_initialized=True)
        Hotel.objects.create(trip=trip, name=f"{city} 가상 호텔", address=f"{city} 가상 주소 1-2-3",
                             phone="+81-0-0000-0000", check_in=start, check_out=end,
                             check_in_time=time(15), check_out_time=time(11))
        for day_offset in range(3):
            for order, (kind, title) in enumerate((("sight", f"{city} 가상 관광지"), ("restaurant", f"{city} 가상 식당"))):
                ItineraryItem.objects.create(trip=trip, day=start + timedelta(days=day_offset), order=order, kind=kind,
                                             title=f"{title} {day_offset + 1}", time=time(10 + order * 3),
                                             address=f"{city} 가상 주소 {day_offset}-{order}")
        TripBudget.objects.create(trip=trip, amount_krw=1_000_000)
        TripSummary.objects.create(trip=trip, memo=memo)
        PackingItem.objects.create(trip=trip, category=PackingItem.Category.ESSENTIALS, text="여권(가상)")
        expense = Expense.objects.create(trip=trip, title=f"{city} 가상 식비", amount=Decimal("3000"), currency="JPY",
                                         amount_krw=27000, spent_on=start, category=Expense.Category.FOOD,
                                         memo="가상 경비 메모", payer=owner, payer_name=owner.profile.nickname)
        for member in members:
            ExpenseShare.objects.create(expense=expense, user=member, user_ref=member.id,
                                        user_name=member.profile.nickname)
        return trip

    @staticmethod
    def trip_ids(trip):
        return {
            "trip_id": trip.id,
            "hotel_ids": list(trip.hotels.values_list("id", flat=True)),
            "itinerary_item_ids": list(trip.itinerary_items.values_list("id", flat=True)),
            "expense_ids": list(trip.expenses.values_list("id", flat=True)),
            "packing_item_ids": list(trip.packing_items.values_list("id", flat=True)),
        }

    # ── 업로드 검사용 파일 ────────────────────────────────────

    def write_fixtures(self):
        from PIL import Image
        from reportlab.lib.pagesizes import A4
        from reportlab.pdfgen import canvas

        FIXTURE_DIR.mkdir(parents=True, exist_ok=True)

        def pdf(lines):
            buffer = io.BytesIO()
            page = canvas.Canvas(buffer, pagesize=A4)
            for index, line in enumerate(lines):
                page.drawString(72, 760 - index * 18, line)
            page.save()
            return buffer.getvalue()

        def image(fmt):
            buffer = io.BytesIO()
            Image.new("RGB", (640, 480), (79, 70, 229)).save(buffer, format=fmt)
            return buffer.getvalue()

        fixtures = {
            # 정상 파일(가상 예약 정보. 실제 예약번호·승객명 아님)
            "flight_sample.pdf": pdf(["E-TICKET (SAMPLE / NOT REAL)", "Passenger: TEST/USER", "Booking: TEST000",
                                      "ICN -> NRT  2099-01-01 09:00"]),
            "hotel_sample.pdf": pdf(["HOTEL VOUCHER (SAMPLE / NOT REAL)", "Guest: TEST USER", "Check-in: 2099-01-01",
                                     "Check-out: 2099-01-03"]),
            "photo_sample.jpg": image("JPEG"),
            "photo_sample.png": image("PNG"),
            # 비정상 파일(검증 로직 확인용)
            "disguised_text.pdf": b"this is plain text pretending to be a pdf\n",
            "disguised_pdf.jpg": pdf(["NOT AN IMAGE"]),
            "truncated.pdf": pdf(["TRUNCATED"])[:200],
            "oversized.pdf": b"%PDF-1.4\n" + b"0" * (11 * 1024 * 1024),
        }
        for name, content in fixtures.items():
            (FIXTURE_DIR / name).write_bytes(content)
        return {name: len(content) for name, content in fixtures.items()}

    # ── 출력 ─────────────────────────────────────────────────

    def report(self, summary, out):
        self.stdout.write(self.style.SUCCESS("가상 데이터를 만들었습니다(SECURITY 환경 전용 값)."))
        for account in summary["accounts"]:
            self.stdout.write(f"  {account['role']:<5} id={account['id']:<4} {account['email']:<32} "
                              f"password={account['password']}  token={account['token']}")
        for role, ids in summary["trips"].items():
            self.stdout.write(f"  여행 {role}: {ids}")
        self.stdout.write(f"  A 여행 초대 토큰: {summary['invitation_token_A']}")
        self.stdout.write(f"  업로드 검사용 파일: {FIXTURE_DIR} ({len(summary['fixtures'])}개)")
        self.stdout.write(f"  전체 내용: {out}")
