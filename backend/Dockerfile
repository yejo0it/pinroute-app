FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# psycopg2-binary는 wheel로 설치되므로 빌드 도구가 필요 없다.
# entrypoint에서 DB 준비 상태를 확인하기 위해 postgresql-client(pg_isready)만 추가한다.
# 여행 일정 PDF(trips/pdf_export.py)용 무료 글꼴(SIL OFL·IPA): 한국어(나눔고딕)와 일본어(IPA고딕).
# 패키지에 든 다른 글꼴은 쓰지 않으므로 같은 레이어에서 지워 이미지 용량을 줄인다.
# 기반 이미지가 나온 뒤 배포된 Debian 보안 수정판(glibc·OpenSSL 등)도 같은 레이어에서 반영한다(새 패키지는 설치하지 않음).
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && apt-get install -y --no-install-recommends postgresql-client fonts-nanum fonts-ipafont-gothic \
    && find /usr/share/fonts/truetype/nanum -type f ! -name NanumGothic.ttf ! -name NanumGothicBold.ttf -delete \
    && rm -f /usr/share/fonts/opentype/ipafont-gothic/ipagp.ttf \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
# 기반 이미지에 든 pip·setuptools(setuptools 안의 wheel·jaraco.context 포함)는 알려진 취약점이 있는 판이라
# 수정판 이상으로 먼저 올린다(실행 중에는 쓰지 않는 설치 도구이며, 하한만 두고 고정하지 않는다).
RUN pip install --no-cache-dir --upgrade "pip>=26.2" "setuptools>=84.1" \
    && pip install --no-cache-dir -r requirements.txt

COPY . .

# 실행 사용자: root가 아닌 app(uid 10001). 코드는 root 소유로 두어 실행 중에 고칠 수 없게 하고,
# 쓰기가 필요한 업로드·정적 파일·모델 캐시 폴더만 app 소유로 만든다(새 볼륨은 이 소유자를 그대로 이어받는다).
# 개발 Compose는 코드 바인드 마운트·기존 볼륨 권한 때문에 root로 실행한다(docker-compose.yml의 user).
RUN chmod +x /app/entrypoint.sh \
    && groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --home-dir /home/app --create-home --shell /usr/sbin/nologin app \
    && mkdir -p /app/media /app/private_media /app/staticfiles /home/app/.cache/huggingface \
    && chown -R app:app /app/media /app/private_media /app/staticfiles /home/app/.cache

USER app

EXPOSE 8000
ENTRYPOINT ["/app/entrypoint.sh"]
CMD ["python", "manage.py", "runserver", "0.0.0.0:8000"]
