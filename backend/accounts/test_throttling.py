"""여러 worker가 함께 쓰는 요청 제한(accounts.throttling)과 관리자 로그인 제한."""

import hashlib
import threading
from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.db import DatabaseError, connection
from django.db.models import QuerySet
from django.test import TestCase, TransactionTestCase, override_settings
from django.test.client import RequestFactory
from django.utils import timezone
from rest_framework import throttling as drf_throttling

from .models import RateLimitBucket
from . import throttling
from .throttling import consume

User = get_user_model()

REST_FRAMEWORK_WITH_PROXY = {
    "NUM_PROXIES": 1,
    "DEFAULT_THROTTLE_RATES": {"admin_login": "10/min"},
}


def make_throttle(rate, scope="test", ident="203.0.113.7", now=1_000_000.0):
    """요청 시각을 정할 수 있는 테스트용 throttle(rate는 "5/min" 형식)."""

    class _Throttle(drf_throttling.SimpleRateThrottle):
        def get_rate(self):
            return rate

        def get_cache_key(self, request, view):
            return self.cache_format % {"scope": scope, "ident": ident}

    throttle = _Throttle()
    throttle.timer = lambda: now
    return throttle


class ConsumeTests(TestCase):
    def test_allows_up_to_the_limit_then_denies_with_wait(self):
        results = [consume([make_throttle("3/min")], None, None) for _ in range(4)]
        self.assertEqual([bool(r) for r in results], [False, False, False, True])
        self.assertGreater(results[3][0].wait(), 0)

    def test_window_slides(self):
        for _ in range(3):
            consume([make_throttle("3/min", now=1000.0)], None, None)
        self.assertTrue(consume([make_throttle("3/min", now=1059.0)], None, None))
        self.assertFalse(consume([make_throttle("3/min", now=1061.0)], None, None))

    def test_denied_group_records_nothing(self):
        consume([make_throttle("1/min", scope="minute")], None, None)
        minute, day = make_throttle("1/min", scope="minute"), make_throttle("5/day", scope="day")
        self.assertEqual(consume([minute, day], None, None), [minute])
        # 거절된 요청은 하루 한도를 쓰지 않는다: 하루 기록은 아직 없다.
        self.assertFalse(consume([make_throttle("1/day", scope="day")], None, None))

    def test_identity_is_stored_only_as_keyed_hash(self):
        consume([make_throttle("3/min", ident="198.51.100.23")], None, None)
        bucket = RateLimitBucket.objects.get()
        self.assertNotIn("198.51.100.23", bucket.key)
        self.assertEqual(len(bucket.key), 64)
        # 비밀키 없는 SHA-256(IP 대입으로 역산 가능)이 아니다.
        plain = hashlib.sha256(b"throttle_test_198.51.100.23").hexdigest()
        self.assertNotEqual(bucket.key, plain)

    def test_changing_secret_key_starts_counting_again(self):
        for _ in range(3):
            consume([make_throttle("3/min")], None, None)
        self.assertTrue(consume([make_throttle("3/min")], None, None))
        with override_settings(SECRET_KEY="another-secret-key-for-test-only"):
            self.assertFalse(consume([make_throttle("3/min")], None, None))

    def test_cleanup_failure_keeps_the_recorded_request(self):
        RateLimitBucket.objects.create(key="old", history=[1.0], expires_at=timezone.now() - timedelta(days=1))
        with mock.patch.object(QuerySet, "delete", side_effect=DatabaseError("boom")), \
                self.assertLogs("accounts.throttling", level="WARNING") as logs:
            self.assertFalse(consume([make_throttle("3/min", ident="198.51.100.99", now=timezone.now().timestamp())],
                                     None, None))
        self.assertNotIn("198.51.100.99", " ".join(logs.output))
        self.assertTrue(RateLimitBucket.objects.filter(key="old").exists())
        self.assertEqual(len(RateLimitBucket.objects.exclude(key="old").get().history), 1)

    def test_row_removed_by_another_cleanup_before_locking_is_recreated(self):
        consume([make_throttle("3/min")], None, None)
        real_lock = throttling._lock_buckets
        calls = []

        def lock_after_concurrent_cleanup(keys):
            if not calls:
                RateLimitBucket.objects.filter(key__in=keys).delete()  # 다른 요청의 만료 정리가 먼저 지운 상황
            calls.append(keys)
            return real_lock(keys)

        with mock.patch.object(throttling, "_lock_buckets", side_effect=lock_after_concurrent_cleanup):
            self.assertFalse(consume([make_throttle("3/min")], None, None))
        self.assertEqual(len(RateLimitBucket.objects.get().history), 1)

    def test_expired_buckets_are_removed_when_a_new_key_appears(self):
        RateLimitBucket.objects.create(key="old", history=[1.0], expires_at=timezone.now() - timedelta(days=1))
        consume([make_throttle("3/min", now=timezone.now().timestamp())], None, None)
        self.assertFalse(RateLimitBucket.objects.filter(key="old").exists())


