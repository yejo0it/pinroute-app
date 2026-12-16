<div align="center">

<img src="frontend/public/favicon.svg" width="72" alt="트립, 트립! 로고" />

# 트립, 트립!

Trip, Trip!

**핀만 찍으면, 경로는 알아서**

여행지·항공권·숙소를 한 번에 등록하고, 캘린더로 여행 일정을 한눈에 관리하는 여행 계획 서비스

</div>

## Overview

- **한 번에 끝내는 여행 등록**: 여러 도시, 항공편, 숙소를 3단계 위저드로 입력
- **한눈에 보는 일정**: 여행 기간을 색으로 구분한 대형 캘린더와 D-Day
- **떠나기 전 필요한 정보**: 여행지 날씨 예보와 현지 통화 환율을 홈에서 바로 확인
- **간편한 계정**: 이메일 가입(휴대폰 인증)과 카카오·네이버 로그인 지원

> AI가 날짜별 장소 묶음을 제안하고, 서버가 숙소·고정 일정을 고려해 방문 순서와 이동 경로를 계산합니다. 외부 교통 API의 설정·지원 지역·호출 한도에 따라 실제 이동 시간 제공 여부가 달라집니다.

## Tech Stack

| 구분 | 기술 |
| --- | --- |
| Frontend | React 18 · TypeScript · Vite · Tailwind CSS 4 · React Router |
| Backend | Python 3.11 · Django 5 · Django REST Framework (Token 인증) |
| Database | PostgreSQL 16 |
| Infra | Docker Compose |
| 외부 API | Google Places API (New) · Open-Meteo · ExchangeRate-API · 카카오/네이버 로그인 |

## Key Features

### 🏠 홈 대시보드
- **대형 캘린더**: 여행 기간을 날짜 띠와 제목 뱃지로 표시, 겹치는 여행도 구분
- **여행 색상**: 여행마다 파스텔 톤 8색 중 원하는 색 선택
- **요약 카드**: 날짜나 여행을 누르면 일정·경로·항공권·숙소 요약
- **위젯**: D-Day 카운트다운 · 여행지 날씨(현재 + 7일 예보) · 환율 · 체크리스트 진행률 · 여행 경로 타임라인

### 🧭 여행 생성 위저드
1. **여행지**: 여러 도시를 이동 순서대로 추가·삭제 (검색 목록에서 선택)
2. **일정**: 항공권(항공사 자동완성 · 편명 · 출국/귀국 일시) 또는 날짜만 등록
3. **숙소**: Google Places로 숙소 검색, 도시별 배정, 숙박 기간이 겹치지 않게 선택 (건너뛰기 가능)

### 🗺️ 여행 상세
- **일별 일정**: 항공편·숙소 카드를 바탕으로 장소를 추가하고 순서 변경, 장소·시간 수정
- **지도**: 하루 동선을 지도에서 확인
- **AI와 함께 만들기**: 대화로 일정 제안을 받아 미리 보고 적용 (Claude)
- **일행 초대**: 초대 링크로 일행과 함께 일정 편집

### 🎒 여행 체크리스트
- 해야 할 일(예약·연락·환전 등) · 필수 준비물 · 세면도구/화장품 · 의류 · 전자제품 · 상비약 · 기타로 나눈 체크리스트
- 분류마다 항목 직접 추가·삭제·체크, 완료 비율을 홈 위젯에 표시

### 🧳 내 여행
- 여행 중 · 다가오는 여행 · 지난 여행으로 나눈 목록

## Getting Started

