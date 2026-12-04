# homelab data console

홈랩 data VM의 Postgres · MySQL · RustFS(S3)를 한 화면에서 관리하는 콘솔.
Next.js 16 + FastAPI + Postgres. 자세한 구조와 개발 규칙, 다음 작업은 [CLAUDE.md](./CLAUDE.md).

## 빠른 시작 (data VM)

```bash
cp .env.example .env && chmod 600 .env      # 비밀번호와 BIND_IP 채우기
docker login ghcr.io                          # 패키지가 비공개면 (PAT, read:packages 권한)
docker compose pull && docker compose up -d
```

data VM 에는 `docker-compose.yml` 과 `.env` 만 있으면 된다. 데이터 폴더(`/srv/postgres`·`mysql`·`rustfs`·`volumes`·`backups`)는
compose 가 만들고, RustFS 폴더 소유자(UID 10001)는 한 번 돌고 끝나는 `init-dirs` 서비스가 맞춘다.

### 이미지와 업데이트

api·web·postgres 이미지는 GitHub Actions(`.github/workflows/docker.yml`)가 빌드해서 GHCR 에 올리고, **main 에 푸시될 때마다 릴리스를 자동으로 만든다**
(테스트 → 이미지 푸시 → git 태그 + GitHub Release). PR 은 테스트·빌드만 한다.
postgres 는 공식 `postgres:18` 에 pg_hba 생성 엔트리포인트를 넣은 이미지라, data VM 에는 `docker-compose.yml` 과 `.env` 만 있으면 된다.

| 이미지 태그 | 뜻 |
|---|---|
| `v<YYYYMMDD>-<빌드번호>` (예: `v20261204-42`) | 릴리스. 날짜는 한국 시간, 빌드번호는 워크플로 실행 번호(계속 증가). 같은 이름의 git 태그·Release 가 생긴다 |
| `latest`, `main` | 마지막 릴리스 |
| `sha-<커밋>` | 그 커밋으로 만든 이미지 |

```bash
# data VM: GitHub Releases 에서 버전을 고르고 .env 의 CONSOLE_TAG 를 바꾼 뒤
docker compose pull && docker compose up -d
```

되돌리기는 `CONSOLE_TAG` 를 이전 태그로 바꾸고 같은 명령. VM 에서 직접 빌드하려면 `docker compose up -d --build`
(로컬 빌드가 같은 이미지 이름을 덮으므로, 다시 받아 쓰려면 `docker compose pull`).

콘솔: `http://<WEB_BIND_IP>:3000` (리버스 프록시 + SSO 뒤에 두고 사용)

### 리버스 프록시 (nginx proxy manager)

- `.env`: `WEB_BIND_IP=<data VM IP>` (기본 `127.0.0.1` 은 VM 밖·프록시 컨테이너에서 닿지 않는다), HTTPS 로 받으면 `COOKIE_SECURE=true`
- Proxy Host: Forward `http` · `<data VM IP>` · `3000`. SSL 탭에서 인증서 + Force SSL
- Advanced 탭: 덤프·파일 업로드가 커서 `client_max_body_size 0;` `proxy_request_buffering off;` `proxy_read_timeout 3600s;`
- 3000 포트는 방화벽으로 프록시 주소만 허용

## 권한 최소화 (기존 배포 이전)

콘솔은 다음처럼 동작한다 (`fix/review-round1` 부터).

| 항목 | 새 동작 | 설정 |
|---|---|---|
| 콘솔 메타DB 접속 | 슈퍼유저가 아닌 전용 역할 `console_app`(console DB 소유자). api 가 기동할 때 슈퍼유저 연결로 역할을 만들고 비밀번호·속성을 맞추고, console DB 와 그 안의 테이블 소유권을 옮긴다 | `CONSOLE_DB_PASSWORD` (없으면 예전처럼 슈퍼유저 + 기동 경고) |
| api 컨테이너 마운트 | `/srv` 전체 대신 `/srv/volumes`, `/srv/backups` 만 읽기 전용 | `docker-compose.yml` |
| Postgres 슈퍼유저·`console_app` | api 컨테이너 고정 IP(`/32`)와 컨테이너 안에서만 접속. 다른 주소는 비밀번호가 맞아도 `reject` (앱 역할은 그대로) | `CONSOLE_API_IP`, 예외는 `PG_ADMIN_CIDR` |
| MySQL root | `root@'%'` 대신 `root@'<api 고정 IP>'` | `MYSQL_ROOT_HOST` (비우면 `CONSOLE_API_IP`, 처음 초기화할 때만 적용) |

