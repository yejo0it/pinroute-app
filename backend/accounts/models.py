import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone


def avatar_upload_to(instance, filename):
    """추측할 수 없는 파일 이름으로 저장한다 (회원 id·원래 파일 이름을 드러내지 않는다)."""
    return f"avatars/{uuid.uuid4().hex}.jpg"


class Profile(models.Model):
    """기본 User(username=email)에 붙는 회원 부가 정보."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, related_name="profile", on_delete=models.CASCADE
    )
    # 이메일 가입은 인증을 마친 번호만 저장한다. 소셜 가입은 비어 있을 수 있다.
    phone = models.CharField("휴대폰 번호", max_length=11, blank=True, default="")
    # 업로드한 사진은 accounts.avatar에서 정사각형 JPEG로 다시 만들어 저장한다(EXIF 위치 정보 제거).
    avatar = models.ImageField("프로필 사진", upload_to=avatar_upload_to, blank=True, default="")
    # 화면에 보이는 이름. 중복을 허용하고, 가입할 때 비워 두면 랜덤으로 만든다(accounts.nickname).
    nickname = models.CharField("닉네임", max_length=12, blank=True, default="")
    # 인증 메일을 보내 두고 아직 확인하지 않은 새 이메일. 취소하면 비워서 보낸 링크를 쓸 수 없게 한다.
    pending_email = models.EmailField("변경 대기 이메일", blank=True, default="")
    # 마이페이지 변경·비밀번호 재설정 시각. 비어 있으면 가입한 뒤로 바꾼 적이 없다(가입일로 표시).
    password_changed_at = models.DateTimeField("비밀번호 변경 시각", null=True, blank=True)

    class Meta:
        verbose_name = "회원 정보"
        verbose_name_plural = "회원 정보"

    def __str__(self) -> str:
        return self.user.username


class AuthSession(models.Model):
    """
    로그인 토큰의 마지막 사용자 활동 시각(비활동 만료 기준). 토큰이 지워지면 함께 지워진다.
    절대 만료 기준(로그인 시각)은 토큰의 created를 쓴다. 정책은 accounts.authentication 참고.
    """

    token = models.OneToOneField("authtoken.Token", related_name="session", on_delete=models.CASCADE)
    last_active_at = models.DateTimeField("마지막 활동 시각", default=timezone.now)

    class Meta:
        verbose_name = "로그인 세션"
        verbose_name_plural = "로그인 세션"


class SocialAccount(models.Model):
    """카카오·네이버 계정과 User의 연결."""

    class Provider(models.TextChoices):
        KAKAO = "kakao", "카카오"
        NAVER = "naver", "네이버"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, related_name="social_accounts", on_delete=models.CASCADE
    )
    provider = models.CharField("제공자", max_length=10, choices=Provider.choices)
    uid = models.CharField("제공자 회원 ID", max_length=100)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "소셜 계정"
        verbose_name_plural = "소셜 계정"
        constraints = [
            models.UniqueConstraint(fields=("provider", "uid"), name="unique_social_account")
        ]

    def __str__(self) -> str:
        return f"{self.provider}:{self.uid}"


class PhoneVerification(models.Model):
    """휴대폰 인증번호 발송 이력. 인증번호는 해시로만 저장한다."""

    phone = models.CharField("휴대폰 번호", max_length=11, db_index=True)
    code_hash = models.CharField("인증번호 해시", max_length=128)
    attempts = models.PositiveSmallIntegerField("입력 시도 횟수", default=0)
    expires_at = models.DateTimeField("만료 시각")
    verified_at = models.DateTimeField("인증 시각", null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "휴대폰 인증"
        verbose_name_plural = "휴대폰 인증"
        ordering = ("-created_at",)

    def __str__(self) -> str:
        return f"{self.phone} ({self.created_at:%Y-%m-%d %H:%M})"


class RateLimitBucket(models.Model):
    """
    요청 제한(accounts.throttling) 기록. 여러 Gunicorn worker·컨테이너가 같은 횟수를 보도록 PostgreSQL에 둔다.
    key: 제한 구분(범위 + 사용자 id 또는 접속 IP)을 SECRET_KEY 파생 키로 HMAC-SHA256 한 값. IP·사용자 id를 그대로 저장하지 않는다.
    history: 제한 기간 안의 요청 시각(Unix 초, 최근 것이 앞). 행을 잠근 채 확인·기록해 동시 요청에도 한도를 넘지 않는다.
    expires_at: 마지막 요청 + 제한 기간. 지난 행은 새 구분이 생길 때 요청 기록이 끝난 뒤 따로 지운다.
    """

    key = models.CharField("구분 키 해시", max_length=64, unique=True)
    history = models.JSONField("요청 시각", default=list)
    expires_at = models.DateTimeField("만료 시각", db_index=True)

    class Meta:
        verbose_name = "요청 제한 기록"
        verbose_name_plural = "요청 제한 기록"

    def __str__(self) -> str:
        return f"{self.key[:12]}… ({len(self.history)})"
