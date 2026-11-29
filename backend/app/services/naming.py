"""앱 이름 → 리소스 이름 규칙. 식별자를 SQL에 직접 넣기 때문에 여기서 엄격하게 검증한다."""

import re
import secrets
import string

NAME_PATTERN = r"^[a-z][a-z0-9-]{1,31}$"
_NAME_RE = re.compile(NAME_PATTERN)
_PW_ALPHABET = string.ascii_letters + string.digits  # SQL 리터럴에 넣어도 안전한 문자만


def validate_name(name: str) -> str:
    if not _NAME_RE.fullmatch(name):
        raise ValueError(f"invalid app name: {name!r}")
    return name


def db_name(app: str) -> str:
    # 하이픈은 인용하면 쓸 수 있지만, 앱 설정 편의를 위해 언더스코어로 바꾼다
    return validate_name(app).replace("-", "_")


def bucket_name(app: str) -> str:
    return f"{validate_name(app)}-files"


def new_password(length: int = 32) -> str:
    return "".join(secrets.choice(_PW_ALPHABET) for _ in range(length))


def pg_ident(name: str) -> str:
    """검증된 이름만 들어온다는 전제의 Postgres 식별자 인용."""
    if not re.fullmatch(r"[a-z][a-z0-9_]*", name):
        raise ValueError(f"unsafe identifier: {name!r}")
    return f'"{name}"'


def mysql_ident(name: str) -> str:
    if not re.fullmatch(r"[a-z][a-z0-9_]*", name):
        raise ValueError(f"unsafe identifier: {name!r}")
    return f"`{name}`"


def mysql_host(pattern: str) -> str:
    if not re.fullmatch(r"[0-9.%]+|%|localhost", pattern):
        raise ValueError(f"unsafe host pattern: {pattern!r}")
    return pattern
