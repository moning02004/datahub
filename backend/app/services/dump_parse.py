"""SQL 덤프(pg_dump 평문 / mysqldump)를 문장 단위로 쪼갠다.

psql·mysql 클라이언트를 쓰지 않는 이유:
  - 클라이언트 메타 명령(`\\!` 셸 실행, `\\copy` 로컬 파일 읽기, `source` 등)이 api 컨테이너에서 실행될 수 있다.
  - api 이미지에 클라이언트 바이너리를 버전 맞춰 넣을 필요가 없다.
대신 따옴표·주석·달러 인용·DELIMITER 를 이해하는 작은 렉서로 문장 경계만 찾고,
문장은 바이트 그대로 서버 드라이버(psycopg / pymysql)로 보낸다. 인코딩은 건드리지 않는다.
"""

import gzip
import re
from collections.abc import Iterable, Iterator
from typing import BinaryIO, Literal

Dialect = Literal["pg", "mysql"]


class DumpError(ValueError):
    """덤프 형식 문제. 메시지는 UI 에 그대로 보여준다."""


# ---------------------------------------------------------------- 입력

GZIP_MAGIC = b"\x1f\x8b"
PG_CUSTOM_MAGIC = b"PGDMP"


def open_lines(f: BinaryIO) -> Iterator[bytes]:
    """파일(평문 또는 gzip)을 줄 단위 바이트로. 형식이 맞지 않으면 DumpError."""
    head = f.read(5)
    f.seek(0)
    if head.startswith(GZIP_MAGIC):
        g = gzip.GzipFile(fileobj=f, mode="rb")
        inner = g.peek(5)[:5] if hasattr(g, "peek") else b""
        _check_head(inner)
        return iter(g)
    _check_head(head)
    return iter(f)


def _check_head(head: bytes) -> None:
    if head.startswith(PG_CUSTOM_MAGIC):
        raise DumpError("pg_dump 커스텀 형식(-Fc)은 지원하지 않아요. 평문 형식(-Fp, 기본값)으로 덤프해 주세요.")
    if head.startswith(b"PK\x03\x04"):
        raise DumpError("zip 파일은 지원하지 않아요. .sql 또는 .sql.gz 로 올려 주세요.")


# ---------------------------------------------------------------- 렉서

_IDENT_CHAR = re.compile(rb"[A-Za-z0-9_]")
_DOLLAR_TAG = re.compile(rb"\$([A-Za-z_][A-Za-z0-9_]*)?\$")
# 일반 상태에서 의미 있는 문자들
_PG_SPECIAL = re.compile(rb"['\";$]|--|/\*")
_MY_SPECIAL = re.compile(rb"['\"`#]|--|/\*")
_NON_WS = re.compile(rb"\S")