compose 대역 전체(`/24`)가 아니라 api IP 하나만 허용하는 이유: 대역에는 브리지 게이트웨이(`.1`)와 Docker 포트 전달 프록시
주소가 들어 있어, 호스트를 거쳐 published 포트로 들어오는 연결(Docker Desktop 은 전부, Linux 는 docker-proxy·헤어핀 등)이
그 주소로 보여 허용됐다. api 고정 IP 는 `CONSOLE_NET_DYNAMIC`(다른 컨테이너 동적 할당 범위) 밖에 둔다.

pg_hba 는 데이터 폴더의 파일 대신 `deploy/postgres/entrypoint-hba.sh`(postgres 이미지에 들어 있음)가 기동할 때 만드는 파일(`hba_file`)을 쓴다.
api 는 기동할 때 남은 위험 설정을 로그에 `보안 점검:` 으로 경고한다 (바꾸지는 않음).

### 이전 절차 (data VM, 데이터는 그대로)

1. 백업: `docker compose exec postgres pg_dumpall -U "$PG_SUPERUSER" | gzip > ~/pg-before-upgrade.sql.gz`
2. `.env` 에 추가 (비밀번호는 영숫자만):
   ```bash
   CONSOLE_DB_USER=console_app
   CONSOLE_DB_PASSWORD=$(openssl rand -base64 32 | tr -d '/+=' | cut -c1-32)
   CONSOLE_NET_SUBNET=172.30.30.0/24     # 다른 docker 네트워크·내부망과 겹치지 않는 대역
   CONSOLE_NET_DYNAMIC=172.30.30.128/25  # 다른 컨테이너가 받는 동적 IP 범위 (CONSOLE_API_IP 와 겹치지 않게)
   CONSOLE_API_IP=172.30.30.10           # api 컨테이너 고정 IP. PG 슈퍼유저·MySQL root 는 여기서만
   ```
3. 새로 마운트할 폴더: `sudo mkdir -p /srv/volumes /srv/backups`
4. 네트워크 대역이 바뀌므로 컨테이너를 내렸다 올린다 (볼륨·데이터 폴더는 남는다):
   ```bash
   docker compose down && docker compose pull && docker compose up -d
   docker compose logs api | grep -E '소유권|보안 점검'
   ```
   첫 기동 로그에 `console DB 객체 소유권을 console_app 로 옮김: …` 이 보이면 메타DB 이전 완료.
5. MySQL root 를 api 고정 IP 로 (기존 데이터는 `root@'%'` 그대로이므로 한 번만. 대역 `'172.30.30.%'` 로 바꿔 둔 경우도 같은 방법):
   ```bash
   docker compose exec mysql mysql -uroot -p -e "RENAME USER 'root'@'%' TO 'root'@'172.30.30.10'"
   docker compose restart api   # '보안 점검' 경고가 사라졌는지 확인
   ```
   `root@localhost` 는 남으므로 `docker compose exec mysql mysql -uroot -p` 는 계속 된다.
6. 다른 VM 에서 슈퍼유저/root 로 접속하던 도구(pgAdmin 등)가 있으면 더는 접속되지 않는다.
   필요하면 SSH 터널(`ssh -L 5432:127.0.0.1:5432 data-vm`)을 쓰거나 `PG_ADMIN_CIDR` 에 그 주소를 넣는다.

되돌리기: `.env` 에서 `CONSOLE_DB_PASSWORD` 를 지우면 api 는 다시 슈퍼유저로 메타DB 에 접속한다 (console DB 소유자는
`console_app` 으로 남지만 슈퍼유저는 모든 객체에 접근 가능). MySQL 은 `RENAME USER 'root'@'172.30.30.10' TO 'root'@'%'`.

### 로컬 개발

호스트에서 실행하는 api 가 published 포트로 슈퍼유저 접속해야 하므로 `.env` 에 `PG_ADMIN_CIDR=0.0.0.0/0`,
`MYSQL_ROOT_HOST=%` (MySQL 데이터를 새로 만들 때) 를 둔다. 그 밖의 시간 제한은 `EXTERNAL_TIMEOUT`(화면 조회, 기본 5초),
`ADMIN_COMMAND_TIMEOUT`(DDL, 기본 60초), 콘솔 메타DB 는 `CONSOLE_DB_TIMEOUT`(접속, 기본 5초)·
`CONSOLE_DB_COMMAND_TIMEOUT`(쿼리, 기본 10초) — 메타DB 가 멈추면 이 안에 503.
