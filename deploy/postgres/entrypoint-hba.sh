#!/bin/sh
# pg_hba.conf 를 환경변수로 만든 뒤 공식 엔트리포인트를 실행한다 (docker-compose.yml 의 postgres.entrypoint).
#
# - 관리자 역할(PG 슈퍼유저 POSTGRES_USER, 콘솔 메타DB 역할 CONSOLE_DB_USER)은 compose 네트워크(CONSOLE_NET_SUBNET)
#   와 컨테이너 안(127.0.0.1)에서만 접속할 수 있다. 내부망의 다른 VM 에서는 비밀번호가 맞아도 거부.
# - 앱 역할은 어디서든 scram-sha-256 (접속 대역 제한은 방화벽으로).
# 데이터 폴더 안의 pg_hba.conf 는 쓰지 않는다 (hba_file 로 이 파일을 지정) → 기존 배포도 재시작만으로 적용.
# 로컬 개발(Docker Desktop 등)에서 호스트의 api 가 슈퍼유저로 붙어야 하면 PG_ADMIN_CIDR=0.0.0.0/0.
set -eu
admin_cidr="${PG_ADMIN_CIDR:-${CONSOLE_NET_SUBNET:-172.30.30.0/24}}"
admins="${POSTGRES_USER:-postgres},${CONSOLE_DB_USER:-console_app}"
hba="${PG_HBA_FILE:-/etc/postgresql/pg_hba.conf}"
mkdir -p "$(dirname "$hba")"
cat > "$hba" <<HBA
# 자동 생성: deploy/postgres/entrypoint-hba.sh (직접 고치지 말 것)
# TYPE  DATABASE        USER            ADDRESS                 METHOD
local   all             all                                     trust
local   replication     all                                     trust
host    all             ${admins}       127.0.0.1/32            scram-sha-256
host    all             ${admins}       ${admin_cidr}           scram-sha-256
host    all             ${admins}       all                     reject
host    replication     all             all                     reject
host    all             all             all                     scram-sha-256
HBA
chmod 644 "$hba"
exec docker-entrypoint.sh "$@" -c hba_file="$hba"
