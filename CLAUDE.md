- 한국어로만 설명하기.

# CLAUDE.md — 홈랩 데이터 콘솔

홈랩 data VM의 **DB(Postgres·MySQL)와 오브젝트 스토리지(RustFS)를 한 화면에서 관리하는 웹 콘솔**.
클라우드 콘솔(NCP/AWS)처럼 "앱 등록" 한 번으로 DB + 유저 + 버킷 + 액세스 키를 만들고, 사용량을 보여준다.

- 사용자: 홈랩 운영자(관리자 몇 명). 내부망 전용. 콘솔 자체 로그인 — 계정은 콘솔 DB `console_users`(설정 화면에서 추가·삭제·비밀번호 변경), 첫 계정만 `.env` `ADMIN_USERNAME`/`ADMIN_PASSWORD`.
- UI 문구는 **한국어**. 코드 주석도 한국어 OK.
- 디자인: 상용 클라우드 콘솔 느낌 (Pretendard, 카드·은은한 그림자, 라벤더 강조색). 설명 문구는 꼭 필요한 것만 (제목 아래 설명·표 아래 안내 남발 금지, 형식 안내는 잘못 입력했을 때만, 비교 설명은 `InfoTip` i 아이콘). 초기 캔버스(https://claude.ai/artifact/8NyY6Cxv2ZbRZP6zAb5VTZ)와는 달라졌다 — 지금 기준은 `globals.css`.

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
  `CONSOLE_DB_PASSWORD`가 있으면 비슈퍼유저 전용 역할 `console_app`(DB 소유자)로 접속하고, 기동 때 슈퍼유저 연결로 역할·소유권을 맞춘다 (`config.console_url`, README "권한 최소화").
- 콘솔 DB는 "장부"다. 실제 상태의 원본은 각 서비스(Postgres/MySQL/RustFS)이고, 콘솔 DB에는 앱·계정·키의 **메타데이터만** 저장한다.

## 디렉터리

```
backend/
  app/
    main.py            FastAPI 앱, 라우터 등록, 기동 시 console DB 생성 + alembic upgrade head
    config.py          환경변수 (pydantic-settings). 루트 .env 와 같은 키 사용
    db.py / models.py  SQLAlchemy 2 async. App, Database, DbUser, DbGrant, Bucket, AccessKey, AuditLog
    schemas.py         API 입출력 (frontend/lib/types.ts 와 1:1)
    auth.py            로그인 세션 토큰(HMAC 서명 쿠키, 비밀번호 지문 v 포함), 로그인 실패 제한
    deps.py            current_actor (세션 쿠키 → console_users 확인·지문 비교 → 관리자 이름, 아니면 401), enforce_role (역할별 변경 제한)
    audit.py           감사 로그 기록 헬퍼
    routers/           health, auth(로그인 불필요) / overview, apps, buckets, db_users, keys, catalog, audit, restore, ops(진행 단계), settings(설정 화면: 버저닝·주소·시스템 정보), users(콘솔 계정)
    services/
      naming.py        이름 규칙·식별자 검증·예약어·비밀번호 생성·SCRAM verifier  ← SQL 안전성의 핵심
      limits.py        외부 호출 시간 제한 (bounded/measure → 실패는 None "측정 불가")
      locks.py         프로비저닝 직렬화 (asyncio.Lock + pg_advisory_xact_lock)
      errors.py        ResourceExists (서버에 이미 있음 → 409)
      accounts.py      콘솔 계정: scrypt 해시, 첫 계정(.env)·ADMIN_PASSWORD_RESET 복구(2단계 인증도 끔), 세션 지문(session_version = 비밀번호 해시 + TOTP 비밀키)
      totp.py          2단계 인증: TOTP(RFC 6238, ±30초, 쓴 칸 재사용 금지) · 복구 코드(sha256, 한 번만) · QR(segno SVG)
      app_settings.py  화면에서 바꾸는 설정(settings 테이블). 주소는 메모리 캐시(get_session 이 30초마다 갱신) → config 의 s3_public_url·db_public_host·rustfs_console
      security.py      보안 점검 (기동 로그 + 설정 화면)
      progress.py      생성 작업 진행 단계 (X-Console-Op 헤더 → GET /ops/<id> 폴링, 감사 로그 detail.steps)
      ledger.py        commit_verified: 결과 불명 commit(시간 초과·연결 끊김) 재확인 / CommitUnknown
      pg_admin.py      관리 대상 Postgres (asyncpg, 슈퍼유저)
      mysql_admin.py   관리 대상 MySQL (aiomysql, root)
      s3_admin.py      RustFS: 버킷·정책·서명 URL(boto3) + 액세스 키(관리 API /rustfs/admin/v3, httpx). 동기 → run_in_threadpool
      dump_parse.py    덤프 문장 분리 렉서 / restore.py 덤프 복원 작업
      fs.py            디스크/디렉터리 사용량
  alembic/             콘솔 메타DB 마이그레이션 (0001 기준 스키마, 0002 다중 DB, 0003 설정, 0004 콘솔 계정, 0005 계정 이름·역할·최근 로그인, 0006 2단계 인증). alembic.ini
  tests/               pytest. 외부 서비스는 monkeypatch, 메타DB는 sqlite
frontend/
  app/login            로그인 (7:3 분할, 상단 바 없음)
  app/(console)/       로그인 필요한 화면. layout 이 api.me() 로 확인 + TopBar
                       / (개요), /apps/new, /apps/[name]?tab=overview|database|buckets|keys,
                       /databases, /buckets, /keys, /audit, /settings
  app/api/restore-upload, object-upload  큰 업로드 스트리밍 전달 (rewrite 대신, lib/stream-proxy.ts)
  components/          TopBar·NavLinks·UserMenu·ThemeToggle, Dialog, Select(드롭다운), InfoTip, SecretBlock, Icons,
                       RowMenu(⋮ 메뉴·copy·toast), DatabasesPanel, DbUsersPanel, BucketsPanel, KeysPanel, ObjectBrowser,
                       RestoreDialog(useRestoreJobs), NewAppForm, DiskMeter, OpProgress(useOpProgress·OpSteps)
  lib/                 api.ts (fetch 래퍼, 401 → /login), server-api.ts (서버 컴포넌트용: 로그인 쿠키 전달),
                       types.ts, format.ts
  app/globals.css      디자인 토큰 + 공용 클래스 (라이트 기본 + [data-theme=dark] + OS 설정)
docker-compose.yml     init-dirs(데이터 폴더 소유자), postgres, mysql, rustfs, api, web (api·web·postgres 는 GHCR 이미지·build 는 로컬 빌드용, 네트워크 대역 고정 CONSOLE_NET_SUBNET, api 고정 IP CONSOLE_API_IP)
deploy/postgres/       Dockerfile(postgres:18 + entrypoint-hba.sh), entrypoint-hba.sh: pg_hba 생성 (슈퍼유저·console_app 은 api 고정 IP 에서만)
                       → 스크립트를 고치면 이미지로 배포된다. VM 에 저장소 파일을 마운트하지 말 것
.env.example
.github/workflows/docker.yml  테스트 → api·web·postgres 이미지 빌드 → GHCR 푸시 → 릴리스 자동 생성 (main 푸시마다, PR 은 빌드만)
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
# 실제 PG 통합 테스트: TEST_PG_HOST=127.0.0.1 TEST_PG_PORT=25432 TEST_PG_USER=… TEST_PG_PASSWORD=… pytest -q tests/test_pg_integration.py
alembic revision -m "설명"                # 콘솔 DB 스키마를 바꿀 때 (api 기동 시 자동 upgrade head)

# frontend
cd frontend
npm install
API_INTERNAL_URL=http://localhost:8000 npm run dev   # http://localhost:3000
npm run typecheck && npm run build

# 운영 (data VM): GitHub Actions 가 GHCR 에 올린 이미지 사용 (.env 의 CONSOLE_IMAGE/CONSOLE_TAG)
docker compose pull && docker compose up -d
# 릴리스: main 푸시마다 자동 (테스트 → 이미지 v<YYYYMMDD>-<실행번호>·latest 푸시 → git 태그 + GitHub Release, .github/workflows/docker.yml)
```

## 규칙 (꼭 지킬 것)

**보안**

- SQL 식별자(DB/유저/버킷 이름)는 파라미터 바인딩이 안 되므로 **반드시 `services/naming.py`의 검증 함수를 거친다** (`validate_name`, `pg_ident`, `mysql_ident`, `mysql_host`). 사용자 입력을 f-string으로 SQL에 직접 넣지 않는다.
- 비밀번호는 `naming.new_password()`(영숫자만)로 생성한다. 사용자가 정한 비밀번호는 받지 않는다.
- Postgres 역할 비밀번호는 평문 대신 `naming.pg_scram_verifier()`로 넘긴다 (실패한 문장이 서버 로그에 평문으로 남는 문제, 재현됨).
- 새 앱 이름은 `naming.check_new_app_name()`(예약어: console, postgres, template0/1, 슈퍼유저명, mysql, sys, pg-·console-·xn-- 접두 …)을 거친다. 기존 앱에는 적용하지 않는다.
- 500 응답 `detail`에 내부 예외 원문(`{e}`)을 넣지 않는다. 원문은 감사 로그 `detail.error`에만.
- **비밀번호·시크릿은 콘솔 DB에 저장하지 않는다.** 생성 직후 응답에 한 번만 담고 끝. 재발급만 가능.
- 상태를 바꾸는 모든 API는 감사 로그를 남긴다 (성공·실패 둘 다). 장부 행을 바꾸는 성공 경로는 `audit.add()` 후 같은 트랜잭션으로 commit,
  그 밖은 `audit.record()` (예외를 던지지 않음 — 실패 경로의 원래 오류·한 번만 보여 줄 자격증명을 지키기 위해).
- 관리자 자격(PG 슈퍼유저, MySQL root, RustFS 루트)은 api 컨테이너에만 있다. 프런트엔드로 절대 내려보내지 않는다.
- api 포트는 외부에 열지 않는다. 브라우저 → web → api 경로만.
- health·auth 외 모든 라우터는 `main.py`에서 `Depends(current_actor)`로 로그인을 요구한다. 새 라우터도 `_protected` 목록에 넣는다.
- 서버 컴포넌트는 `@/lib/server-api`의 `api`를 쓴다 (쿠키 전달). 클라이언트 컴포넌트는 `@/lib/api`.
- 상태를 바꾸는 요청은 `X-Console-Request: 1` 헤더 필수 (CSRF, `main.RequireConsoleHeader`). 프런트 `lib/api.ts`·업로드 XHR·`stream-proxy`가 붙인다. 새 호출 경로도 붙일 것.
- 덤프 복원은 **소유자로 SET ROLE 할 수 없는** 임시 역할로 실행 (`GRANT owner TO temp WITH INHERIT TRUE, SET FALSE`). 소유자로 전환하면 덤프가 소유자 비밀번호·`search_path`를 바꿀 수 있다 (재현됨). 복원 뒤 객체는 소유자에게 REASSIGN, 계정 권한 재적용.
- MySQL 덤프의 DEFINER 는 문자열·주석을 걷어낸 코드에서 하나라도 남으면 거부 (`#`/`--` 주석 끼워 넣기 우회가 재현됨). 임시 유저가 `SET_ANY_DEFINER`를 가지므로 이 검사가 앱 간 권한 상승을 막는 핵심이다.
- api 기동 시 보안 정리: 콘솔·postgres·template1·관리자 DB 의 PUBLIC CONNECT 회수, 남은 복원용 임시 계정·업로드 임시 파일 삭제 (`main.startup_hardening`).
  남은 위험 설정(메타DB 슈퍼유저 접속, pg_hba 슈퍼유저 전체 허용, MySQL `root@'%'`)은 `보안 점검:` 경고만 (`main.security_warnings`).
- api 컨테이너에는 사용량 계산에 필요한 `/srv/volumes`, `/srv/backups`만 읽기 전용 마운트 (DB 원시 데이터 파일을 보지 않게).
- 컨테이너는 root 로 실행하지 않는다 (api uid 10010, web `node`).
- 앱 액세스 키 정책은 객체 단위 동작만 (`s3_admin._ACTIONS`). `s3:*`는 버킷 정책 변경·버킷 삭제까지 허용하므로 쓰지 않는다.

**프로비저닝**

- 여러 리소스를 만드는 작업은 `routers/apps.py`의 `create_app`처럼 **undo 스택**을 쓴다: 리소스 하나 만들 때마다 (이름, 정리 함수)를 쌓고, 실패하면 역순 실행 후 정리한 것(`rolled_back`)·남은 것(`leftover`)을 응답과 감사 로그에 남긴다.
- 리소스를 만드는 엔드포인트는 `locks.provisioning(session)` 안에서 장부 확인 → 생성 → commit 한다 (동시 등록 시 진 요청이 이긴 요청의 버킷을 지운 사례). 외부 리소스 정리는 rollback(잠금 해제) **전에**.
- 외부 리소스를 만든 뒤의 장부 commit 은 `ledger.commit_verified(session, saved, what)` 로 한다. COMMIT 이 시간 초과로 끊겨도 서버에선 커밋됐을 수 있다 (HDD 에서 WAL fsync 대기로 10초 초과, 실제로 겪음).
  결과 불명이면 원래 트랜잭션이 끝나기를(advisory 잠금) 기다려 장부를 다시 보고: 저장됨 → 성공(정리 안 함), 안 됨 → 평소처럼 정리, 확인 불가 → `CommitUnknown` → **지우지 말고** 503 + 남은 리소스로 알린다.
- 생성 엔드포인트는 `op = progress.begin(request)` 후 단계마다 `async with op.step("…")`, 서비스 함수 안은 `progress.step("…")`. 감사 로그에 `steps=op.summary()`. 단계 이름에 비밀번호·시크릿 금지.
  프런트는 `useOpProgress().run(opId => api.addX(..., opId))` + `<OpSteps>` (요청에 `x-console-op` 헤더).
- 만들기 전에 실제 서버에 같은 DB·역할·유저·버킷이 있는지 확인하고 있으면 `ResourceExists` → 409. **내가 만들지 않은 리소스는 undo 에 넣지 않는다** (RustFS 는 이미 있는 내 버킷의 CreateBucket 을 성공 처리한다).
- 서비스 함수가 리소스 여러 개를 만들면 (`create_app_db`) 함수 안에서 방금 만든 것을 정리하고 다시 던진다.
- Postgres `CREATE DATABASE`는 트랜잭션 안에서 실행할 수 없다 → 문장 단위로 실행.
- 앱 이름 → 리소스 이름: 기본 DB/소유자 계정 = 하이픈을 `_`로 (`my-app` → `my_app`), 추가 DB = `<db>_<용도>`, 추가 계정 = `<db>_<용도>`, 버킷 = `<앱이름>-<용도>` (기본 비공개 `-files`, 공개 `-public`). 앱당 버킷 여러 개 (`buckets` 테이블).
- 외부 서비스 호출에는 타임아웃을 건다. 화면 조회(크기·사용량·상태)는 `limits.measure()`로 `EXTERNAL_TIMEOUT`(5초) 안에 끝나지 않으면 None("측정 불가", 프런트 `measured()`), 여러 조회는 `asyncio.gather`로 병렬.
  여러 버킷 측정은 `measure(..., deadline=)`로 마감 하나를 공유한다. 메타DB 는 `CONSOLE_DB_TIMEOUT`/`CONSOLE_DB_COMMAND_TIMEOUT`, 처리 안 된 시간 초과·접속 실패는 503 (`main.meta_db_unavailable`).
  관리 작업: PG `command_timeout`, MySQL `@_limited`(`ADMIN_COMMAND_TIMEOUT` 60초, 정리 블록 문장도 `wait_for`), RustFS 조회는 `s3_admin.quick_client()`. aiomysql `connect_timeout`은 TCP 연결에만 걸린다(핸드셰이크 제외) → `wait_for`로 감싼다.

**코드**

- 스키마를 바꾸면 `backend/app/schemas.py`와 `frontend/lib/types.ts`를 같이 바꾼다.
- 콘솔 DB 모델(`models.py`)을 바꾸면 **Alembic 마이그레이션을 추가**한다 (`create_all` 쓰지 않음). `tests/test_migrations.py`가 모델과 마이그레이션 결과의 컬럼을 비교한다.
- commit 이 실패하면 세션이 rollback 대기 상태가 되어 ORM 속성 접근부터 `PendingRollbackError` 다. rollback·`audit.record` 실패 뒤엔 객체가 만료된다 → except·record 뒤에서 쓸 값(`app.name`, 엔진, 응답·접속 정보)은 **try 전에** 지역 변수로 꺼내 둔다. 외부 리소스 정리도 rollback 전에. `tests/test_pg_integration.py`(실제 PG, `TEST_PG_HOST`)가 이 경로를 확인한다.
- boto3 등 동기 호출은 `run_in_threadpool`로 감싼다.
- 새 기능에는 테스트를 추가한다. 외부 서비스는 `tests/test_apps.py`처럼 monkeypatch로 가짜를 쓴다.
- 프런트 색상은 `globals.css`의 CSS 변수만 쓴다. 하드코딩 색 추가 금지 (위험 버튼은 `--danger-solid`). 라이트/다크 둘 다에서 확인. 다크 값은 `[data-theme="dark"]`와 OS 설정용 `@media` 블록 두 곳에 같이 고친다.
- 데이터 종류 색: 버킷/Postgres `--c-bucket`, DB/MySQL `--c-db`, 볼륨 `--c-vol`, 백업 `--c-backup`. 강조 `--accent`(버튼 배경), `--accent-ink`(글자·링크), `--accent-soft`(옅은 배경).
- 공용 클래스(`.card`, `.btn-*`, `.badge-*`, `.choice`, `.field`, `.stat`, `.tabs`, `.notice-*`, `dialog.dialog`)를 먼저 쓴다. 글꼴은 Pretendard, `.mono`는 키·DB 이름·URL 같은 식별자에만 (숫자는 `.num` = tabular-nums).
- 드롭다운은 네이티브 `<select>` 대신 `components/Select.tsx`(listbox, 열린 <dialog> 안이면 그 안에 띄움). `<select>` 새로 쓰지 않는다.
- 확인·입력이 필요한 작업은 `Dialog`(네이티브 <dialog>)로 띄운다. `window.confirm/alert` 쓰지 않는다. 비밀번호·시크릿은 `SecretBlock`으로 한 번만 보여준다.
- 표의 행 작업은 `RowMenu`(⋮ 메뉴, `td.actions` 열)로 모은다. 버튼을 행에 늘어놓지 않는다. 서버 컴포넌트에서는 `href`·`copy` 항목만 넘길 수 있다.
- 목록 표의 열 순서: 앱 › 이름 › 식별 정보(엔진·공개 범위·키 ID·권한) › 부수 정보(크기·파일 수·날짜) › ⋮
- 미구현 기능은 비활성 버튼으로 두지 말고 화면에서 뺀다 (비활성 버튼은 "왜 안 되지?"라는 혼란만 준다).
- 테마는 스크립트 없이: 사용자가 고른 값은 `theme` 쿠키 → 루트 layout 이 `<html data-theme>`에 넣고, 고르기 전에는 CSS가 OS 설정을 따른다 (React 19 는 컴포넌트 안 <script> 를 경고함).
- Next.js 16: 동적 라우트 `params`는 Promise (`const { name } = await params`).

## 현재 상태

구현됨

- 로그인: 7:3 분할 로그인 화면, HttpOnly 세션 쿠키(12시간), 5분에 5회 실패 시 잠금, 로그아웃. 감사 로그 `auth.login`
- 콘솔 계정 (설정 > 계정, 표: 계정·이름·최근 로그인·역할 드롭다운·⋮ 비밀번호 변경/이름 변경/삭제): 역할 owner(최고관리자: 계정·설정까지)·admin(중간관리자: 리소스)·viewer(보기 전용).
  `main._protected = Depends(enforce_role)`: viewer 는 모든 변경 403, admin 은 /users·/settings 변경과 `POST /apps/{name}/credentials` 403 (/users/me/* 는 자기 것이라 허용). 마지막 owner 는 역할 낮추기·삭제 불가. 복구(ADMIN_PASSWORD_RESET)는 owner 로 되돌린다.
  추가(아이디 규칙, 'me' 금지, 비밀번호 12자+), 삭제(나 제외), 내 비밀번호(현재 비밀번호 확인, 다른 세션 끊김·지금 세션은 새 쿠키), 다른 계정 비밀번호 재설정(owner, 그 계정 세션 끊김). 상단 오른쪽은 이름(없으면 아이디). 감사 로그 `user.create`·`user.delete`·`user.password`·`user.role`·`user.name`.
  화면은 역할에 따라 버튼을 숨기지 않는다(계정 카드만 예외) → viewer 가 누르면 403 안내
- 2단계 인증 (TOTP, 계정마다 선택): 설정 > 계정 ⋮ "2단계 인증 켜기"(QR·비밀키 → 인증 앱 코드 + 현재 비밀번호 → 복구 코드 10개 한 번만), 끄기·복구 코드 다시 만들기(현재 비밀번호), 최고관리자는 다른 계정 "2단계 인증 초기화". 보기 전용도 내 비밀번호·2단계 인증은 바꿀 수 있다(`deps._SELF_SECURITY`).
  로그인: 비밀번호가 맞고 2단계가 켜져 있으면 세션 대신 `ticket`(5분, 서명에 "mfa:" 구분) → `POST /auth/login/mfa`(인증 앱 코드 또는 복구 코드, 실패는 로그인 실패 제한에 같이 셈). 켜고 끄면 그 계정의 다른 세션은 끊김.
  비밀키는 콘솔 DB 에 저장(코드 검증에 원문 필요). 보안 점검이 2단계 인증 없는 최고관리자를 알린다. 감사 로그 `user.totp`·`user.recovery_codes`·`auth.login`(detail.mfa)
  첫 로그인 때 계정이 없으면 `.env` 값으로 첫 계정 생성 → 그 뒤 `ADMIN_PASSWORD` 는 안 쓰임. 잊으면 `ADMIN_PASSWORD_RESET=true` 로 배포(보안 점검이 끄라고 경고)
- 주소 (설정 > 주소): S3 API(fs-api, `S3_PUBLIC_ENDPOINT` 대신)·RustFS 콘솔(fs, 버킷 목록에 링크)·DB 호스트(`PUBLIC_HOST` 대신)·DB 포트(Postgres·MySQL, TCP 프록시로 다른 포트를 열었을 때). 빈 칸 = .env. 저장 즉시 새 접속 정보·서명 URL·공개 URL 에 적용, 이미 만든 앱 설정은 그대로. 감사 로그 `settings.addresses`
- 개요: DB/버킷/볼륨/백업 합계, 앱 목록, 서비스 상태, 최근 활동 (디스크 막대는 설정 화면, 개요는 80% 이상일 때 경고만)
- 앱 등록: 이름 검증, Postgres/MySQL DB+소유자 계정, 비공개/공개 버킷, 앱 전용 액세스 키, 실패 시 롤백, 접속 정보 1회 표시. 만드는 과정은 모달(`OpSteps compact`: 큰 단계 + 진행 중…/완료/실패) → "접속 정보 보기"
- 접속 정보 다시 만들기 (앱 상세 머리, **최고관리자만** — 버튼도 owner 에게만 보임, `POST /apps/{name}/credentials`, `RegenerateCredentialsButton`): 등록 직후와 같은 형식의 접속 정보를 새로 만든다.
  순서: 새 앱 키(`<앱>-app`) 발급 → 소유자 계정 비밀번호 변경(여기까지 실패하면 새 키 회수, 이전 값 그대로) → 이전 `<앱>-app` 키 회수 → 장부 교체. 이전 비밀번호·키는 바로 끊긴다.
  비밀번호가 바뀐 뒤의 실패(이전 키 회수·장부)는 새 접속 정보를 응답에 담고 notes 로 알린다. 다른 계정·직접 발급한 키는 그대로. 감사 로그 `app.credentials`. RustFS 1.0.7 에서 같은 이름 키 동시 발급·이전 키 InvalidAccessKeyId 확인
- Alembic: 기동 시 `alembic upgrade head`. 0001 은 없는 테이블만 만들어서 Alembic 도입 전 DB 도 그대로 올라간다 (실제 PG 콘솔 DB로 확인)
- 앱 상세 (탭): 개요(사용량·리소스) / 데이터베이스(DB 목록 + 계정) / 버킷 / 액세스 키
- 데이터베이스: 앱당 여러 개. **엔진은 앱을 만들 때 정한 것 하나** (DB 추가 때 고르지 않음). 소유자 계정이 모든 앱 DB 소유.
  DB 행 ⋮ 메뉴: 덤프 가져오기(대상 DB 선택), 이름 복사, 접속 주소 복사
- DB 계정: 로그인 하나 + **DB별 권한**(`db_grants`: owner / readonly / full). 추가 시 DB마다 없음·읽기 전용·전체 선택, ⋮ "권한 변경"으로 DB 단위 GRANT/REVOKE.
  비밀번호 재발급(소유자 포함, 권한 있는 DB 접속 정보만), 삭제(소유자 제외). 실제 PG·MySQL로 확인
  - PG 읽기 전용 = public 스키마 SELECT + 기본 권한(앞으로 만들 테이블), 전체 = 읽기·쓰기·CREATE + 기본 권한 ALL. 회수 시 그 DB 객체는 소유자에게 REASSIGN
  - **PG 권한 회수에 `DROP OWNED` 쓰지 말 것**: 공유 객체인 다른 DB의 CONNECT 권한까지 지운다 (실제로 겪음). `DROP OWNED`는 계정 삭제(`pg_admin.purge`) 때만
- 액세스 키: RustFS 1.0.7 관리 API의 서비스 계정 + 인라인 정책. rw/ro/wo, 앱 버킷 중 선택. 회수. 실제 RustFS로 완료 기준 확인
  (자기 버킷만 읽기·쓰기, 다른 버킷·버킷 정책 변경은 AccessDenied, 회수 후 InvalidAccessKeyId)
- 버킷: 앱당 여러 개, 비공개/공개 읽기(익명 `GetObject`만 허용하는 버킷 정책). 등록 시 선택 + 앱 상세에서 추가.
  **공개 범위는 만들 때만 정하고 바꿀 수 없다** (비공개 파일이 실수로 공개되거나 공개 주소가 한꺼번에 깨지는 것 방지 → 변경 API 없음)
  - 비공개 객체 임시 공개 링크 = 서명 URL (최대 7일, `S3_PUBLIC_ENDPOINT` 호스트로 서명, 발급은 감사 로그 `bucket.presign`)
  - 예전 `apps.bucket` 컬럼은 마이그레이션 0002 가 `buckets` 로 옮기고 삭제
  - **버저닝**: 만들 때(비공개·공개 모두) 또는 버킷 ⋮ "버저닝 켜기"로 켠다. 켜진 버킷의 보관 규칙은 설정 화면에서만 다룬다(버킷마다 정하는 값이 아니라서 버킷 ⋮ 메뉴는 없음, 같은 값으로 다시 저장 = 전체 다시 적용. PUT …/versioning 은 켜진 버킷이면 다시 적용, 감사 로그 `reapply`). **끌 수 없다**(S3 와 같음, 끄는 API 없음).
    보관 일수는 **설정 화면(`/settings`)** 에서 바꾼다 (콘솔 DB `settings` 테이블, 마이그레이션 0003, `services/app_settings.py`, 재시작 불필요). 저장한 값이 없으면 `.env` `BUCKET_VERSION_DAYS`(30).
    저장하면 콘솔의 버저닝 버킷 전부에 규칙을 다시 넣는다 (진행 단계 표시, 감사 로그 `settings.update`·`bucket.version_rules`, 일부 실패해도 설정은 저장·실패 버킷 표시).
    켤 때 수명 주기 규칙 `console-old-versions`(이전 버전을 보관 일수 뒤 삭제, 남은 삭제 표시 정리)를 넣는다 — 수명 주기 설정은 통째로 바뀌므로 다른 규칙을 두지 않는다.
    RustFS 1.0.7 에서 확인: 버전 목록·이전 버전 읽기·복사로 되돌리기·삭제 표시 지우기(되살리기)·버전 영구 삭제, 공개 버킷이어도 `?versionId=` 익명 요청은 403 (이전 버전·지운 파일은 공개 안 됨).
    규칙 저장까지만 확인, **실제 만료 동작은 날짜가 지나야 해서 미확인**
  - 버킷 크기(`bytes`)는 이전 버전 포함 디스크 사용량, 파일 수(`objects`)는 지금 보이는 파일 (`bucket_usage` 가 ListObjectVersions 로 나열)
- 파일 탐색 (`/apps/[name]/buckets/[bucket]?prefix=`): 폴더 이동, 찾기, 다음 페이지, 이미지 미리보기, 열기·내려받기(2분짜리 서명 URL, 감사 로그 `bucket.download`),
  업로드(여러 개·끌어놓기·같은 이름이면 덮어쓰기 확인), 삭제. 버저닝 버킷: 파일 ⋮ "이전 버전"(`VersionsDialog`: 열기·내려받기·이 버전으로 되돌리기·영구 삭제),
  "지운 파일" 보기(이 폴더에서 최신이 삭제 표시인 파일 → 되살리기). 감사 로그 `object.restore_version`·`object.undelete`·`object.delete_version`·`bucket.versioning`. 업로드는 `app/api/object-upload` → api 임시 파일 → boto3 `upload_file`(큰 파일 분할 업로드)
  (브라우저 → RustFS 직접 업로드는 CORS 설정이 필요하고 아직 확인 안 함)
- 덤프 가져오기 (앱 상세 > 데이터베이스, 대화상자): `.sql`/`.sql.gz` 업로드 → 백그라운드 작업 → 진행률 폴링. 추가 / 비우고 교체
  - `services/dump_parse.py`: psql/mysql 클라이언트 없이 자체 렉서로 문장 분리 (메타 명령 `\!` 등은 거부). OWNER/GRANT 건너뜀, MySQL DEFINER → 앱 유저
  - `services/restore.py`: 앱 DB에만 권한 있는 **임시 계정**으로 실행 (PG: 소유자 역할 멤버 + `SET ROLE`, MySQL: DB 권한 + `SET_ANY_DEFINER`), 끝나면 삭제
  - PG 추가 = 한 트랜잭션, PG 교체 = 임시 DB 복원 후 이름 바꿔 끼우기. MySQL 교체 = 임시 DB 검증 후 실제 DB 비우고 재적용
  - 업로드는 `frontend/app/api/restore-upload/route.ts`가 스트리밍 전달 (rewrite 프록시는 본문을 메모리에 쌓고 10MB에서 자름)
  - 작업 상태는 api 메모리에만 (재시작 시 사라짐, 결과는 감사 로그 `db.restore`)
- 목록 페이지: 데이터베이스·버킷(콘솔이 만든 것만, 콘솔 밖 DB·버킷은 설정 > 시스템 정보에 개수·크기·이름), 액세스 키, 감사 로그(종류 필터·실패만·검색·페이지)
- 라이트/다크 테마(쿠키 + OS 설정)
- 앱 삭제 (앱 상세 머리 "앱 삭제" → 확인 대화상자, `DELETE /apps/{name}`, `DeleteAppButton`): 지울 리소스와 크기를 보여 주고 "데이터·파일(이전 버전 포함)이 함께 삭제되고 복구할 수 없다" 경고 → "예, 삭제".
  순서: 키 회수(비우는 동안 앱이 못 올리게) → 버킷 비우고 삭제(`s3_admin.empty_and_delete_bucket`: 모든 버전·삭제 표시·올리다 만 업로드) → DB 삭제(`WITH (FORCE)`) → DB 계정 삭제(소유자 마지막) → 장부.
  하나가 실패해도 나머지는 계속, 지운 것만 장부에서 빼고 하나라도 남으면 앱은 남긴다 → "남은 것 다시 삭제"(각 삭제는 이미 없으면 성공). 감사 로그 `app.delete`(deleted·failed·errors·steps). 실제 PG·MySQL·RustFS 로 확인. 삭제 전 백업은 아직 없음(7번)
- 설정 화면(`/settings`): 버저닝 보관 기간(저장, 재시작 불필요) + 보안 점검(`services/security.py`, 기동 로그와 같은 항목 + SESSION_SECRET 비었음·관리자 비밀번호 12자 미만, HTTPS 인데 COOKIE_SECURE=false 는 브라우저에서) + 시스템 정보(배포 버전 `APP_VERSION`=CI 릴리스 태그, 앱에 내려주는 주소·포트, MySQL 허용 대역, 세션 시간). 시스템 정보는 .env 값이라 보기만. 자격은 내려보내지 않는다
- 진행 단계 표시: 앱 등록·DB 추가·버킷 추가·계정 추가/권한 변경/비밀번호 재발급/삭제·키 발급/회수 화면에 단계별 진행·걸린 시간(3초+ 강조, 세부 단계 들여쓰기 `depth`, 화면 새로 고침 포함), 감사 로그 `detail.steps`.
  장부를 바꾸는 계정·키 작업(권한 변경·계정 삭제·키 회수 포함)도 `locks.provisioning` + `ledger.commit_verified`
- 메타DB 연결만 `synchronous_commit=off` (`db._engine_kwargs`): 장부 COMMIT 이 fsync 를 기다리지 않음. 앱 DB 는 그대로
- 테스트 202개 (실제 PG 통합 7개는 `TEST_PG_HOST` 있을 때만, 마이그레이션·다중 DB·보안 우회 사례 포함): 이름 규칙·예약어, 등록/롤백·남은 리소스, 동시 등록, 시간 제한, SCRAM, 감사 로그 트랜잭션, 권한 최소화, 덤프 파서·복원, 버킷, 로그인, DB 계정, 액세스 키·정책 범위
- CTO 리뷰 2차(검증) 수정: commit 실패 시 정리 누락(N1), 재발급 후 비밀번호 소실(N2), 메타DB 시간 제한·503(N3), 버킷 측정 마감(N4), 관리자 접속 api 고정 IP(N5), MySQL 정리 시간 제한(N6), CONSOLE_DB_USER 충돌 기동 거부(N7)
- CTO 리뷰 1차 수정 (`fix/review-round1`): 외부 서비스 멈춤 시 무기한 대기, 동시 등록 버킷 삭제, PG 로그 평문 비밀번호, 부분 생성 잔존·예약 이름, 감사 로그 실패 시 자격증명 소실·500 내부 예외 노출, 메타DB 슈퍼유저·`/srv` 전체 마운트·관리자 계정 내부망 노출

미구현 (화면에 없음)

- 버킷 삭제(앱 삭제와 별개로 하나만), 백업, 접속 정보 내보내기, 볼륨(NFS)

## 다음에 할 것 (우선순위 순)

1. ~~RustFS 액세스 키~~ · ~~DB 계정 관리~~ · ~~나머지 페이지~~ · ~~로그인~~ — 구현됨.
2. ~~Alembic 도입~~ · ~~앱당 DB 여러 개 + 계정별 DB 권한~~ — 구현됨. 남은 것: DB 삭제(앱 삭제·백업과 함께).
3. **인증 보강** — ~~계정·비밀번호 해시~~(구현됨, scrypt) · ~~2단계 인증(TOTP)~~(구현됨). 필요하면 SSO(OIDC)·패스키, 모든 계정 2단계 인증 필수 설정. 로그인 실패 제한을 IP별로 (web 이 `X-Forwarded-For` 전달 + 신뢰 프록시 설정) — 지금은 전역이라 누구나 관리자를 5분 잠글 수 있다. 세션 강제 만료(서버 쪽 세션 버전).
3-1. **전송 구간 암호화** — 앱 VM ↔ Postgres(`ssl=on` + pg_hba `hostssl`), MySQL(`require_secure_transport=ON`), RustFS(TLS 리버스 프록시 또는 RustFS TLS — 미확인) 후 `S3_PUBLIC_ENDPOINT`를 https 로. 서명 URL 은 그 자체가 비밀이라 http 로 오가면 노출된다.
3-2. **저장 데이터 암호화** — data VM 의 `/srv` 디스크를 LUKS 로 (Postgres 커뮤니티판은 TDE 없음). 백업(7번)은 age 등으로 암호화해 다른 호스트에도 보관. RustFS SSE/KMS 는 미확인.
4. **액세스 키 범위 표시** — 지금은 발급 당시 버킷 목록을 콘솔 DB에 저장하지 않는다 (RustFS `info-service-account`의 정책으로 조회 가능). 키 목록에 버킷 범위 표시.
5. ~~앱 삭제~~ — 구현됨 (사용자 요청으로 이름 재입력 대신 "예" 확인). 남은 것: 삭제 전 덤프 백업(7번과 함께).
6. **사용량 캐시 + 추세**
   - `bucket_usage`(전체 객체 나열)와 `dir_size`는 느리다. 백그라운드 작업(N분 주기)으로 계산해 `usage_snapshots` 테이블에 저장, API는 최신 스냅샷을 반환.
   - 앱 상세에 "7일간 +84 MB" 같은 증감 표시, 개요에 추세 그래프.
7. **백업**
   - 앱별 `pg_dump` / `mysqldump` → RustFS `backups` 버킷 (`<app>/<날짜>.sql.gz`), 보관 주기(예: 7일).
   - 스케줄 + "지금 백업" 버튼, 마지막 백업 시각/결과를 앱 목록과 상세에 표시, 실패는 개요에 빨간색으로.
8. **접속 정보 내보내기** — `.env` / k8s `Secret` YAML / docker compose `environment` 세 형식. 등록 결과 화면의 탭과 앱 상세 버튼에서 사용 (시크릿은 재발급 시에만 포함).
10. ~~버킷 공개 읽기~~ — 구현됨. 남은 것: 버킷 삭제(비우기 확인), CORS 설정(브라우저 직접 업로드용 presigned PUT).
11. **알림** — 디스크 사용률 80% 이상, 서비스 DOWN, 백업 실패 시 알림 (웹훅: 텔레그램/디스코드).
12. **볼륨(NFS)** — 나중에. api 컨테이너에 privileged를 주지 말 것. 호스트에 작은 에이전트(유닉스 소켓 또는 내부 포트 + 시크릿)를 두고 `/etc/exports` 수정·`exportfs -ra`·쿼터 설정을 위임.

## 주의할 점

- RustFS 컨테이너는 UID 10001로 실행 → 데이터 폴더 소유자는 compose 의 `init-dirs`(busybox, 한 번 실행)가 맞춘다. 운영자가 서버에서 mkdir·chown 하지 않게 하는 것이 원칙: 서버에 필요한 준비는 compose 안에 넣는다. `RUSTFS_ACCESS_KEY`/`RUSTFS_SECRET_KEY`로 루트 계정이 잡히는 것 확인함 (1.0.7).
- RustFS 관리 API는 `/rustfs/admin/v3/*` (MinIO 호환 `/minio/admin/v3/*`도 응답). SigV4(service `s3`) 서명, 요청·응답 모두 평문 JSON (MinIO 처럼 암호화하지 않음). 버전을 올리면 다시 확인할 것.
- Postgres 18 공식 이미지는 볼륨을 `/var/lib/postgresql`에 마운트한다 (데이터는 `18/docker` 하위).
- MySQL 8.4는 `caching_sha2_password`가 기본. 오래된 클라이언트를 쓰는 앱은 접속 실패할 수 있음.
- MySQL 앱 유저는 `APP_HOST_PATTERN`(기본 `10.0.0.%`)에서만 접속 가능. Postgres는 `pg_hba.conf`/방화벽으로 제한.
- MySQL 8.4는 바이너리 로그가 기본 ON → SUPER 없는 계정이 트리거/루틴을 만들려면 `--log-bin-trust-function-creators=1` (compose에 설정됨).
- aiomysql/pymysql이 `caching_sha2_password`로 접속하려면 `cryptography` 패키지 필요 (requirements에 있음).
- Next.js `rewrites()` 대상 주소는 **빌드 시점**에 고정된다 → web 이미지는 build arg `API_INTERNAL_URL`로 빌드.
- 덤프 업로드 앞단 리버스 프록시의 본문 크기 제한(nginx `client_max_body_size` 등)을 늘려야 큰 덤프가 올라간다. api 쪽 상한은 `RESTORE_MAX_BYTES`(기본 10GB), 임시 파일 위치는 `RESTORE_TMP_DIR`.
- Postgres 카탈로그(`pg_database`, `pg_roles`)는 모든 계정이 볼 수 있다 → 다른 앱의 DB·계정 **이름**은 숨길 수 없다 (내용은 못 봄).
- 운영 체크리스트: `.env` 는 `chmod 600` (관리자 자격이 평문), `COOKIE_SECURE=true`(HTTPS 뒤), `SESSION_SECRET` 설정, DB·S3 포트는 앱 VM 대역만 방화벽 허용, `RESTORE_TMP_DIR`는 암호화된 디스크의 전용 볼륨.
- 개요 API는 호출할 때마다 모든 버킷을 나열한다 → 버킷이 커지면 6번(캐시) 전에 느려질 수 있음. 지금은 5초 안에 못 재면 "측정 불가"로 표시된다.
- Postgres pg_hba 는 데이터 폴더의 파일이 아니라 `deploy/postgres/entrypoint-hba.sh`(postgres 이미지의 엔트리포인트)가 만드는 `/etc/postgresql/pg_hba.conf` (`-c hba_file`). 슈퍼유저·`console_app`은 `CONSOLE_API_IP/32`·127.0.0.1 에서만, 다른 주소는 reject. compose 대역 전체를 허용하지 말 것 (게이트웨이 .1·포트 전달 프록시를 거친 호스트 경유 연결이 들어온다, 재현됨). MySQL root 도 `root@'<CONSOLE_API_IP>'`. 로컬 개발은 `PG_ADMIN_CIDR=0.0.0.0/0`.
- MySQL `MYSQL_ROOT_HOST`는 데이터 폴더를 처음 만들 때만 적용된다. 기존 배포는 README 의 `RENAME USER 'root'@'%' …`.
- asyncpg 는 `"char"` 타입(`pg_class.relkind` 등)을 bytes 로 돌려준다 → SQL 에서 `::text` 로 캐스트.