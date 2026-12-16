# SECURITY 환경 (보안 테스트용 격리 샌드박스)

운영 배포 전에 보안 점검(정적 점검, OWASP ZAP, ARTEX)을 하기 위한 환경입니다. 운영 Compose와 같은 이미지·설정으로 띄우되 외부 API 키 없이, 가상 데이터만 넣어 씁니다.

> **반드시 보안 테스트 전용 VM(VirtualBox + Ubuntu Server) 안에서 실행합니다.** 개발 PC의 Docker Desktop에서는 실행하지 않습니다. 개발 DB·Mailpit 등 호스트에 열린 포트에 스캐너가 닿을 수 있기 때문입니다.

## 운영 원칙

- 개발 PC(Windows)에서는 설정 검사와 정적 보안 검사까지만 합니다. ARTEX와 자동화 침투 테스트는 개발 PC에서 실행하지 않습니다.
- SECURITY 앱은 VM 안의 프로젝트 복제본에서 실행합니다. ARTEX는 VM 안에서 PinRoute와 별도 프로젝트(디렉터리·Compose)로 관리합니다.
- 기존 `.env`, `.env.prod`, 개발 DB, 운영 API 키를 VM에 전달하지 않습니다.
- VM에 호스트 공유 폴더·클립보드·드래그 앤 드롭을 연결하지 않습니다. 스캐너 컨테이너에 Docker 소켓이나 불필요한 권한(`privileged`, 호스트 네트워크)을 주지 않습니다.
- 실제 외부 서비스와 기존 DEV/PROD 환경에는 닿지 않게 막습니다(VM 방화벽에서 호스트·사설 대역 차단).
- ARTEX는 실행 전에 네트워크 격리와 도구 승인(ask·시간 초과 시 거부)이 실제로 동작하는지 먼저 검증합니다.

## 구성

| 파일 | 내용 |
| --- | --- |
| `docker-compose.security.yml` | 프로젝트 `pinroute-security`. db · backend(gunicorn, `DEBUG=0`) · web(운영 nginx + HTTPS) · mailpit · certgen(처음 한 번) |
| `.env.security.example` | 환경 변수 예시. 복사해서 `.env.security`를 만듭니다(Git에 올라가지 않음) |
| `security/nginx/tls.conf` | 운영 nginx 설정 앞에 자체 서명 인증서로 443번을 더합니다. 보안 헤더는 일부러 더하지 않습니다(운영과 같은 결과를 보기 위해) |
| `backend/trips/management/commands/seed_security_data.py` | 가상 계정·여행·업로드 검사용 파일을 만드는 관리 명령 |

### 격리 방식

| 네트워크 | 붙는 서비스 | 밖으로 나가는 길 |
| --- | --- | --- |
| `sec-app` (internal) | db, backend, mailpit, web | 없음. 외부 API·메일·모델 다운로드가 모두 실패합니다 |
| `sec-scan` | web | 스캐너(ZAP·ARTEX)가 앱에 닿는 유일한 길 |
| `sec-ops` | mailpit | 메일 화면을 VM의 `127.0.0.1:8025`에만 엽니다. 스캐너는 붙이지 않습니다 |
| `sec-setup` | certgen | 인증서를 만들 때만 씁니다(openssl 설치) |

- 백엔드는 운영과 같이 일반 사용자(app)로 실행되고, HTTPS·요청 제한 설정(`DJANGO_SECURE_*`, `DJANGO_NUM_PROXIES`)도 운영과 같습니다. web은 같은 컨테이너의 `tls.conf`(127.0.0.1)만 신뢰하는 앞단으로 둡니다(`NGINX_TRUSTED_PROXIES`). 관리자 페이지는 운영과 같이 기본 차단이며, 관리자 화면을 검사할 때만 `.env.security`의 `ADMIN_ALLOWED_CIDRS`에 검사 도구의 IP를 넣습니다.
- 포트는 VM 안의 `127.0.0.1`에만 열립니다: `https://localhost:8443`(앱), `http://localhost:8080`(운영 nginx 그대로), `http://localhost:8025`(Mailpit).
- 외부 API 키(Google·NAVITIME·Anthropic·카카오·네이버)는 `.env.security`에 무엇을 넣든 Compose에서 빈 값으로 고정됩니다. NAVITIME·Google Routes·예약 확인서 분석도 꺼져 있습니다.
- 메일은 내부 Mailpit에만 쌓입니다.
- 볼륨·컨테이너 이름이 개발(`pin-route`)·운영(`pinroute-prod`)과 달라 서로 섞이지 않습니다. 개발·운영 DB를 복사하지 않습니다.