class Splitter:
    """줄을 받아 완성된 문장을 돌려준다. 문장 끝 구분자(; 또는 DELIMITER 로 바꾼 값)는 빼고 돌려준다."""

    def __init__(self, dialect: Dialect):
        self.dialect = dialect
        self.delim = b";"
        self.buf = bytearray()
        self.has_code = False  # 현재 문장에 주석·공백 말고 실제 내용이 있는가
        # 상태: None(일반) | ("q", 닫는문자, 백슬래시이스케이프) | ("dollar", tag) | ("block", depth)
        self.state: tuple | None = None

    def at_statement_start(self) -> bool:
        return self.state is None and not self.has_code

    def feed(self, line: bytes) -> list[bytes]:
        out: list[bytes] = []
        i, seg, n = 0, 0, len(line)
        special = _PG_SPECIAL if self.dialect == "pg" else _MY_SPECIAL

        while i < n:
            st = self.state
            if st is None:
                m = special.search(line, i)
                d = line.find(self.delim, i) if self.dialect == "mysql" else -1
                if d != -1 and (m is None or d <= m.start()):
                    self._mark_code(line, i, d)
                    self.buf += line[seg:d]
                    self._emit(out)
                    i = seg = d + len(self.delim)
                    continue
                if m is None:
                    self._mark_code(line, i, n)
                    break
                j, tok = m.start(), m.group()
                self._mark_code(line, i, j)
                if tok == b";":  # pg 전용 (mysql 은 위에서 delim 으로 처리)
                    self.buf += line[seg:j]
                    self._emit(out)
                    i = seg = j + 1
                elif tok == b"'":
                    esc = self.dialect == "mysql" or (
                        j > 0 and line[j - 1 : j] in (b"e", b"E") and (j < 2 or not _IDENT_CHAR.match(line, j - 2))
                    )
                    self.state, self.has_code, i = ("q", b"'", esc), True, j + 1
                elif tok == b'"':
                    self.state, self.has_code, i = ("q", b'"', self.dialect == "mysql"), True, j + 1
                elif tok == b"`":
                    self.state, self.has_code, i = ("q", b"`", False), True, j + 1
                elif tok == b"$":
                    dm = _DOLLAR_TAG.match(line, j)
                    if dm and not (j > 0 and _IDENT_CHAR.match(line, j - 1)):
                        self.state, self.has_code, i = ("dollar", dm.group()), True, dm.end()
                    else:
                        self.has_code, i = True, j + 1
                elif tok == b"--":
                    # mysql: "-- " 뒤에 공백/제어문자가 와야 주석
                    if self.dialect == "mysql" and j + 2 < n and line[j + 2] > 0x20:
                        self.has_code, i = True, j + 2
                    else:
                        break  # 줄 끝까지 주석
                elif tok == b"#":
                    break
                elif tok == b"/*":
                    # mysql 의 /*! ... */ (버전 주석), /*+ ... */ (힌트)는 서버가 실행하는 코드
                    if self.dialect == "mysql" and line[j + 2 : j + 3] in (b"!", b"+"):
                        self.has_code = True
                    self.state, i = ("block", 1), j + 2
            elif st[0] == "q":
                _, close, esc = st
                k = i
                while True:
                    c = line.find(close, k)
                    b = line.find(b"\\", k) if esc else -1
                    if b != -1 and (c == -1 or b < c):
                        k = b + 2
                        continue
                    break
                if c == -1:
                    break  # 여러 줄에 걸친 문자열
                if line[c + 1 : c + 2] == close:  # '' 처럼 두 번 쓴 이스케이프
                    i = c + 2
                    continue
                self.state, i = None, c + 1
            elif st[0] == "dollar":
                c = line.find(st[1], i)
                if c == -1:
                    break
                self.state, i = None, c + len(st[1])
            else:  # block comment
                depth = st[1]
                if self.dialect == "pg":  # pg 는 중첩 주석 허용
                    o, c = line.find(b"/*", i), line.find(b"*/", i)
                    if o != -1 and (c == -1 or o < c):
                        self.state, i = ("block", depth + 1), o + 2
                        continue
                else:
                    c = line.find(b"*/", i)
                if c == -1:
                    break
                self.state, i = (("block", depth - 1) if depth > 1 else None), c + 2

        self.buf += line[seg:]
        return out

    def finish(self) -> bytes | None:
        if self.state is not None:
            kind = {"q": "따옴표", "dollar": "달러 인용($$)", "block": "/* 주석"}[self.state[0]]
            raise DumpError(f"덤프가 중간에 끝났어요: 닫히지 않은 {kind}")
        if self.has_code:
            stmt = bytes(self.buf).strip()
            self.buf.clear()
            self.has_code = False
            return stmt
        return None

    def _mark_code(self, line: bytes, a: int, b: int) -> None:
        if not self.has_code and a < b and _NON_WS.search(line, a, b):
            self.has_code = True

    def _emit(self, out: list[bytes]) -> None:
        if self.has_code:
            out.append(bytes(self.buf).strip())
        self.buf.clear()
        self.has_code = False


def strip_leading_comments(stmt: bytes) -> bytes:
    """문장 앞의 공백·-- 주석·/* */ 주석(mysql 버전 주석 /*! 는 남김)을 떼어 낸 머리 부분."""
    i, n = 0, len(stmt)
    while i < n:
        m = _NON_WS.search(stmt, i)
        if not m:
            return b""
        i = m.start()
        if stmt.startswith(b"--", i) or stmt.startswith(b"#", i):
            nl = stmt.find(b"\n", i)
            i = n if nl == -1 else nl + 1
        elif stmt.startswith(b"/*", i) and not stmt.startswith((b"/*!", b"/*+"), i):
            c = stmt.find(b"*/", i + 2)
            i = n if c == -1 else c + 2
        else:
            return stmt[i:]
    return b""


# ---------------------------------------------------------------- Postgres

Event = tuple  # ("sql", stmt) | ("copy", stmt, rows_iter)