**필요한 것**: [Docker Desktop](https://www.docker.com/products/docker-desktop/)

```bash
git clone https://github.com/yejo0it/pinroute-app.git
cd pinroute-app
cp .env.example .env          # 필요한 키만 채우기 (아래 표 참고)
docker compose up -d --build
```

| 서비스 | 주소 |
| --- | --- |
| 웹 | http://localhost:8002 |
| API | http://localhost:8003/api/v1/ |
| 관리자 | http://localhost:8003/admin/ |
| DB | `localhost:5433` (PostgreSQL) |

- 개발 포트는 이 PC(`127.0.0.1`)에만 열립니다. 같은 네트워크의 다른 기기에서는 접속할 수 없습니다.
- 브라우저는 **http://localhost:8002** 로 접속합니다. `http://127.0.0.1:8002`는 다른 출처(origin)로 취급되어 Google Maps 키의 HTTP 리퍼러 제한과 카카오·네이버 로그인 redirect URI(`localhost`로 등록)에 맞지 않고, 로그인 상태(localStorage)도 공유되지 않습니다.

**`.env` 주요 키** (비워 두어도 실행되며, 해당 기능만 비활성화됩니다)

| 키 | 용도 |
| --- | --- |
| `GOOGLE_PLACES_API_KEY` | 숙소 검색 |
| `ANTHROPIC_API_KEY` | 여행 상세 'AI와 함께 만들기' (Claude) |
| `NAVITIME_RAPIDAPI_KEY` | 여행 상세의 일본 대중교통 상세 경로 (NAVITIME Route, RapidAPI 무료 요금제 월 500건). 사용자가 구간을 펼칠 때 그 구간만 조회합니다. 비우면 Google 지도 대중교통 링크로 안내합니다. |
| `NAVITIME_MOCK` | 1이면 모의 경로를 보여주고 외부로 호출하지 않습니다. 개발 Compose 기본 1, 운영 Compose 기본 0 |
| `NAVITIME_MONTHLY_REQUESTS` · `NAVITIME_USER_DAILY_REQUESTS` · `NAVITIME_PER_MINUTE` | 실제 호출 상한(월 · 사용자별 하루 · 분당). 개발 20/20/50, 운영 450/20/50. 호출 수는 DB에서 셉니다 |
| `NAVITIME_ENABLED` | NAVITIME 기능 켜기. 개발 Compose 기본 1, 운영 Compose 기본 0(아래 이용규약 확인 전) |
| `NAVITIME_TRANSLATE_NAMES` | 역·노선 이름 한국어 변환. 기본 0(원문 표시) |
| `GOOGLE_ROUTES_API_KEY` | 'AI와 함께 만들기'의 실제 이동 시간 계산 (Google Routes API, 유료·서버 전용). 비우면 직선거리 기준으로 동작하며, 지원 지역은 동아시아(일본·한국·대만·홍콩·마카오·몽골)입니다(`ROUTES_COUNTRIES`). |
| `GOOGLE_MAPS_API_KEY` | 여행 상세 지도 (브라우저용 Maps JavaScript API 키, HTTP 리퍼러 제한 권장) |
| `KAKAO_REST_API_KEY` · `KAKAO_CLIENT_SECRET` | 카카오 로그인 |
| `NAVER_CLIENT_ID` · `NAVER_CLIENT_SECRET` | 네이버 로그인 |
| `DOMESTIC_TRAVEL_ENABLED` | 국내 여행(한국 도시 여행지) 지원. 개발 Compose 기본 `1`, 운영 Compose 기본 `0`(초기 출시는 해외 여행만). `0`이면 국내 도시가 여행지 목록·검색에 보이지 않고 국내 여행 생성 API(직접 등록·예약 정보)도 막힙니다. 해외 여행의 한국 출발·귀국 공항과 기존 여행 데이터는 그대로입니다. 프런트는 `/api/v1/travel-config/`로 같은 값을 받으므로 바꿀 때 백엔드만 다시 만들면 됩니다. |

**DB 마이그레이션 (필수)**

아래 실행 방법과 Compose 기본 설정은 개발 환경용입니다. 운영 배포 설정은 별도로 준비해야 합니다.

DB 테이블은 마이그레이션으로 만들어집니다. 마이그레이션이 적용되지 않으면 API가 오류를 돌려주니 꼭 확인하세요.

- 컨테이너를 처음 띄우거나 다시 시작하면 백엔드가 시작하면서 자동으로 적용합니다.
- **컨테이너가 켜져 있는 상태에서 새 코드를 받았다면(`git pull`) 직접 실행해야 합니다.**

```bash
docker compose exec backend python manage.py migrate
```

**여행 정보 검색 문서 수집 (선택)**

'AI와 함께 만들기'가 여행 준비 질문에 근거 문서(Wikivoyage)를 붙여 답하게 하려면 문서를 한 번 수집합니다. 처음 실행할 때 임베딩 모델(약 0.5GB)을 내려받고 몇 분 걸립니다. 수집하지 않아도 AI 대화는 근거 없이 그대로 동작합니다.

```bash
docker compose exec backend python manage.py ingest_guides
```

**로그 확인**

백엔드 로그는 모두 컨테이너 표준 출력으로 나가며 `docker compose logs`로 봅니다.

```bash
docker compose logs -f --tail 100 backend                       # 실시간 확인
docker compose logs --since 1h backend | grep -E "WARNING|ERROR"  # 최근 1시간 경고·오류
docker compose logs backend | grep '"event":"ai_request"'       # AI 요청 사용량(JSON 한 줄)
```

| 로그 | 형식 | 내용 |
| --- | --- | --- |
| 앱·Django | `시각 수준 로거: 메시지` | 앱 로그(`DJANGO_LOG_LEVEL`, 기본 `INFO`), 4xx 경고, 5xx 오류와 traceback |
| 요청 줄 | `[시각] "요청" 상태 크기` | 개발 서버(runserver)의 요청 기록. 정상 헬스체크(`/api/v1/health/`, 15초 간격, 서버 응답·DB 연결 확인)는 남기지 않음 |
| AI 사용량 | JSON 한 줄 | 'AI와 함께 만들기' 토큰·응답 시간(숫자만, `AI_USAGE_LOG_ENABLED`) |
| 번역하지 못한 역 이름 | 파일 | `backend/logs/untranslated_names.jsonl` (`python manage.py untranslated_names`) |

- 외부 라이브러리는 경고 이상만 남깁니다. 앱은 대화 내용·API 키·인증 토큰을 기록하지 않습니다.
- 앱·Django 로그와 요청 줄은 traceback까지 포함한 출력 전체에서 초대 링크 토큰, URL 쿼리의 인증 값, `Authorization` 값, API 키, `password`·`secret`·`api_key` 같은 키의 값, DB 제약 위반 메시지의 값, 이메일 주소를 `***`로 가립니다(`backend/config/log_masking.py`). 키·컬럼 이름과 예외 종류·파일·줄 번호는 남습니다.
- 휴대폰 인증번호는 로그에 남기지 않습니다(SMS 미연동 안내 한 줄만 남고, 개발 서버는 인증번호를 화면에 표시합니다).
- **가려지지 않는 출력**: 아래는 로그 설정을 거치지 않아 위의 가림이 적용되지 않습니다.
  - 개발용 메일 출력: `EMAIL_HOST`가 비어 있으면 이메일 변경 인증 메일 전문(받는 사람 이메일, 인증 링크 토큰 포함)이 백엔드 로그에 그대로 찍힙니다. 개발에서만 쓰고, 운영은 `EMAIL_HOST`가 없으면 메일을 보내지 않습니다(503).
  - 관리 명령(`python manage.py ...`)의 터미널 출력
- **운영 배포 시 주의**
  - 운영은 `docker-compose.prod.yml`로 실행합니다(아래 "운영 환경 실행"). `DJANGO_DEBUG`는 `0`으로 고정됩니다. `docker-compose.yml`의 기본값은 개발용 `1`이며, `DEBUG=1`이면 오류 화면에 요청 정보가 보이고 개발용 출력이 켜집니다.
  - 운영 백엔드는 gunicorn으로 실행하고 gunicorn 접근 로그는 끕니다. 요청 기록은 웹(nginx)이 쿼리 문자열 없이 남기고 초대 링크 토큰 경로를 `***`로 가립니다(`frontend/nginx.conf`).
- 컨테이너 로그는 서비스마다 10MB 파일 3개까지 보존합니다(`docker-compose.yml`의 `x-logging`). 바꾼 설정은 `docker compose up -d`로 컨테이너를 다시 만들어야 반영됩니다.

### 운영 환경 실행

운영은 개발용 `docker-compose.yml`과 별도인 `docker-compose.prod.yml` 하나로 실행합니다. Vite·Django 개발 서버와 코드 볼륨 마운트를 쓰지 않고, nginx(`web`)가 빌드한 프런트·프로필 사진·관리자 정적 파일을 서빙하며 `/api`·`/admin`을 gunicorn(`backend`)으로 넘깁니다. DB와 백엔드는 외부 포트를 열지 않습니다.

```bash
cp .env.example .env.prod      # [운영 필수] 항목을 운영용 값으로 채우기 (개발 값 복사 금지)
P="docker compose --env-file .env.prod -f docker-compose.prod.yml"

$P config --quiet                                              # 필수 값 확인(비어 있으면 여기서 멈춤)
$P build                                                       # 이미지 빌드(프런트 타입 검사 포함)
$P run --rm backend python manage.py migrate --noinput && $P up -d   # 마이그레이션이 실패하면 배포를 멈춘다
```

- 마이그레이션은 컨테이너 시작 때 자동으로 실행하지 않습니다(`AUTO_MIGRATE=0`). 마이그레이션 파일은 개발 환경에서 만들고 검증해 Git으로 관리합니다.
- 적용 전 확인: `$P run --rm backend python manage.py showmigrations` / 미적용 확인: `$P run --rm backend python manage.py migrate --check`
- 로그: `$P logs -f --tail 100 backend web`
- 개발 환경과 프로젝트 이름(`pinroute-prod`)·컨테이너·볼륨이 분리되어 있습니다. `$P down -v`는 운영 데이터까지 삭제하니 쓰지 마세요.
- **HTTPS·프록시**: HTTPS는 nginx 앞단(로드밸런서 등)에서 끝냅니다. 앞단의 IP·CIDR을 `NGINX_TRUSTED_PROXIES`에 넣어야 그 앞단이 보낸 `X-Forwarded-Proto`·`X-Forwarded-For`를 믿습니다. 그 밖의 요청이 보낸 헤더는 nginx가 실제 접속 정보로 덮어써서 위조할 수 없습니다. 운영 Compose는 HTTPS 리디렉트, Secure 쿠키, HSTS(기본 1시간)를 켭니다(`.env.example`의 `DJANGO_SECURE_*`).
- **Host 검사**: nginx는 `DJANGO_ALLOWED_HOSTS`에 있는 도메인만 받고 나머지 Host(IP 직접 접속 포함)는 응답 없이 끊습니다.
- **관리자 페이지**: `ADMIN_ALLOWED_CIDRS`에 넣은 IP·CIDR에서만 `/admin/`에 들어올 수 있고, 비어 있으면 모두 막습니다(403). 관리자 로그인 시도는 IP당 1분 10회로 제한됩니다.
- **요청 제한**: 로그인·인증·AI 등 요청 제한 횟수는 PostgreSQL(`accounts.RateLimitBucket`)에 기록되어 여러 gunicorn 워커가 함께 셉니다. 배포 때 `migrate`를 먼저 실행해야 합니다(테이블이 없으면 요청 제한이 걸린 API가 오류로 응답합니다). 사용자·IP는 `DJANGO_SECRET_KEY`에서 파생한 키로 HMAC 처리해 저장하므로, 비밀키를 바꾸면 기존 기록이 쓰이지 않아 요청 제한 횟수가 한 번 초기화됩니다(지난 기록은 만료 후 정리).
- **실행 사용자**: 백엔드는 일반 사용자(`app`, uid 10001)로 실행됩니다. 이 변경 전에 만든 운영 볼륨이 있다면 한 번 소유자를 맞춥니다.
  `$P run --rm -u 0 --no-deps --entrypoint chown backend -R app:app /app/media /app/private_media /app/staticfiles /home/app/.cache/huggingface`

## Notes

- **DB 데이터**는 `pgdata` 볼륨에 저장됩니다. `docker compose down -v`는 데이터까지 삭제하니 주의하세요.
- **`.env`를 바꾼 뒤**에는 `docker compose up -d --build`로 컨테이너를 다시 만들어야 반영됩니다.
- **Google Places API 키**: 개발 환경은 IP가 자주 바뀌므로 IP 제한 대신 **API 제한(Places API (New)만 허용)** 과 **일일 할당량 제한**으로 관리하세요.
- **에디터 타입 인식**: 앱은 컨테이너의 패키지로 실행됩니다. VS Code에서 타입을 인식하려면 호스트의 `frontend` 폴더에서 `npm install`을 한 번 실행하세요.
- **휴대폰 인증**: SMS 발송은 아직 연동되지 않았습니다. 개발 서버에서는 인증번호가 화면에 표시됩니다.

---

<details>
<summary>프로젝트 배경 (AI 과정)</summary>

### 과정 / 학습 목표

오픈소스 기반 AI 기술을 활용하여 **실제 배포 가능한 AI 데모 서비스를 1개 이상 완성**하는 것을 목표로 합니다.
이 저장소에는 과정을 진행하며 실습 코드, 프로젝트 진행 과정을 기록합니다.

**현재 위치**

* Claude Code, Codex 등 AI Coding Agent의 개념과 활용 사례를 알고 있는 단계
* Python/Django 기반 백엔드 개발 경험은 있지만, LLM 및 AI Agent 개발 경험은 부족한 상태

**개인 목표**

* Agent, Model, AI Platform 등을 활용한 **AI Agent의 전체 동작 흐름** 이해
* MCP, Prompt Engineering, RAG, Tool Calling 등 핵심 기술 학습
* 목적에 맞는 AI 스택과 오픈소스 도구를 선택하고 활용할 수 있는 역량 확보
* 실제 서비스 형태로 배포 가능한 AI 데모 프로젝트 1개 이상 완성
* 학습 과정과 시행착오를 GitHub에 꾸준히 기록하여 기술 포트폴리오 구축

### 관심 트랙

* 🥇 **추천 / 분류 (1순위)**: 사용자 데이터를 기반으로 개인화 추천 및 매칭 서비스를 구현하는 프로젝트에 가장 관심이 있습니다.
  백엔드 개발 경험을 살려 추천 로직과 AI 모델을 실제 서비스 형태로 연결하는 과정을 경험해 보고 싶습니다.
* 🥈 **문서 기반 RAG (2순위)**: RAG(Retrieval-Augmented Generation)를 활용한 문서 검색 및 질의응답 서비스에 관심이 있습니다.
  기업 문서, 사내 지식베이스, FAQ 등 실무에서 활용 가능한 서비스를 직접 구현하며 AI 서비스 아키텍처를 경험해 보고 싶습니다.

</details>

## NAVITIME(일본 대중교통 상세 경로) 운영 메모

- **호출 시점**: 여행 상세에서 사용자가 일본 구간을 펼칠 때 그 구간만 조회합니다. AI 일정 생성·재구성, 상세 화면 진입·새로고침, 일정 추가·수정·삭제·순서 변경 때는 호출하지 않습니다.
- **저장하지 않음(이용규약 제5조 제5항)**: 응답을 서버·브라우저·DB·로그에 캐시하거나 저장하지 않습니다. 펼친 동안만 화면에 두고, 접거나 화면을 떠나거나 출발지·도착지·출발 시각이 바뀌면 버립니다. 응답 API는 `Cache-Control: no-store`입니다. DB에는 호출 수(`NavitimeUsage`)와 동시 조회 잠금(`NavitimeLock`, 구간 키 해시·소유 토큰·만료 시각)만 남깁니다.
- **원문 표시(이용규약 제5조 제7항)**: 역·노선·운영사·출구 이름은 원문 그대로 보여줍니다. 한국어 변환 기능(`trips/station_names.py`, `trips/line_names.py`)은 남겨 두었지만 `NAVITIME_TRANSLATE_NAMES=0`으로 NAVITIME 응답에는 쓰지 않습니다.
- **출처 표기**: 상세 경로에 '경로 정보 제공: NAVITIME'과 실제 운행 정보와 다를 수 있다는 안내를 표시합니다. 이용규약은 권리 표시의 제거·변경만 금지하고(제5조 제3항) 표기 문구를 정하지 않아, **공식 출처 표기 형식은 NAVITIME에 별도 확인이 필요합니다.**
- **운영 기본 꺼짐**: 공개 웹서비스에서 현재 요금제(RapidAPI Basic)를 쓸 수 있는지와 제4조 제1항(출발지·목적지 중 하나는 자체 보유 지점 DB에서 검색한 지점) 조건을 확인할 때까지 운영 Compose의 `NAVITIME_ENABLED` 기본값은 0입니다.
- **호출 수 초기화 기준**: DB 월 카운터는 `TIME_ZONE`(Asia/Seoul)의 **달력 월**(`month:YYYY-MM`)로 1일 0시에 새로 셉니다. RapidAPI 무료 한도는 **구독 갱신일 기준**으로 초기화될 수 있으나 확인 전이라 기준은 바꾸지 않았습니다.
  - 확인 방법: RapidAPI 대시보드(Billing/Subscriptions)의 갱신일 또는 응답 헤더 `X-RateLimit-Requests-Reset`(초기화까지 남은 초).
  - 어긋날 때의 동작: 응답 헤더 `X-RateLimit-Requests-Remaining`이 예비분(`NAVITIME_RESERVE`, 20) 이하이면 DB 카운터와 관계없이 그 달 호출을 막습니다. 개발·운영이 같은 RapidAPI 키를 쓰면 한도를 함께 쓰므로(20 + 450 = 470 ≤ 500) 이 헤더 확인이 마지막 안전장치입니다.
- **동시 조회 잠금**: 같은 구간을 여러 worker가 동시에 조회하지 않도록 DB 고유 키 임대 잠금을 씁니다(원시 SQL 금지 정책 때문에 PostgreSQL Advisory Lock 대신). 만료 30초, 자기 토큰의 잠금만 풀고, 1시간 넘게 남은 만료 행은 정리합니다.

### 운영 전 체크리스트: 과거 Git 이력의 NAVITIME 응답 유래 데이터 (정리 보류)

현재 브랜치의 파일에서는 NAVITIME 응답에서 가져온 값을 모두 지우거나 가상 값으로 바꿨습니다. 다만 이미 원격에 올라간 **과거 커밋에는 남아 있습니다.** 이력 정리(filter-repo·rebase·강제 푸시)는 NAVITIME 측 확인 후 결정하며, 아래에는 위치만 적고 실제 값은 다시 적지 않습니다.

| 커밋 | 파일 | 남아 있는 종류 |
| --- | --- | --- |
| `dbf6ba1` (AI 일정 이동 시간 기반 순서) | `backend/trips/test_routes.py` (이후 `tests/test_routes.py`) | 경로 요약 1건(소요 시간·거리·환승 수·이동 수단) |
| `3c49bc9` (여행 상세 이동 구간 표시) | `backend/trips/test_legs.py` (이후 `tests/test_legs.py`) | 경로 1건(역·출구·행선지 이름, node_id, 좌표, 시각, 소요 시간, 거리, 요금, 노선색, 역 번호) |
| `3c49bc9` | `backend/trips/test_station_names.py` (이후 `tests/test_station_names.py`) | node_id 2건, 응답 좌표 |
| `3c49bc9` | `backend/data/station_name_overrides.json` | node_id 1건과 그 역 이름 |
| 이후 테스트 분리·수정 커밋(`22b2150` 등) | 위 테스트 파일 | 같은 데이터가 이어서 들어 있음 |

- `backend/logs/untranslated_names.jsonl`(응답의 역·노선 이름·node_id·좌표 기록)은 Git에 올린 적이 없습니다(`.gitignore`). 개발 PC의 파일은 삭제했고, 운영 서버는 `UNTRANSLATED_LOG_ENABLED` 기본값이 0이지만 서버에서 파일이 있는지 따로 확인해야 합니다.
- 결정할 것: NAVITIME 측 확인 결과에 따라 이력 재작성 여부, 재작성 시 협업자 재클론·포크·PR 캐시 처리.
