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


BUCKET_SUFFIX_PATTERN = r"^[a-z0-9][a-z0-9-]{0,19}[a-z0-9]$|^[a-z0-9]$"
_SUFFIX_RE = re.compile(BUCKET_SUFFIX_PATTERN)


USER_SUFFIX_PATTERN = r"^[a-z][a-z0-9_]{0,15}$"
_USER_SUFFIX_RE = re.compile(USER_SUFFIX_PATTERN)


def extra_db_name(app: str, suffix: str) -> str:
    """앱의 추가 DB 이름: <앱>_<용도> (예: blog_analytics). 첫 DB는 db_name(app)."""
    if not _USER_SUFFIX_RE.fullmatch(suffix):
        raise ValueError(f"invalid database suffix: {suffix!r}")
    return f"{db_name(app)}_{suffix}"


def db_user_name(app: str, suffix: str) -> str:
    """앱 DB의 추가 계정 이름: <db>_<용도> (예: blog_ro). MySQL 유저 이름은 최대 32자."""
    if not _USER_SUFFIX_RE.fullmatch(suffix):
        raise ValueError(f"invalid user suffix: {suffix!r}")
    name = f"{db_name(app)}_{suffix}"
    if len(name) > 32:
        raise ValueError("계정 이름이 32자를 넘어요. 용도를 더 짧게 지어 주세요")
    return name


def bucket_name(app: str, suffix: str = "files") -> str:
    """<앱이름>-<용도>. 기본 비공개 버킷은 -files, 공개 버킷은 보통 -public."""
    if not _SUFFIX_RE.fullmatch(suffix) or "--" in suffix:
        raise ValueError(f"invalid bucket suffix: {suffix!r}")
    return f"{validate_name(app)}-{suffix}"


def object_key(key: str) -> str:
    """서명 URL 을 만들 객체 키. 값은 boto3 가 인코딩하지만 제어문자·과도한 길이는 막는다."""
    if not key or len(key.encode()) > 1024 or any(ord(c) < 0x20 or ord(c) == 0x7F for c in key):
        raise ValueError("invalid object key")
    return key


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
