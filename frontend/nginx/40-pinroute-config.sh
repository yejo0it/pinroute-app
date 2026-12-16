#!/bin/sh
# 운영 nginx 시작 전 설정 만들기(nginx 공식 이미지가 /docker-entrypoint.d/의 스크립트를 시작할 때 실행한다).
#
# - NGINX_SERVER_NAMES (쉼표 구분, 기본 localhost,127.0.0.1): 받을 도메인. Django ALLOWED_HOSTS와 같은 형식
#   (".example.com"은 example.com과 하위 도메인). 모든 Host를 받는 "*"는 쓰지 않는다.
# - NGINX_TRUSTED_PROXIES (쉼표 구분, 기본 없음): HTTPS를 끝내는 앞단의 IP·CIDR. 이 주소에서 온 요청의
#   X-Forwarded-Proto·X-Forwarded-For만 믿는다.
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
    echo "$cidr" | grep -Eq '^([0-9]{1,3}\.){3}[0-9]{1,3}(/[0-9]{1,2})?$|^[0-9A-Fa-f:]+(/[0-9]{1,3})?$' \
        || fail "NGINX_TRUSTED_PROXIES에 IP·CIDR이 아닌 값이 있습니다: $cidr"
    case "$cidr" in
        0.0.0.0/0 | ::/0) fail "NGINX_TRUSTED_PROXIES에 모든 주소($cidr)를 넣을 수 없습니다." ;;
    esac
    echo "$cidr 1;" >> "$OUT/trusted_proxies.geo"
    echo "set_real_ip_from $cidr;" >> "$OUT/real_ip.conf"
done
if [ -s "$OUT/real_ip.conf" ]; then
    printf 'real_ip_header X-Forwarded-For;\nreal_ip_recursive on;\n' >> "$OUT/real_ip.conf"
fi

echo "[pinroute] server_name:$names / trusted proxies: ${NGINX_TRUSTED_PROXIES:-(없음)}"