## 실행 순서 (VM 안)

```bash
# 0. 환경 변수: 비밀번호·Secret Key는 새로 만든다(개발·운영 값 복사 금지)
cp .env.security.example .env.security
python3 -c "import secrets; print(secrets.token_urlsafe(50))"   # → DJANGO_SECRET_KEY
python3 -c "import secrets; print(secrets.token_urlsafe(24))"   # → POSTGRES_PASSWORD

alias sec='docker compose --env-file .env.security -f docker-compose.security.yml'

# 1. 준비(외부 연결이 필요한 단계: 이미지 빌드·인증서)
sec --profile setup run --rm certgen
sec build

# 2. 실행 → 마이그레이션 → 가상 데이터
sec up -d
sec exec backend python manage.py migrate --noinput
sec exec backend python manage.py seed_security_data
```

`seed_security_data`가 출력하는 값은 모두 가상 값입니다. `/app/private_media/security_fixtures/accounts.json`(private-media 볼륨, 웹에서 서빙하지 않음)에도 남습니다.

| 출력 | 용도 |
| --- | --- |
| 회원 A·B·C·관리자의 이메일·비밀번호·토큰 | A=여행 주인, B=다른 회원(다른 사람 데이터 접근 확인), C=A 여행의 일행, 관리자=staff+superuser |
| A·B 여행과 숙소·일정·경비·체크리스트 ID | 권한 점검(IDOR) 요청 대상 |
| A 여행 초대 토큰 | 초대 흐름 점검 |
| 업로드 검사용 파일 | 정상 PDF·사진, 확장자 위장 파일, 잘린 PDF, 크기 초과 파일 |

이 명령은 `PINROUTE_SECURITY_SANDBOX=1`(SECURITY Compose에만 있음)일 때만 실행됩니다. 가상 계정(`@security.example.test`)이 아닌 회원이 있는 DB에서도 멈춥니다.

## 초기화·정리

```bash
sec exec backend python manage.py seed_security_data --reset   # 가상 데이터만 다시 만들기
sec down -v                                                     # SECURITY 컨테이너·볼륨 모두 삭제
```

VM 스냅샷은 ① VM 설치 직후 ② 이미지·인증서 준비 후 ③ 가상 데이터 넣은 직후에 남기고, 스캔할 때마다 ③으로 되돌립니다. 리포트만 VM 밖으로 반출합니다(`security/reports/`는 Git에 올라가지 않음).

## 알려진 제한

- 여행 정보 검색(RAG) 모델은 내려받지 않습니다(`HF_HUB_OFFLINE=1`). 필요하면 준비 단계에서 모델 캐시를 `hf-cache` 볼륨에 넣어 둡니다.
- 지도·장소 사진·환율·날씨 등 외부 조회는 연결 실패로 동작하지 않습니다. 실패 처리가 안전한지도 점검 대상입니다.
- 자체 서명 인증서라 브라우저·스캐너에서 인증서 경고를 무시하도록 설정해야 합니다(30일 유효).

## 외부 통신 기록과 격리 원칙

- 2026-12-16 보안 헤더(CSP Report-Only) 검증은 개발 PC의 격리된 운영 구성 환경에서 가짜 키·가상 데이터로 했으며, 이때 브라우저가 외부로 요청을 보냈습니다: Google Maps JavaScript(가짜 키), 카카오 공유 SDK(`t1.kakaocdn.net`)와 공유 창 폼 전송(`sharer.kakao.com`, 가짜 키·가상 여행 정보). 실제 키·개인정보는 포함되지 않았습니다. 소셜 로그인 이동은 브라우저에서 요청을 막고 주소만 확인했습니다.
- VM 보안 검사에서는 브라우저를 포함한 모든 외부 통신을 네트워크 수준(VM 방화벽)에서 막고, 막혔는지를 먼저 검증합니다.
- 실제 외부 API 연동 검증(지도 타일·마커, 장소 사진, 카카오 공유 완료, 소셜 로그인 콜백 — CSP 차단 모드 전환 전 확인 항목)은 이 격리 환경과 분리해, 실제 운영 데이터·운영 API 키 없이 별도로 진행합니다.