_PG_COPY = re.compile(rb"COPY\s.+\sFROM\s+stdin\b", re.I | re.S)
_PG_ALLOWED_META = (b"\\restrict", b"\\unrestrict")  # PG17.6+/18 pg_dump 가 넣는 보호 명령. 무시해도 된다.


def parse_pg(lines: Iterable[bytes]) -> Iterator[Event]:
    sp = Splitter("pg")
    it = iter(lines)
    lineno = 0
    for line in it:
        lineno += 1
        if sp.at_statement_start() and line.startswith(b"\\"):
            cmd = line.split(None, 1)[0]
            if cmd in _PG_ALLOWED_META:
                continue
            hint = " pg_dumpall 이 아니라 pg_dump 로 DB 하나만 덤프해 주세요." if cmd in (b"\\connect", b"\\c") else ""
            raise DumpError(f"{lineno}번째 줄: psql 메타 명령 {cmd.decode(errors='replace')} 은(는) 실행하지 않아요.{hint}")
        stmts = sp.feed(line)
        for k, stmt in enumerate(stmts):
            if _PG_COPY.match(strip_leading_comments(stmt)):
                if k != len(stmts) - 1 or sp.has_code:
                    raise DumpError(f"{lineno}번째 줄: COPY ... FROM stdin 뒤에 다른 내용이 있어요")
                rows = _copy_rows(it)
                yield ("copy", stmt, rows)
                for _ in rows:  # 소비자가 다 읽지 않았어도 데이터 블록은 건너뛴다
                    pass
            else:
                yield ("sql", stmt)
    tail = sp.finish()
    if tail:
        yield ("sql", tail)


def _copy_rows(it: Iterator[bytes]) -> Iterator[bytes]:
    for line in it:
        if line.rstrip(b"\r\n") == b"\\.":
            return
        yield line
    raise DumpError("COPY 데이터가 '\\.' 로 끝나지 않았어요 (덤프가 잘렸나요?)")


# --no-owner --no-privileges 와 같은 효과: 원래 서버의 역할 이름을 참조하는 문장은 건너뛴다.
_PG_SKIP = [
    (re.compile(rb"ALTER\s.+\sOWNER\s+TO\s", re.I | re.S), "OWNER TO"),
    (re.compile(rb"(GRANT|REVOKE)\s", re.I), "GRANT/REVOKE"),
    (re.compile(rb"ALTER\s+DEFAULT\s+PRIVILEGES\s", re.I), "ALTER DEFAULT PRIVILEGES"),
    (re.compile(rb"COMMENT\s+ON\s+EXTENSION\s", re.I), "COMMENT ON EXTENSION"),
    (re.compile(rb"(SET|RESET)\s+(SESSION\s+AUTHORIZATION|ROLE)\b", re.I), "SET ROLE"),
]


# 단일 DB 덤프(pg_dump)에는 나오지 않는 역할·DB·서버 수준 문장. 임시 역할 권한으로도 막히지만 분명하게 거부한다.
_PG_REJECT = re.compile(
    rb"(ALTER|CREATE|DROP)\s+(ROLE|USER|GROUP|DATABASE|TABLESPACE)\b|ALTER\s+SYSTEM\b|REASSIGN\s+OWNED\b|DROP\s+OWNED\b",
    re.I,
)


def pg_skip_reason(stmt: bytes) -> str | None:
    head = strip_leading_comments(stmt)
    if _PG_REJECT.match(head):
        raise DumpError("역할·데이터베이스 수준 문장은 실행하지 않아요 (pg_dumpall 이 아니라 pg_dump 로 만든 덤프만): "
                        + head[:120].decode("utf-8", "replace"))
    for rx, reason in _PG_SKIP:
        if rx.match(head):
            return reason
    return None


# ---------------------------------------------------------------- MySQL

_MY_DELIMITER = re.compile(rb"\s*DELIMITER\s+(\S+)", re.I)


def parse_mysql(lines: Iterable[bytes]) -> Iterator[Event]:
    sp = Splitter("mysql")
    for line in lines:
        if sp.at_statement_start():
            m = _MY_DELIMITER.match(line)
            if m:
                sp.delim = m.group(1)
                continue
        for stmt in sp.feed(line):
            yield ("sql", stmt)
    tail = sp.finish()
    if tail:
        yield ("sql", tail)


