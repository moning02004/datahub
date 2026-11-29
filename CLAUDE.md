# CLAUDE.md — 홈랩 데이터 콘솔

홈랩 data VM의 **DB(Postgres·MySQL)와 오브젝트 스토리지(RustFS)를 한 화면에서 관리하는 웹 콘솔**.
클라우드 콘솔(NCP/AWS)처럼 "앱 등록" 한 번으로 DB + 유저 + 버킷 + 액세스 키를 만들고, 사용량을 보여준다.

- 사용자: 홈랩 운영자 1명(관리자). 내부망 전용, 리버스 프록시 + SSO 뒤에서만 노출.
- UI 문구는 **한국어**. 코드 주석도 한국어 OK.
- 디자인 원본(캔버스): https://claude.ai/artifact/8NyY6Cxv2ZbRZP6zAb5VTZ (개요 / 앱 등록 / 앱 상세 3개 화면)

## 아키텍처

```
브라우저 ──▶ web (Next.js, :3000, 127.0.0.1 바인딩)
                │  /api/* rewrite (next.config.ts)
                ▼
             api (FastAPI, :8000, 포트 미노출) ──┬─▶ postgres  (관리 대상 + 콘솔 메타DB "console")
                                                ├─▶ mysql     (관리 대상)
                                                ├─▶ rustfs    (S3 API, 관리 API)
                                                └─▶ /srv (ro) 디스크·디렉터리 사용량
```

- 모든 서비스는 루트 `docker-compose.yml` 하나로 data VM에서 실행된다.
- **콘솔 메타DB**: 관리 대상 Postgres 안의 `console` DB. 첫 기동 때 api가 자동 생성(`ensure_console_database`).
- 콘솔 DB는 "장부"다. 실제 상태의 원본은 각 서비스(Postgres/MySQL/RustFS)이고, 콘솔 DB에는 앱·계정·키의 **메타데이터만** 저장한다.

## 디렉터리

```
backend/
  app/
    main.py            FastAPI 앱, 라우터 등록, 기동 시 console DB 생성 + create_all
    config.py          환경변수 (pydantic-settings). 루트 .env 와 같은 키 사용
    db.py / models.py  SQLAlchemy 2 async. App, DbUser, AccessKey, AuditLog
    schemas.py         API 입출력 (frontend/lib/types.ts 와 1:1)
    deps.py            current_actor (SSO 헤더 X-Forwarded-User)
    audit.py           감사 로그 기록 헬퍼
    routers/           health, overview, apps, audit
    services/
      naming.py        이름 규칙·식별자 검증·비밀번호 생성  ← SQL 안전성의 핵심
      pg_admin.py      관리 대상 Postgres (asyncpg, 슈퍼유저)
      mysql_admin.py   관리 대상 MySQL (aiomysql, root)
      s3_admin.py      RustFS (boto3, 동기 → run_in_threadpool)
      fs.py            디스크/디렉터리 사용량
  tests/               pytest. 외부 서비스는 monkeypatch, 메타DB는 sqlite
frontend/
  app/                 App Router. / (개요), /apps/new, /apps/[name]
  components/          TopBar, NavLinks, ThemeToggle, DiskMeter, NewAppForm
  lib/                 api.ts (fetch 래퍼), types.ts, format.ts
  app/globals.css      디자인 토큰 (라이트 기본 + [data-theme=dark])
docker-compose.yml     postgres, mysql, rustfs, api, web
.env.example
```

## 명령어

```bash
# 의존 서비스만 로컬에서 띄우기
cp .env.example .env   # BIND_IP=127.0.0.1, DATA_ROOT_HOST=./.data 로 수정
mkdir -p .data/rustfs/{data,logs} && sudo chown -R 10001:10001 .data/rustfs
docker compose up -d postgres mysql rustfs

# backend
cd backend
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
set -a; . ../.env; set +a
export PG_HOST=127.0.0.1 MYSQL_HOST=127.0.0.1 S3_ENDPOINT=http://127.0.0.1:9000 PUBLIC_HOST=127.0.0.1 DATA_ROOT=../.data
export CONSOLE_DATABASE_URL="postgresql+asyncpg://$PG_SUPERUSER:$PG_SUPERPASS@127.0.0.1:5432/console"
uvicorn app.main:app --reload            # http://localhost:8000/docs
pytest -q                                 # 반드시 통과 상태 유지

# frontend
cd frontend
npm install
API_INTERNAL_URL=http://localhost:8000 npm run dev   # http://localhost:3000
npm run typecheck && npm run build

# 운영 (data VM)
docker compose up -d --build
```