## 의존성 취약점 판단 기록 (2026-12-16)

수정판이 없거나 메이저 업그레이드가 필요해 이번에 고치지 않은 항목입니다. 배포 직전과 VM 보안 검사 직전에 pip-audit·npm audit·Trivy를 다시 실행해 배포 차단 수준이 새로 생겼는지 확인합니다. 결과 파일은 `security/reports/dependency/`(Git 제외)에 있습니다.

| 항목 | 위치 | 판단 | 근거·완화 |
| --- | --- | --- | --- |
| react-router 6.30.6 (GHSA-wrjc-x8rr-h8h6, GHSA-337j-9hxr-rhxg, GHSA-7m2v-44vx-v55w, GHSA-x8j4-g9rr-8j87) | 브라우저 번들 | 추후(메이저 7 필요) | 로그인 후 돌아갈 경로는 URL이 아닌 앱 내부 상태(라우터 state·sessionStorage)에서만 오고 `safeReturnPath`가 다시 거른다. `<Link>` 대상은 모두 앱 상수다. `deserializeErrors`·`redirect()`는 데이터 라우터·SSR 전용이라 쓰지 않는다(BrowserRouter). ReDoS는 사용자 자신의 탭에만 영향 |
| vite 5.4.21, esbuild 0.21.5 | 개발 서버 | 추후(메이저 필요) | 운영 이미지에 없음. DEV 포트는 127.0.0.1에만 연다 |
| Debian 13 OS 패키지 HIGH 52건(util-linux, sqlite, perl, ncurses, systemd 등) | 백엔드 이미지 | 수정판 없음 | `apt-get upgrade`로 나온 수정은 반영한다. 로컬 권한·마운트 관련이 대부분이고 컨테이너는 일반 사용자(uid 10001)로 실행. sqlite는 쓰지 않음(PostgreSQL) |
| pip 안의 `vendor.txt`에 적힌 setuptools 70.3.0(CVE-2025-47273 등) | 백엔드 이미지 | 해당 없음 | pip가 내부에 넣은 `pkg_resources`의 출처 표시이며 취약한 `package_index` 코드는 들어 있지 않다. 최신 pip에도 같은 표시 |
| Node 20(지원 종료) | 프런트엔드 빌드 단계·DEV | 추후 | 운영 이미지(nginx)에는 포함되지 않음. Node 24 LTS 전환은 프런트엔드 메이저 업그레이드와 함께 결정 |

## VM에서 다시 검증할 항목

- `trips.tests.test_reservations.PdfSecurityTests.test_worker_is_killed_when_it_uses_too_much_cpu`: 개발 PC(Docker Desktop·WSL2)에서는 30초 시간 초과로 실패합니다. CPU 제한(SIGXCPU) 자체는 동작하지만, WSL의 코어 덤프 처리기(`/proc/sys/kernel/core_pattern` = `|/wsl-capture-crash …`)가 종료된 프로세스를 처리하는 데 약 30초가 걸립니다(코어 덤프를 끄면 1초 안에 종료). 테스트의 시간 제한은 바꾸지 않았으며, Ubuntu VM에서 통과하는지 확인합니다.

## 다음 단계 (각 단계 승인 후 진행)

1. ~~SECURITY 구성 파일 작성~~
2. 정적 점검(`check --deploy`, Bandit, Semgrep, pip-audit, npm audit, Trivy, gitleaks — Docker 이미지로 실행)
3. VM 구성(VirtualBox·Ubuntu Server 설치, nftables 방화벽, 스냅샷)
4. ZAP 스캔(baseline → 인증 full scan)
5. ARTEX(LLM 사업자·API 키·비용 한도·전송 데이터 범위 승인 후. 모든 도구 ask, 시간 초과 시 거부, 이미지 digest 고정, GitHub 차단)
6. 수정과 재검증
