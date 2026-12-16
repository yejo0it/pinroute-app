"""
보안 테스트 샌드박스 가상 데이터 명령(seed_security_data)

- SECURITY 환경(PINROUTE_SECURITY_SANDBOX=1)에서만 실행되고, 가상 계정이 아닌 회원이 있는 DB에서는 멈춘다.
- 회원 A·B·C·관리자와 로그인 토큰, A·B 여행, A 여행의 일행·초대 링크, 업로드 검사용 파일을 만든다.
- 만든 토큰으로 API를 쓸 수 있고, B는 A의 여행에 접근할 수 없다(IDOR 점검의 기준 데이터).
"""

import io
import json
import tempfile
from pathlib import Path
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.management import CommandError, call_command
from rest_framework.test import APIClient, APITestCase

from trips.management.commands import seed_security_data as seed
from trips.models import Trip, TripMember

User = get_user_model()


class SeedSecurityDataTests(APITestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = mock.patch.object(seed, "FIXTURE_DIR", Path(self.tmp.name))
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_command(self, *args, sandbox="1"):
        env = {"PINROUTE_SECURITY_SANDBOX": sandbox, "SECURITY_SEED_PASSWORD": "sandbox-only-pass"}
        with mock.patch.dict("os.environ", env):
            call_command("seed_security_data", *args, stdout=io.StringIO())
        return json.loads((Path(self.tmp.name) / "accounts.json").read_text(encoding="utf-8"))

    def test_refuses_outside_the_sandbox(self):
        with self.assertRaisesMessage(CommandError, "SECURITY 환경 전용"):
            self.run_command(sandbox="")
        self.assertFalse(User.objects.exists())

    def test_refuses_a_db_with_real_members(self):
        User.objects.create_user(username="real@example.com", email="real@example.com")
        with self.assertRaisesMessage(CommandError, "가상 계정이 아닌 회원"):
            self.run_command()
        self.assertEqual(User.objects.count(), 1)

    def test_creates_accounts_trips_and_fixtures(self):
        summary = self.run_command()
        roles = {account["role"]: account for account in summary["accounts"]}
        self.assertEqual(set(roles), {"A", "B", "C", "ADMIN"})
        self.assertTrue(all(a["email"].endswith("@security.example.test") for a in roles.values()))
        admin = User.objects.get(pk=roles["ADMIN"]["id"])
        self.assertTrue(admin.is_staff and admin.is_superuser)
        self.assertTrue(User.objects.get(pk=roles["A"]["id"]).check_password("sandbox-only-pass"))

        trip_a = Trip.objects.get(pk=summary["trips"]["A"]["trip_id"])
        self.assertTrue(TripMember.objects.filter(trip=trip_a, user_id=roles["C"]["id"]).exists())
        self.assertEqual(trip_a.invitation.token, summary["invitation_token_A"])
        self.assertTrue(summary["trips"]["A"]["expense_ids"])
        for name in ("flight_sample.pdf", "photo_sample.jpg", "disguised_text.pdf", "oversized.pdf"):
            self.assertTrue((Path(self.tmp.name) / name).exists(), name)

        def get(role, url):
            client = APIClient()
            client.credentials(HTTP_AUTHORIZATION=f"Token {roles[role]['token']}")
            return client.get(url).status_code

        url = f"/api/v1/trips/{trip_a.id}/"
        self.assertEqual((get("A", url), get("C", url), get("B", url)), (200, 200, 404))

    def test_requires_reset_to_seed_again(self):
        first = self.run_command()
        with self.assertRaisesMessage(CommandError, "--reset"):
            self.run_command()
        second = self.run_command("--reset")
        self.assertEqual(User.objects.count(), 4)
        self.assertNotEqual(first["trips"]["A"]["trip_id"], second["trips"]["A"]["trip_id"])
        self.assertFalse(Trip.objects.filter(pk=first["trips"]["A"]["trip_id"]).exists())
