from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """환경변수로 주입. data VM의 .env 를 그대로 재사용한다."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # 콘솔 자체 메타데이터 DB (관리 대상 Postgres 안의 별도 DB 'console')
    console_database_url: str = "postgresql+asyncpg://admin:admin@postgres:5432/console"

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
    rustfs_root_user: str = ""
    rustfs_root_password: str = ""

    # 앱에 내려줄 "외부에서 보이는" 주소 (앱 VM이 접속할 data VM IP)
    public_host: str = "10.0.0.30"
    # 앱 DB 유저 접속 허용 대역 (MySQL host 패턴)
    app_host_pattern: str = "10.0.0.%"

    # 디스크 사용량 계산 루트 (컨테이너에 /srv 를 ro 마운트)
    data_root: str = "/srv"


@lru_cache
def get_settings() -> Settings:
    return Settings()
