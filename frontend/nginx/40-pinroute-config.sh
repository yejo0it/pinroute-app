#!/bin/sh
# 운영 nginx 시작 전 설정 만들기(nginx 공식 이미지가 /docker-entrypoint.d/의 스크립트를 시작할 때 실행한다).
#
# - NGINX_SERVER_NAMES (쉼표 구분, 기본 localhost,127.0.0.1): 받을 도메인. Django ALLOWED_HOSTS와 같은 형식
#   (".example.com"은 example.com과 하위 도메인). 모든 Host를 받는 "*"는 쓰지 않는다.
# - NGINX_TRUSTED_PROXIES (쉼표 구분, 기본 없음): HTTPS를 끝내는 앞단의 IP·CIDR. 이 주소에서 온 요청의
#   X-Forwarded-Proto·X-Forwarded-For만 믿는다.
# - ADMIN_ALLOWED_CIDRS (쉼표 구분, 기본 없음): Django 관리자(/admin/)에 들어올 수 있는 실제 접속 IP·CIDR.
#   비어 있으면 관리자 페이지를 모두 막는다(403).
# - NGINX_HSTS_SECONDS(기본 0 = 붙이지 않음)·NGINX_HSTS_INCLUDE_SUBDOMAINS·NGINX_HSTS_PRELOAD(1이면 켬): HTTPS 응답의
#   Strict-Transport-Security. 운영 Compose는 Django의 DJANGO_SECURE_HSTS_* 값을 그대로 넘긴다.
# 형식에 맞지 않는 값이 있으면 nginx를 시작하지 않는다(잘못된 설정으로 모든 헤더를 믿거나 모든 Host를 받지 않도록).
set -eu
# 값에 *가 있어도 파일 이름으로 펼치지 않는다(그대로 검사해 거부한다).
set -f

OUT=/etc/nginx/pinroute
mkdir -p "$OUT"

fail() {
    echo "[pinroute] $1" >&2
    exit 1
}

# IP·CIDR 형식을 확인하고, 모든 주소(0.0.0.0/0, ::/0)는 거부한다. 사용: check_cidr 변수이름 값
check_cidr() {
    echo "$2" | grep -Eq '^([0-9]{1,3}\.){3}[0-9]{1,3}(/[0-9]{1,2})?$|^[0-9A-Fa-f:]+(/[0-9]{1,3})?$' \
        || fail "$1에 IP·CIDR이 아닌 값이 있습니다: $2"
    case "$2" in
        0.0.0.0/0 | ::/0) fail "$1에 모든 주소($2)를 넣을 수 없습니다." ;;
    esac
}

names=""
for name in $(echo "${NGINX_SERVER_NAMES:-localhost,127.0.0.1}" | tr ',' ' '); do
    # 도메인(앞에 '.'이면 하위 도메인 포함)·IPv4·[IPv6]만 받는다. ';'·'*'·'~' 등은 nginx 설정을 바꿀 수 있어 거부한다.
    echo "$name" | grep -Eq '^\.?[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?$|^\[[0-9A-Fa-f:]+\]$' \
        || fail "NGINX_SERVER_NAMES에 쓸 수 없는 값이 있습니다: $name"
    names="$names $name"
done
[ -n "$names" ] || fail "NGINX_SERVER_NAMES가 비어 있습니다."
echo "server_name$names;" > "$OUT/server_names.conf"

: > "$OUT/trusted_proxies.geo"
: > "$OUT/real_ip.conf"
for cidr in $(echo "${NGINX_TRUSTED_PROXIES:-}" | tr ',' ' '); do
    check_cidr NGINX_TRUSTED_PROXIES "$cidr"
    echo "$cidr 1;" >> "$OUT/trusted_proxies.geo"
    echo "set_real_ip_from $cidr;" >> "$OUT/real_ip.conf"
done
if [ -s "$OUT/real_ip.conf" ]; then
    printf 'real_ip_header X-Forwarded-For;\nreal_ip_recursive on;\n' >> "$OUT/real_ip.conf"
fi

# 관리자 페이지 접근 목록. 목록 뒤에 항상 deny all을 두어, 비어 있으면 모두 막는다.
: > "$OUT/admin_access.conf"
for cidr in $(echo "${ADMIN_ALLOWED_CIDRS:-}" | tr ',' ' '); do
    check_cidr ADMIN_ALLOWED_CIDRS "$cidr"
    echo "allow $cidr;" >> "$OUT/admin_access.conf"
done
echo "deny all;" >> "$OUT/admin_access.conf"

# HSTS 값. nginx.conf의 map이 신뢰할 수 있는 HTTPS 요청($forwarded_proto = https)에만 이 값을 쓴다.
hsts_seconds="${NGINX_HSTS_SECONDS:-0}"
echo "$hsts_seconds" | grep -Eq '^[0-9]{1,9}$' || fail "NGINX_HSTS_SECONDS는 0 이상의 정수여야 합니다: $hsts_seconds"
: > "$OUT/hsts.map"
if [ "$hsts_seconds" -gt 0 ]; then
    hsts="max-age=$hsts_seconds"
    [ "${NGINX_HSTS_INCLUDE_SUBDOMAINS:-0}" = "1" ] && hsts="$hsts; includeSubDomains"
    [ "${NGINX_HSTS_PRELOAD:-0}" = "1" ] && hsts="$hsts; preload"
    echo "https \"$hsts\";" > "$OUT/hsts.map"
fi

echo "[pinroute] server_name:$names / trusted proxies: ${NGINX_TRUSTED_PROXIES:-(없음)} / admin: ${ADMIN_ALLOWED_CIDRS:-(차단)} / hsts: ${hsts:-(없음)}"
