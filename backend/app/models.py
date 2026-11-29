from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


class App(Base):
    """콘솔에 등록된 앱. 실제 리소스(DB/버킷/볼륨)의 '장부'. 비밀번호/시크릿은 저장하지 않는다."""

    __tablename__ = "apps"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    db_engine: Mapped[str | None] = mapped_column(String(16))  # postgres | mysql | None
    bucket: Mapped[str | None] = mapped_column(String(63))
    volume_path: Mapped[str | None] = mapped_column(String(255))
    volume_quota_gb: Mapped[int | None]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    db_users: Mapped[list["DbUser"]] = relationship(back_populates="app", cascade="all, delete-orphan")
    access_keys: Mapped[list["AccessKey"]] = relationship(back_populates="app", cascade="all, delete-orphan")


class DbUser(Base):
    __tablename__ = "db_users"

    id: Mapped[int] = mapped_column(primary_key=True)
    app_id: Mapped[int] = mapped_column(ForeignKey("apps.id", ondelete="CASCADE"))
    username: Mapped[str] = mapped_column(String(64))
    host_pattern: Mapped[str | None] = mapped_column(String(64))
    role: Mapped[str] = mapped_column(String(16))  # owner | readonly
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    app: Mapped[App] = relationship(back_populates="db_users")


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
