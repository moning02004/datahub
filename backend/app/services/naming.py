"""앱 이름 → 리소스 이름 규칙. 식별자를 SQL에 직접 넣기 때문에 여기서 엄격하게 검증한다."""

import base64
import hashlib
import hmac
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


# 새 앱·DB·계정·버킷에 쓰면 안 되는 이름. 실제 서버의 시스템 DB/역할/스키마와 겹치거나(만들다 실패하고
# 역할만 남는 일이 있었다), 콘솔 내부 이름(복원용 임시 역할 console_restore_*)과 겹치거나, S3 가 금지한 이름.
RESERVED = frozenset({
    "console", "postgres", "template0", "template1", "public", "admin", "root", "superuser", "pg",
    "mysql", "sys", "information_schema", "performance_schema", "mysql_sys", "mysql_session", "mysql_infoschema",
    "rustfs", "minio",
})
RESERVED_PREFIXES = ("pg_", "console_", "xn__", "sthree_", "amzn_s3_demo_")  # 언더스코어 형태로 비교
BUCKET_FORBIDDEN_PREFIXES = ("xn--", "sthree-", "amzn-s3-demo-")
BUCKET_FORBIDDEN_SUFFIXES = ("-s3alias", "--ol-s3", "--x-s3", "--table-s3")


def reserved_reason(name: str, extra: set[str] | frozenset[str] = frozenset()) -> str | None:
    """앱 이름이나 그로부터 만든 DB/계정 이름이 예약어면 이유, 아니면 None. extra = 설정값(슈퍼유저명 등)."""
    n = name.replace("-", "_").lower()
    if n in RESERVED or n in {e.replace("-", "_").lower() for e in extra}:
        return f"{name!r} 은(는) 시스템이 쓰는 이름이에요"
    for p in RESERVED_PREFIXES:
        if n.startswith(p):
            return f"{p.replace('_', '-')}(으)로 시작하는 이름은 쓸 수 없어요"
    return None


def check_new_app_name(name: str) -> str:
    """새로 등록할 앱 이름: 형식 + 예약어. (기존 앱에는 적용하지 않는다 — 목록이 늘어도 기존 앱이 깨지지 않게)"""
    from ..config import get_settings

    validate_name(name)
    s = get_settings()
    console_db = s.console_database_url.rsplit("/", 1)[-1].split("?")[0]
    reason = reserved_reason(name, {s.pg_superuser, console_db})
    if reason:
        raise ValueError(reason)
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
    """<앱이름>-<용도>. 기본 비공개 버킷은 -files, 공개 버킷은 보통 -public. S3 금지 접두·접미사 차단."""
    if not _SUFFIX_RE.fullmatch(suffix) or "--" in suffix:
        raise ValueError(f"invalid bucket suffix: {suffix!r}")
    name = f"{validate_name(app)}-{suffix}"
    if name.startswith(BUCKET_FORBIDDEN_PREFIXES) or name.endswith(BUCKET_FORBIDDEN_SUFFIXES):
        raise ValueError(f"S3 에서 쓸 수 없는 버킷 이름이에요: {name}")
    return name


def object_key(key: str) -> str:
    """서명 URL 을 만들 객체 키. 값은 boto3 가 인코딩하지만 제어문자·과도한 길이는 막는다."""
    if not key or len(key.encode()) > 1024 or any(ord(c) < 0x20 or ord(c) == 0x7F for c in key):
        raise ValueError("invalid object key")
    return key


def new_password(length: int = 32) -> str:
    return "".join(secrets.choice(_PW_ALPHABET) for _ in range(length))


def pg_scram_verifier(password: str, salt: bytes | None = None, iterations: int = 4096) -> str:
    """Postgres 에 평문 대신 넘길 SCRAM-SHA-256 verifier (RFC 5802/7677, PG 의 pg_authid.rolpassword 형식).

    `CREATE/ALTER ROLE ... PASSWORD '<verifier>'` 로 넘기면 서버는 해시를 그대로 저장한다 → 평문 비밀번호가
    서버로 가지 않으므로 실패한 문장(log_min_error_statement)이나 log_statement=ddl 로그에도 남지 않는다.
    형식: SCRAM-SHA-256$<iter>:<salt>$<StoredKey>:<ServerKey> (모두 base64, SQL 리터럴에 넣어도 안전한 문자만)
    비밀번호는 new_password() 의 영숫자라 SASLprep 정규화가 필요 없다."""
    if not re.fullmatch(r"[A-Za-z0-9]+", password):
        raise ValueError("비밀번호는 영숫자만 (SASLprep 생략 전제)")
    salt = salt or secrets.token_bytes(16)
    salted = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations)
    client_key = hmac.new(salted, b"Client Key", hashlib.sha256).digest()
    stored_key = hashlib.sha256(client_key).digest()
    server_key = hmac.new(salted, b"Server Key", hashlib.sha256).digest()
    b64 = lambda b: base64.b64encode(b).decode()  # noqa: E731
    return f"SCRAM-SHA-256${iterations}:{b64(salt)}${b64(stored_key)}:{b64(server_key)}"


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
