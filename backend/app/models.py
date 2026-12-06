from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, JSON, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


class App(Base):
    """콘솔에 등록된 앱. 실제 리소스(DB/버킷/볼륨)의 '장부'. 비밀번호/시크릿은 저장하지 않는다."""

    __tablename__ = "apps"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    # 앱의 DB 엔진. 앱을 만들 때 정하고, 이후 추가하는 DB도 모두 이 엔진 (섞지 않는다)
    db_engine: Mapped[str | None] = mapped_column(String(16))  # postgres | mysql | None
    volume_path: Mapped[str | None] = mapped_column(String(255))
    volume_quota_gb: Mapped[int | None]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    databases: Mapped[list["Database"]] = relationship(
        back_populates="app", cascade="all, delete-orphan", order_by="Database.id"
    )
    db_users: Mapped[list["DbUser"]] = relationship(
        back_populates="app", cascade="all, delete-orphan", order_by="DbUser.id"
    )
    access_keys: Mapped[list["AccessKey"]] = relationship(back_populates="app", cascade="all, delete-orphan")
    buckets: Mapped[list["Bucket"]] = relationship(
        back_populates="app", cascade="all, delete-orphan", order_by="Bucket.id"
    )


class Bucket(Base):
    """앱의 버킷. 한 앱에 여러 개 (예: 비공개 <앱>-files, 공개 <앱>-public)."""

    __tablename__ = "buckets"

    id: Mapped[int] = mapped_column(primary_key=True)
    app_id: Mapped[int] = mapped_column(ForeignKey("apps.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(63), unique=True)
    access: Mapped[str] = mapped_column(String(16), default="private")  # private | public
    versioning: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    app: Mapped[App] = relationship(back_populates="buckets")


class Database(Base):
    """앱의 데이터베이스. 첫 DB 이름은 <앱>(하이픈→_), 추가 DB는 <앱>_<용도>. 소유자는 앱 소유자 계정."""

    __tablename__ = "databases"

    id: Mapped[int] = mapped_column(primary_key=True)
    app_id: Mapped[int] = mapped_column(ForeignKey("apps.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(64), unique=True)  # 앱 a 의 b DB = a_b = 앱 a-b 의 기본 DB → 겹침 방지
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    app: Mapped["App"] = relationship(back_populates="databases")
    grants: Mapped[list["DbGrant"]] = relationship(back_populates="database", cascade="all, delete-orphan")


class DbGrant(Base):
    """계정이 DB 하나에 가진 권한. owner | readonly | full"""

    __tablename__ = "db_grants"
    __table_args__ = (UniqueConstraint("db_user_id", "database_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    db_user_id: Mapped[int] = mapped_column(ForeignKey("db_users.id", ondelete="CASCADE"))
    database_id: Mapped[int] = mapped_column(ForeignKey("databases.id", ondelete="CASCADE"))
    role: Mapped[str] = mapped_column(String(16))

    user: Mapped["DbUser"] = relationship(back_populates="grants")
    database: Mapped[Database] = relationship(back_populates="grants")


class DbUser(Base):
    """DB 계정 (로그인). role: owner(앱 소유자, 모든 앱 DB 소유) | user. DB별 권한은 grants."""

    __tablename__ = "db_users"

    id: Mapped[int] = mapped_column(primary_key=True)
    app_id: Mapped[int] = mapped_column(ForeignKey("apps.id", ondelete="CASCADE"))
    username: Mapped[str] = mapped_column(String(64))
    host_pattern: Mapped[str | None] = mapped_column(String(64))
    role: Mapped[str] = mapped_column(String(16))  # owner | user
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    app: Mapped[App] = relationship(back_populates="db_users")
    grants: Mapped[list[DbGrant]] = relationship(back_populates="user", cascade="all, delete-orphan")


class AccessKey(Base):
    __tablename__ = "access_keys"

    id: Mapped[int] = mapped_column(primary_key=True)
    app_id: Mapped[int] = mapped_column(ForeignKey("apps.id", ondelete="CASCADE"))
    access_key_id: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(64))
    permission: Mapped[str] = mapped_column(String(16))  # rw | ro | wo
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    app: Mapped[App] = relationship(back_populates="access_keys")


class AuditLog(Base):
    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
    actor: Mapped[str] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(64))  # app.create, key.issue, ...
    target: Mapped[str] = mapped_column(String(128))
    ok: Mapped[bool] = mapped_column(default=True)
    detail: Mapped[dict] = mapped_column(JSON, default=dict)


class Setting(Base):
    """콘솔 설정 (화면에서 바꾸는 값, 재시작 없이 적용). 값이 없으면 환경변수 기본값을 쓴다 (services/app_settings.py)."""

    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON)  # {"v": 값}
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class ConsoleUser(Base):
    """콘솔 로그인 계정 (관리자). 비밀번호는 scrypt 해시만 저장 (services/accounts.py).
    첫 로그인 때 .env 의 ADMIN_USERNAME/ADMIN_PASSWORD 로 첫 계정을 만든다. 그 뒤로는 설정 화면에서 관리."""

    __tablename__ = "console_users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(32), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    name: Mapped[str | None] = mapped_column(String(64))  # 화면에 보이는 이름 (없으면 아이디)
    role: Mapped[str] = mapped_column(String(16), server_default="owner")  # owner(최고관리자) | admin(중간관리자) | viewer
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    password_changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # 2단계 인증 (services/totp.py): 켜면 비밀키, 마지막으로 쓴 시간 칸(재사용 방지), 복구 코드 해시 JSON
    totp_secret: Mapped[str | None] = mapped_column(String(64))
    totp_last_step: Mapped[int | None] = mapped_column(BigInteger)
    recovery_codes: Mapped[str | None] = mapped_column(Text)