## 규칙 (꼭 지킬 것)

**보안**
- SQL 식별자(DB/유저/버킷 이름)는 파라미터 바인딩이 안 되므로 **반드시 `services/naming.py`의 검증 함수를 거친다** (`validate_name`, `pg_ident`, `mysql_ident`, `mysql_host`). 사용자 입력을 f-string으로 SQL에 직접 넣지 않는다.
- 비밀번호는 `naming.new_password()`(영숫자만)로 생성한다. 사용자가 정한 비밀번호는 받지 않는다.
- **비밀번호·시크릿은 콘솔 DB에 저장하지 않는다.** 생성 직후 응답에 한 번만 담고 끝. 재발급만 가능.
- 상태를 바꾸는 모든 API는 `audit.record()`로 감사 로그를 남긴다 (성공·실패 둘 다).
- 관리자 자격(PG 슈퍼유저, MySQL root, RustFS 루트)은 api 컨테이너에만 있다. 프런트엔드로 절대 내려보내지 않는다.
- api 포트는 외부에 열지 않는다. 브라우저 → web → api 경로만.

**프로비저닝**
- 여러 리소스를 만드는 작업은 `routers/apps.py`의 `create_app`처럼 **undo 스택**을 쓴다: 리소스 하나 만들 때마다 정리 함수를 쌓고, 실패하면 역순 실행 후 실패를 감사 로그에 남긴다.
- Postgres `CREATE DATABASE`는 트랜잭션 안에서 실행할 수 없다 → 문장 단위로 실행.
- 앱 이름 → 리소스 이름: DB/유저 = 하이픈을 `_`로 (`my-app` → `my_app`), 버킷 = `<앱이름>-files`.
- 외부 서비스 호출에는 타임아웃을 건다 (현재 connect 3초).

**코드**
- 스키마를 바꾸면 `backend/app/schemas.py`와 `frontend/lib/types.ts`를 같이 바꾼다.
- boto3 등 동기 호출은 `run_in_threadpool`로 감싼다.
- 새 기능에는 테스트를 추가한다. 외부 서비스는 `tests/test_apps.py`처럼 monkeypatch로 가짜를 쓴다.
- 프런트 색상은 `globals.css`의 CSS 변수만 쓴다. 하드코딩 색 추가 금지 (예외: 삭제 버튼 `#DC2626`). 라이트/다크 둘 다에서 확인.
- 데이터 종류 색: 버킷/Postgres `--c-bucket`, DB/MySQL `--c-db`, 볼륨 `--c-vol`, 백업 `--c-backup`. 강조 `--accent`(버튼 배경), `--accent-ink`(글자·링크).
- 숫자·이름·키 같은 값은 `.mono`(IBM Plex Mono).
- Next.js 16: 동적 라우트 `params`는 Promise (`const { name } = await params`).

## 현재 상태

구현됨
- 개요: 디스크 사용량(블록 미터), DB/버킷/볼륨/백업 합계, 앱별 사용량, 서비스 상태, 최근 활동
- 앱 등록: 이름 검증, Postgres/MySQL DB+유저 생성, 버킷 생성(버저닝 옵션), 실패 시 롤백, 접속 정보 1회 표시
- 앱 상세: 사용량, DB 계정 목록, 액세스 키 목록 (조회만)
- 감사 로그 API, 라이트/다크 테마(localStorage + OS 설정)
- 테스트: 이름 규칙, 등록 성공/롤백/중복/검증 (17개)

스텁 / 미구현 (UI에서 disabled 로 표시됨)
- 버킷 액세스 키 발급 (`s3_admin.issue_bucket_key` → NotImplementedError, 등록 시 notes 로 안내)
- 공개 읽기 정책, 볼륨(NFS), DB 계정 추가/재발급/삭제, 키 회수, 앱 삭제, 백업, 접속 정보 내보내기
- 데이터베이스/버킷/액세스 키/감사 로그 전용 페이지
- 인증 (지금은 X-Forwarded-User 헤더를 그대로 믿음)

## 다음에 할 것 (우선순위 순)

