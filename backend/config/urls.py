from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

from .admin_login import admin_login
from .health import health

urlpatterns = [
    # 관리자 로그인 시도는 요청 제한을 거친 뒤 Django 기본 로그인으로 넘긴다(config.admin_login).
    path("admin/login/", admin_login),
    path("admin/", admin.site.urls),
    # 컨테이너 헬스체크(로그인 불필요, config.health)
    path("api/v1/health/", health, name="health"),
    path("api/v1/auth/", include("accounts.urls")),
    path("api/v1/", include("trips.urls")),
]

# 개발 서버에서만 업로드 파일을 서빙한다 (DEBUG가 아니면 static()은 빈 목록).
urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