class ConcurrentConsumeTests(TransactionTestCase):
    """스레드마다 DB 연결이 따로라 서로 다른 worker가 동시에 요청하는 것과 같다."""

    def test_concurrent_requests_never_exceed_the_limit(self):
        limit, workers = 5, 20
        barrier = threading.Barrier(workers)
        allowed = []
        errors = []

        def hit():
            try:
                barrier.wait()
                if not consume([make_throttle(f"{limit}/min", now=timezone.now().timestamp())], None, None):
                    allowed.append(1)
            except Exception as error:  # 스레드 안의 예외를 테스트로 넘긴다.
                errors.append(error)
            finally:
                connection.close()

        threads = [threading.Thread(target=hit) for _ in range(workers)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(errors, [])
        self.assertEqual(len(allowed), limit)

    def test_cleanup_running_concurrently_does_not_lose_records(self):
        # 같은 IP의 행은 만료된 상태로 남아 있고, 동시에 새 IP 요청들이 만료 행 정리를 실행한다.
        limit, workers = 5, 30
        hot = make_throttle(f"{limit}/min", ident="203.0.113.50")
        RateLimitBucket.objects.create(key=throttling._bucket_key(hot.get_cache_key(None, None)), history=[1.0],
                                       expires_at=timezone.now() - timedelta(hours=1))
        RateLimitBucket.objects.bulk_create([RateLimitBucket(key=f"stale{i}", history=[1.0],
                                                             expires_at=timezone.now() - timedelta(hours=1))
                                             for i in range(200)])
        barrier = threading.Barrier(workers)
        allowed, errors = [], []

        def hit(n):
            try:
                barrier.wait()
                now = timezone.now().timestamp()
                if n % 2:
                    consume([make_throttle("30/min", ident=f"198.51.100.{n}", now=now)], None, None)
                elif not consume([make_throttle(f"{limit}/min", ident="203.0.113.50", now=now)], None, None):
                    allowed.append(1)
            except Exception as error:
                errors.append(error)
            finally:
                connection.close()

        threads = [threading.Thread(target=hit, args=(n,)) for n in range(workers)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(errors, [])
        self.assertEqual(len(allowed), limit)
        self.assertEqual(len(RateLimitBucket.objects.get(key=throttling._bucket_key(hot.get_cache_key(None, None))).history),
                         limit)
        self.assertFalse(RateLimitBucket.objects.filter(key__startswith="stale").exists())


@override_settings(REST_FRAMEWORK=REST_FRAMEWORK_WITH_PROXY)
class AdminLoginThrottleTests(TestCase):
    url = "/admin/login/"

    def post(self, ip, password="wrong-password"):
        # nginx가 X-Forwarded-For를 실제 접속 IP 하나로 덮어써 넘긴다(NUM_PROXIES=1).
        return self.client.post(self.url, {"username": "admin@example.com", "password": password},
                                HTTP_X_FORWARDED_FOR=ip)

    def test_login_attempts_are_limited_per_ip(self):
        codes = [self.post("203.0.113.10").status_code for _ in range(11)]
        self.assertEqual(codes[:10], [200] * 10)  # 로그인 실패 화면
        self.assertEqual(codes[10], 429)
        response = self.post("203.0.113.10")
        self.assertGreaterEqual(int(response["Retry-After"]), 1)
        # 다른 IP는 따로 센다.
        self.assertEqual(self.post("203.0.113.11").status_code, 200)

    def test_viewing_the_login_page_is_not_counted(self):
        for _ in range(15):
            self.assertEqual(self.client.get(self.url, HTTP_X_FORWARDED_FOR="203.0.113.12").status_code, 200)
        self.assertEqual(self.post("203.0.113.12").status_code, 200)

    def test_correct_password_still_logs_in_under_the_limit(self):
        User.objects.create_superuser("admin@example.com", "admin@example.com", "correct-pass-123!")
        response = self.post("203.0.113.13", password="correct-pass-123!")
        self.assertEqual(response.status_code, 302)

    def test_blocked_attempt_does_not_check_the_password(self):
        User.objects.create_superuser("admin@example.com", "admin@example.com", "correct-pass-123!")
        for _ in range(10):
            self.post("203.0.113.14")
        response = self.post("203.0.113.14", password="correct-pass-123!")
        self.assertEqual(response.status_code, 429)
        self.assertNotIn("_auth_user_id", self.client.session)


class AdminLoginIdentityTests(TestCase):
    def test_identity_uses_real_ip_set_by_proxy(self):
        from .throttling import AdminLoginThrottle

        request = RequestFactory().post("/admin/login/", HTTP_X_FORWARDED_FOR="198.51.100.5", REMOTE_ADDR="172.18.0.5")
        with override_settings(REST_FRAMEWORK=REST_FRAMEWORK_WITH_PROXY):
            self.assertEqual(AdminLoginThrottle().get_ident(request), "198.51.100.5")
        # 프록시가 없는 설정(DEV)에서는 접속 주소를 쓴다.
        with override_settings(REST_FRAMEWORK={"NUM_PROXIES": 0, "DEFAULT_THROTTLE_RATES": {"admin_login": "10/min"}}):
            self.assertEqual(AdminLoginThrottle().get_ident(request), "172.18.0.5")
