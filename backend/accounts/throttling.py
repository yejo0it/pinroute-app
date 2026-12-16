"""
여러 Gunicorn worker가 함께 쓰는 요청 제한(DRF throttle).

DRF 기본 throttle은 Django 캐시(설정이 없으면 프로세스별 메모리)에 기록을 두고, 읽기→판단→쓰기를 따로 한다.
그래서 worker마다 횟수가 따로 세지고(한도 × worker 수), 동시 요청은 같은 기록을 읽어 한도를 넘을 수 있다.
여기서는 기록을 PostgreSQL 한 행(RateLimitBucket)에 두고, 행을 잠근 채(SELECT … FOR UPDATE) 확인과 기록을
한 트랜잭션에서 한다(NAVITIME 호출 수의 원자적 카운터와 같은 방식). 한도 계산(최근 기간 안의 요청 수)과
Retry-After(wait)는 DRF와 같다.

구분 키(범위 + 사용자 id 또는 IP)는 SECRET_KEY에서 파생한 요청 제한 전용 키로 HMAC-SHA256 해시해 저장한다.
SECRET_KEY 없이는 IP 대입으로 원문을 찾을 수 없다. SECRET_KEY를 바꾸면 해시가 달라져 기존 기록은 쓰이지 않고
(요청 제한 횟수가 한 번 초기화된다) 만료된 뒤 정리된다.
"""

import hashlib
import hmac
import logging
from datetime import datetime, timedelta, timezone

from django.conf import settings
from django.db import DatabaseError, transaction
from rest_framework import throttling

from .models import RateLimitBucket

logger = logging.getLogger(__name__)

# SECRET_KEY에서 요청 제한 전용 키를 파생할 때 쓰는 구분 값(다른 용도의 HMAC과 키가 겹치지 않게).
KEY_PURPOSE = b"pinroute.accounts.throttling.v1"


def _bucket_key(cache_key):
    derived = hmac.new(settings.SECRET_KEY.encode(), KEY_PURPOSE, hashlib.sha256).digest()
    return hmac.new(derived, cache_key.encode(), hashlib.sha256).hexdigest()


def _lock_buckets(keys):
    """행을 키 순서대로 잠가 돌려준다(여러 행을 잡는 요청끼리 교착되지 않게)."""
    return {
        bucket.key: bucket
        for bucket in RateLimitBucket.objects.select_for_update().filter(key__in=keys).order_by("key")
    }


def _remove_expired(now):
    """기간이 지난 행을 지운다. 요청 기록과 별개라, 실패해도 이미 처리된 요청 제한에는 영향이 없다."""
    try:
        with transaction.atomic():
            RateLimitBucket.objects.filter(expires_at__lt=now).delete()
    except DatabaseError:
        # 키·IP는 남기지 않는다. 다음에 새 구분이 생길 때 다시 지운다.
        logger.warning("요청 제한 만료 기록을 정리하지 못했습니다.", exc_info=True)


def consume(throttles, request, view):
    """
    throttles(SimpleRateThrottle 계열)를 한꺼번에 확인한다. 모두 여유가 있을 때만 이번 요청을 모두에 기록하고,
    하나라도 넘으면 아무것도 기록하지 않는다. 넘은 throttle 목록을 돌려준다(비어 있으면 통과).
    """
    active = []
    for throttle in throttles:
        if throttle.rate is None:
            continue
        throttle.key = throttle.get_cache_key(request, view)
        if throttle.key is None:
            continue
        throttle.now = throttle.timer()
        active.append(throttle)
    if not active:
        return []

    keys = {throttle: _bucket_key(throttle.key) for throttle in active}
    ordered = sorted(set(keys.values()))
    now = datetime.fromtimestamp(active[0].now, tz=timezone.utc)
    created_any = False
    with transaction.atomic():
        for key in ordered:
            _, created = RateLimitBucket.objects.get_or_create(key=key, defaults={"expires_at": now})
            created_any = created_any or created
        buckets = _lock_buckets(ordered)
        missing = [key for key in ordered if key not in buckets]
        if missing:
            # 확인과 잠금 사이에 다른 요청의 만료 정리로 지워진 행은 다시 만들어 잠근다.
            for key in missing:
                RateLimitBucket.objects.get_or_create(key=key, defaults={"expires_at": now})
            buckets = _lock_buckets(ordered)
        denied = []
        for throttle in active:
            history = [t for t in buckets[keys[throttle]].history if t > throttle.now - throttle.duration]
            throttle.history = history
            if len(history) >= throttle.num_requests:
                denied.append(throttle)
        if not denied:
            for throttle in active:
                bucket = buckets[keys[throttle]]
                throttle.history.insert(0, throttle.now)
                bucket.history = throttle.history
                bucket.expires_at = now + timedelta(seconds=throttle.duration)
            for key in {keys[throttle] for throttle in active}:
                buckets[key].save(update_fields=["history", "expires_at"])
    if created_any:
        # 새 구분이 생길 때만, 요청 기록 트랜잭션이 끝난 뒤 따로 지운다(잠금을 잡은 채 다른 행을 기다리지 않게).
        _remove_expired(now)
    return denied


class SharedRateThrottleMixin:
    """DRF SimpleRateThrottle의 기록 저장을 RateLimitBucket(원자적)으로 바꾼다."""

    def allow_request(self, request, view):
        return not consume([self], request, view)


class ScopedRateThrottle(throttling.ScopedRateThrottle):
    def allow_request(self, request, view):
        # DRF ScopedRateThrottle.allow_request와 같이 뷰의 throttle_scope로 한도를 정한 뒤, 기록은 consume으로 한다.
        self.scope = getattr(view, self.scope_attr, None)
        if not self.scope:
            return True
        self.rate = self.get_rate()
        self.num_requests, self.duration = self.parse_rate(self.rate)
        return not consume([self], request, view)


class UserRateThrottle(SharedRateThrottleMixin, throttling.UserRateThrottle):
    pass


class AdminLoginThrottle(SharedRateThrottleMixin, throttling.SimpleRateThrottle):
    """Django 관리자 로그인(POST) 제한. 접속 IP 기준(신뢰 프록시 수는 REST_FRAMEWORK NUM_PROXIES)."""

    scope = "admin_login"

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}
