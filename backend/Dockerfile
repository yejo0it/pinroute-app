FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# psycopg2-binary는 wheel로 설치되므로 빌드 도구가 필요 없다.
# entrypoint에서 DB 준비 상태를 확인하기 위해 postgresql-client(pg_isready)만 추가한다.
# 여행 일정 PDF(trips/pdf_export.py)용 무료 글꼴(SIL OFL·IPA): 한국어(나눔고딕)와 일본어(IPA고딕).
# 패키지에 든 다른 글꼴은 쓰지 않으므로 같은 레이어에서 지워 이미지 용량을 줄인다.
RUN apt-get update \
    && apt-get install -y --no-install-recommends postgresql-client fonts-nanum fonts-ipafont-gothic \
    && find /usr/share/fonts/truetype/nanum -type f ! -name NanumGothic.ttf ! -name NanumGothicBold.ttf -delete \
    && rm -f /usr/share/fonts/opentype/ipafont-gothic/ipagp.ttf \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

RUN chmod +x /app/entrypoint.sh

EXPOSE 8000
ENTRYPOINT ["/app/entrypoint.sh"]
CMD ["python", "manage.py", "runserver", "0.0.0.0:8000"]