1. **RustFS 액세스 키 발급/회수** — 가장 중요
   - 설치된 RustFS 버전의 관리 API를 먼저 확인한다 (MinIO 호환 admin API 여부, 유저/서비스 계정/정책 엔드포인트, 서명 방식). 추측으로 구현하지 말고 문서/실제 응답으로 확인.
   - `issue_bucket_key(bucket, name, permission)`: 버킷 전용 정책(rw / ro / wo, 경로 제한) + 키 생성 → (access_key_id, secret) 반환.
   - `revoke_key(access_key_id)`, 키 목록 조회. 앱 상세의 "키 발급" 폼/회수 버튼 연결.
   - 완료 기준: 발급한 키로 해당 버킷만 접근 가능, 다른 버킷은 AccessDenied (통합 테스트로 확인).

2. **Alembic 도입** — `db.init_db()`의 `create_all` 제거, 초기 마이그레이션 생성, api 기동 시 `alembic upgrade head`.

3. **인증/신뢰 경계**
   - 리버스 프록시가 넣는 공유 시크릿 헤더(예: `X-Console-Proxy-Secret`)를 api가 검증. 없으면 401.
   - web → api 호출에도 동일 시크릿 전달 (서버 컴포넌트 fetch + rewrite 경로 모두).
   - `current_actor`는 검증 통과 후에만 헤더 사용자명을 신뢰.

4. **DB 계정 관리** (앱 상세)
   - 읽기 전용 계정 추가: Postgres `GRANT CONNECT` + `USAGE ON SCHEMA public` + `SELECT ON ALL TABLES` + `ALTER DEFAULT PRIVILEGES ... GRANT SELECT` / MySQL `GRANT SELECT ON db.*`.
   - 비밀번호 재발급 (새 비밀번호 1회 표시), 계정 삭제. 모두 감사 로그.

5. **앱 삭제** — 앱 이름 재입력 확인 → 삭제 전 덤프 백업 → DB/유저/버킷(비우고 삭제)/키 정리 → 메타데이터 삭제. 부분 실패 시 남은 리소스를 결과에 명시.

6. **사용량 캐시 + 추세**
   - `bucket_usage`(전체 객체 나열)와 `dir_size`는 느리다. 백그라운드 작업(N분 주기)으로 계산해 `usage_snapshots` 테이블에 저장, API는 최신 스냅샷을 반환.
   - 앱 상세에 "7일간 +84 MB" 같은 증감 표시, 개요에 추세 그래프.

7. **백업**
   - 앱별 `pg_dump` / `mysqldump` → RustFS `backups` 버킷 (`<app>/<날짜>.sql.gz`), 보관 주기(예: 7일).
   - 스케줄 + "지금 백업" 버튼, 마지막 백업 시각/결과를 앱 목록과 상세에 표시, 실패는 개요에 빨간색으로.

8. **접속 정보 내보내기** — `.env` / k8s `Secret` YAML / docker compose `environment` 세 형식. 등록 결과 화면의 탭과 앱 상세 버튼에서 사용 (시크릿은 재발급 시에만 포함).

9. **나머지 페이지** — 데이터베이스(엔진별 DB 목록·크기, 콘솔 밖에서 만든 DB도 표시), 버킷, 액세스 키(전체), 감사 로그(필터·페이지네이션). NavLinks의 disabled 해제.

10. **버킷 공개 읽기** — 버킷 정책으로 익명 GetObject 허용 (정적 파일·CDN 오리진용). UI에 경고 표시.

11. **알림** — 디스크 사용률 80% 이상, 서비스 DOWN, 백업 실패 시 알림 (웹훅: 텔레그램/디스코드).

12. **볼륨(NFS)** — 나중에. api 컨테이너에 privileged를 주지 말 것. 호스트에 작은 에이전트(유닉스 소켓 또는 내부 포트 + 시크릿)를 두고 `/etc/exports` 수정·`exportfs -ra`·쿼터 설정을 위임.

## 주의할 점

- RustFS 컨테이너는 UID 10001로 실행 → 데이터 폴더 `chown -R 10001:10001`. RustFS 환경변수 이름(`RUSTFS_ACCESS_KEY` 등)은 사용 중인 버전 문서로 확인할 것 (compose에 TODO 표시).
- Postgres 18 공식 이미지는 볼륨을 `/var/lib/postgresql`에 마운트한다 (데이터는 `18/docker` 하위).
- MySQL 8.4는 `caching_sha2_password`가 기본. 오래된 클라이언트를 쓰는 앱은 접속 실패할 수 있음.
- MySQL 앱 유저는 `APP_HOST_PATTERN`(기본 `10.0.0.%`)에서만 접속 가능. Postgres는 `pg_hba.conf`/방화벽으로 제한.
- 개요 API는 호출할 때마다 모든 버킷을 나열한다 → 버킷이 커지면 6번(캐시) 전에 느려질 수 있음.
