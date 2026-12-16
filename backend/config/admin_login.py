"""
Django 관리자 로그인 요청 제한. 로그인 시도(POST)만 접속 IP별로 세고(accounts.throttling, 여러 worker 공유),
넘으면 비밀번호를 확인하지 않고 429로 거절한다. 화면 보기(GET)는 세지 않는다.
"""

from django.contrib import admin
from django.http import HttpResponse

from accounts.throttling import AdminLoginThrottle, consume


def admin_login(request, extra_context=None):
    if request.method == "POST":
        throttle = AdminLoginThrottle()
        if consume([throttle], request, None):
            response = HttpResponse(
                "로그인 시도가 너무 많습니다. 잠시 후 다시 시도해 주세요.",
                status=429,
                content_type="text/plain; charset=utf-8",
            )
            response["Retry-After"] = str(max(int(throttle.wait() or 0), 1))
            return response
    return admin.site.login(request, extra_context)