_MY_SKIP = [
    # GTID/바이너리 로그 조작은 복제용이고 SUPER 계열 권한이 필요하다 (--set-gtid-purged=OFF 와 같은 효과)
    (re.compile(rb"(/\*!\d*\s*)?SET\s+@@(SESSION\.|GLOBAL\.)?(SQL_LOG_BIN|GTID_PURGED)\b", re.I), "SQL_LOG_BIN/GTID_PURGED"),
]
_MY_REJECT = re.compile(rb"(/\*!\d*\s*)?(USE\s|CREATE\s+(DATABASE|SCHEMA)\b)", re.I)
_MY_DEFINER = re.compile(rb"DEFINER\s*=\s*(`[^`]*`|'[^']*'|[\w.]+)\s*@\s*(`[^`]*`|'[^']*'|[\w.%-]+)", re.I)
# 위 패턴으로 못 바꾼 DEFINER 지정 (주석을 끼우는 등). 남아 있으면 거부한다.
# 문자열·식별자·주석을 걷어낸 "실제 코드"에서 DEFINER 를 찾는다.
# 정규식 하나로 DEFINER 절을 찾으면 `DEFINER#주석\n= root@localhost` 처럼 주석을 끼워 피할 수 있다 (실제로 재현됨).
_MY_CODE_TOKENS = re.compile(
    rb"'(?:\\.|''|[^'\\])*'"          # '문자열'
    rb'|"(?:\\.|""|[^"\\])*"'         # "문자열"
    rb"|`(?:``|[^`])*`"                  # `식별자`
    rb"|--(?:\s[^\n]*|$)|#[^\n]*"        # 줄 주석
    rb"|/\*(?![!+]).*?\*/"               # 일반 블록 주석 (실행되는 /*! */ 는 아님)
    rb"|/\*[!+]\d*|\*/",                 # 버전 주석의 시작/끝 표시만 지우고 내용은 코드로
    re.S,
)
_MY_DEFINER_WORD = re.compile(rb"(?<![\w$])DEFINER(?![\w$])", re.I)
_MY_SECURITY_DEFINER = re.compile(rb"SECURITY\s+DEFINER(?![\w$])", re.I)
_CANON = b"\x00\x01CANON\x01\x00"  # "definer" 단어가 들어가면 안 됨


def _mysql_code(stmt: bytes) -> bytes:
    return _MY_CODE_TOKENS.sub(b" ", stmt)


_MY_DATA = re.compile(rb"(INSERT|REPLACE)\s", re.I)


def mysql_definer(user: str, host: str) -> bytes:
    """검증된 앱 유저/호스트 → DEFINER 절에 넣을 `user`@`host`."""
    if not re.fullmatch(r"[a-z][a-z0-9_]*", user) or not re.fullmatch(r"[0-9.%]+|%|localhost", host):
        raise ValueError("unsafe definer")
    return f"`{user}`@`{host}`".encode()


def mysql_prepare(stmt: bytes, definer: bytes) -> tuple[bytes | None, str | None]:
    """(실행할 문장 또는 None, 건너뛴/고친 이유).

    뷰·트리거·루틴의 DEFINER 는 원래 서버 계정(root@localhost 등)이라 그대로 두면
    권한 상승이 되거나 없는 계정이 된다 → 모두 앱 유저(definer)로 바꿔 쓴다.
    """
    head = strip_leading_comments(stmt)
    for rx, reason in _MY_SKIP:
        if rx.match(head):
            return None, reason
    if _MY_REJECT.match(head):
        raise DumpError(
            "덤프에 USE / CREATE DATABASE 가 있어요. mysqldump 를 --databases·--all-databases 없이 "
            "DB 하나만 지정해서 다시 만들어 주세요."
        )
    if _MY_DATA.match(head):
        return stmt, None  # 데이터 문장은 건드리지 않는다
    if _CANON in stmt:
        raise DumpError("덤프에 허용되지 않는 바이트가 있어요")
    fixed, n = _MY_DEFINER.subn(_CANON, stmt)
    # 바꿔 쓰지 못한 DEFINER 가 실제 코드에 하나라도 남아 있으면 거부 (SQL SECURITY DEFINER 는 정상)
    leftover = _MY_SECURITY_DEFINER.sub(b" ", _mysql_code(fixed))
    if _MY_DEFINER_WORD.search(leftover):
        raise DumpError("해석할 수 없는 DEFINER 지정이 있어요: " + stmt[:200].decode("utf-8", "replace"))
    if n:
        return fixed.replace(_CANON, b"DEFINER=" + definer), "DEFINER → 앱 유저"
    return stmt, None
