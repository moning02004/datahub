from functools import lru_cache
from urllib.parse import quote

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """환경변수로 주입. data VM의 .env 를 그대로 재사용한다."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # 콘솔 자체 메타데이터 DB (관리 대상 Postgres 안의 별도 DB 'console'). 실제 접속 주소는 console_url.
    # - CONSOLE_DB_PASSWORD 가 있으면 슈퍼유저가 아닌 전용 역할(CONSOLE_DB_USER, console DB 소유자)로 접속.
    #   역할·소유권은 api 기동 때 슈퍼유저 연결로 맞춘다 (main.ensure_console_database)
    # - 없으면 예전처럼 PG 슈퍼유저로 접속 (기존 배포 호환, 기동 때 경고)
    # - CONSOLE_DATABASE_URL 을 주면 그대로 쓴다 (테스트·로컬 개발)
    console_database_url: str | None = None
    console_db_user: str = "console_app"
    console_db_password: str = ""
    console_db_name: str = "console"

    # 관리 대상 Postgres (슈퍼유저)
    pg_host: str = "postgres"
    pg_port: int = 5432
    pg_superuser: str = "admin"
    pg_superpass: str = ""

    # 관리 대상 MySQL (root)
    mysql_host: str = "mysql"
    mysql_port: int = 3306
    mysql_root_password: str = ""

    # RustFS (S3 호환)
    s3_endpoint: str = "http://rustfs:9000"
    s3_region: str = "us-east-1"
    # 앱·외부에서 보이는 S3 주소 (공개 URL, 서명 URL 에 쓰임). 비우면 http://<public_host>:9000
    s3_public_endpoint: str | None = None
    rustfs_root_user: str = ""
    rustfs_root_password: str = ""

    # 앱에 내려줄 "외부에서 보이는" 주소 (앱 VM이 접속할 data VM IP)
    public_host: str = "10.0.0.30"
    # 앱 DB 유저 접속 허용 대역 (MySQL host 패턴)
    app_host_pattern: str = "10.0.0.%"

    # 디스크 사용량 계산 루트 (컨테이너에 /srv 를 ro 마운트)
    data_root: str = "/srv"

    # 콘솔 로그인 (관리자 1명). SESSION_SECRET 이 비면 재시작마다 세션 초기화
    admin_username: str = "admin"
    admin_password: str = ""  # 첫 계정 만들 때만 (그 뒤엔 설정 화면) — services/accounts.py
    admin_password_reset: bool = False  # 비밀번호를 잊었을 때: true 면 ADMIN_USERNAME 계정이 .env 비밀번호로 되돌아간다
    session_secret: str = ""
    session_hours: int = 12
    cookie_secure: bool = False  # HTTPS 리버스 프록시 뒤면 true

    # 외부 서비스 시간 제한(초). 화면 조회(크기·사용량·상태)는 EXTERNAL_TIMEOUT 안에 끝나지 않으면 "측정 불가".
    # 관리 작업(DDL·권한 변경)은 ADMIN_COMMAND_TIMEOUT (CREATE DATABASE 등은 조금 걸릴 수 있다)
    external_timeout: float = 5.0
    admin_command_timeout: float = 60.0
    # 콘솔 메타DB: 접속(+풀에서 연결 얻기)·쿼리 하나 시간 제한. Postgres 가 멈추면 이 안에 503 (main.meta_db_unavailable)
    console_db_timeout: float = 5.0
    console_db_command_timeout: float = 10.0

    # 덤프 업로드 복원: 최대 크기, 업로드를 잠시 담아 둘 폴더 (비우면 시스템 임시 폴더)
    restore_max_bytes: int = 10 * 1024**3
    # 버저닝 버킷의 이전 버전(덮어쓴·지운 파일) 보관 일수. 지나면 RustFS 수명 주기 규칙이 지운다. 0 = 계속 보관(디스크가 계속 는다)
    bucket_version_days: int = 30
    restore_tmp_dir: str | None = None
    # 배포된 릴리스 (CI 가 이미지에 넣는다, 설정 화면에 표시). 로컬 빌드는 dev
    app_version: str = "dev"
    # RustFS 웹 콘솔 주소 (설정 화면에서도 바꿀 수 있음). 비우면 링크를 안 보여 준다
    rustfs_console_url: str = ""

    @property
    def console_url(self) -> str:
        if self.console_database_url:
            return self.console_database_url
        user, pw = ((self.console_db_user, self.console_db_password) if self.console_db_password
                    else (self.pg_superuser, self.pg_superpass))
        return (f"postgresql+asyncpg://{quote(user, safe='')}:{quote(pw, safe='')}"
                f"@{self.pg_host}:{self.pg_port}/{self.console_db_name}")

    @property
    def s3_public_url(self) -> str:
        """앱·서명 URL·공개 URL 에 쓰는 S3 주소: 설정 화면 값 → S3_PUBLIC_ENDPOINT → http://<PUBLIC_HOST>:9000"""
        from .services.app_settings import S3_PUBLIC, cached
        return (cached(S3_PUBLIC) or self.s3_public_endpoint or f"http://{self.public_host}:9000").rstrip("/")

    @property
    def db_public_host(self) -> str:
        """앱에 내려주는 DB 호스트: 설정 화면 값 → PUBLIC_HOST"""
        from .services.app_settings import DB_HOST, cached
        return cached(DB_HOST) or self.public_host

    @property
    def db_public_pg_port(self) -> int:
        """앱에 내려주는 Postgres 포트 (TCP 프록시를 거치면 다를 수 있다): 설정 화면 값 → PG_PORT"""
        from .services.app_settings import DB_PORT_PG, cached
        return int(cached(DB_PORT_PG) or self.pg_port)

    @property
    def db_public_mysql_port(self) -> int:
        from .services.app_settings import DB_PORT_MYSQL, cached
        return int(cached(DB_PORT_MYSQL) or self.mysql_port)

    @property
    def rustfs_console(self) -> str:
        """RustFS 웹 콘솔 주소 (화면에 링크). 설정 화면 값 → RUSTFS_CONSOLE_URL → 없음"""
        from .services.app_settings import RUSTFS_CONSOLE, cached
        return (cached(RUSTFS_CONSOLE) or self.rustfs_console_url).rstrip("/")


@lru_cache
def get_settings() -> Settings:
    return Settings()
