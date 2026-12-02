import gzip
import io

import pytest

from app.services.dump_parse import (
    DumpError,
    Splitter,
    mysql_definer,
    mysql_prepare,
    open_lines,
    parse_mysql,
    parse_pg,
    pg_skip_reason,
)


def lines(text: str) -> list[bytes]:
    return io.BytesIO(text.encode()).readlines()


def pg_events(text: str):
    out = []
    for ev in parse_pg(lines(text)):
        out.append((ev[0], ev[1].decode(), b"".join(ev[2]).decode()) if ev[0] == "copy" else (ev[0], ev[1].decode()))
    return out


def my_stmts(text: str) -> list[str]:
    return [ev[1].decode() for ev in parse_mysql(lines(text))]


# ---------------------------------------------------------------- Postgres

PG_DUMP = r"""--
-- PostgreSQL database dump
--
\restrict abc123

SET statement_timeout = 0;
SELECT pg_catalog.set_config('search_path', '', false);

CREATE FUNCTION public.f() RETURNS trigger
    LANGUAGE plpgsql
    AS $_$
BEGIN
  -- 세미콜론; 이 들어간 주석
  NEW.note := 'it''s; fine';

  RETURN NEW;
END;
$_$;

ALTER FUNCTION public.f() OWNER TO bob;

CREATE TABLE public.t (
    id integer NOT NULL,
    "semi;col" text DEFAULT E'a\';b'
);

COPY public.t (id, "semi;col") FROM stdin;
1	a;b
2	\N
\.

/* 블록 /* 중첩 */ 주석; */
GRANT ALL ON TABLE public.t TO alice;
\unrestrict abc123
"""


def test_pg_split_quotes_dollar_copy():
    ev = pg_events(PG_DUMP)
    kinds = [e[0] for e in ev]
    assert kinds == ["sql", "sql", "sql", "sql", "sql", "copy", "sql"]
    assert ev[0][1].endswith("SET statement_timeout = 0")
    assert "it''s; fine" in ev[2][1] and ev[2][1].rstrip().endswith("$_$")
    assert "E'a\\';b'" in ev[4][1]
    assert ev[5][1].startswith("COPY public.t")
    assert ev[5][2] == "1\ta;b\n2\t\\N\n"
    assert ev[6][1].endswith("GRANT ALL ON TABLE public.t TO alice")


def test_pg_skip_rules():
    assert pg_skip_reason(b"-- c\nALTER TABLE public.t OWNER TO bob") == "OWNER TO"
    assert pg_skip_reason(b"GRANT ALL ON TABLE t TO x") == "GRANT/REVOKE"
    assert pg_skip_reason(b"REVOKE ALL ON SCHEMA public FROM PUBLIC") == "GRANT/REVOKE"
    assert pg_skip_reason(b"COMMENT ON EXTENSION plpgsql IS 'x'") == "COMMENT ON EXTENSION"
    assert pg_skip_reason(b"RESET ROLE") == "SET ROLE"
    assert pg_skip_reason(b"SET SESSION AUTHORIZATION postgres") == "SET ROLE"
    assert pg_skip_reason(b"CREATE TABLE grants (id int)") is None
    assert pg_skip_reason(b"ALTER TABLE t ADD COLUMN owner text") is None


@pytest.mark.parametrize("cmd", [r"\! rm -rf /", r"\connect other", r"\copy t from '/etc/passwd'", r"\i /etc/passwd"])
def test_pg_meta_commands_rejected(cmd):
    with pytest.raises(DumpError):
        pg_events(f"SELECT 1;\n{cmd}\n")


def test_pg_backslash_inside_string_is_not_meta():
    ev = pg_events("INSERT INTO t VALUES ('\n\\! not a command\n');\n")
    assert len(ev) == 1 and "\\! not a command" in ev[0][1]


def test_pg_truncated_copy():
    with pytest.raises(DumpError):
        pg_events("COPY t (a) FROM stdin;\n1\n2\n")


def test_pg_unterminated_quote():
    with pytest.raises(DumpError):
        pg_events("INSERT INTO t VALUES ('abc);\n")


def test_pg_dollar_not_tag():
    ev = pg_events("PREPARE p AS SELECT $1; SELECT a$b$c FROM t;\n")
    assert [e[1] for e in ev] == ["PREPARE p AS SELECT $1", "SELECT a$b$c FROM t"]


def test_pg_trailing_statement_without_semicolon():
    assert pg_events("SELECT 1;\nSELECT 2\n") == [("sql", "SELECT 1"), ("sql", "SELECT 2")]


def test_comment_only_tail_is_dropped():
    assert pg_events("SELECT 1;\n-- 끝\n") == [("sql", "SELECT 1")]


# ---------------------------------------------------------------- MySQL

MY_DUMP = r"""-- MySQL dump 10.13
/*!40101 SET @OLD_CHARACTER_SET_CLIENT=@@CHARACTER_SET_CLIENT */;
/*!50503 SET NAMES utf8mb4 */;
SET @@SESSION.SQL_LOG_BIN= 0;
DROP TABLE IF EXISTS `t;x`;
CREATE TABLE `t;x` (
  `id` int NOT NULL, # 해시 주석;
  `s` varchar(10) DEFAULT 'a;b'
);
INSERT INTO `t;x` VALUES (1,'it\'s; ok'),(2,'dq "x;" '''),(3,"a\";b");
DELIMITER ;;
/*!50003 CREATE*/ /*!50017 DEFINER=`root`@`localhost`*/ /*!50003 TRIGGER trg BEFORE INSERT ON `t;x` FOR EACH ROW BEGIN
  SET NEW.s = 'x;y';
END */;;
DELIMITER ;
/*!40101 SET CHARACTER_SET_CLIENT=@OLD_CHARACTER_SET_CLIENT */;
--comment-without-space is code in mysql? no: this is just odd
"""


def test_mysql_split():
    st = my_stmts(MY_DUMP)
    assert st[0].startswith("-- MySQL dump") and st[0].endswith("*/")  # 버전 주석은 코드
    assert st[1] == "/*!50503 SET NAMES utf8mb4 */"
    assert st[2] == "SET @@SESSION.SQL_LOG_BIN= 0"
    assert st[3] == "DROP TABLE IF EXISTS `t;x`"
    assert "'a;b'" in st[4] and st[4].endswith(")")
    assert st[5].startswith("INSERT") and st[5].endswith("(3,\"a\\\";b\")")
    assert "TRIGGER trg" in st[6] and st[6].endswith("END */")
    assert st[7] == "/*!40101 SET CHARACTER_SET_CLIENT=@OLD_CHARACTER_SET_CLIENT */"
    assert st[8].startswith("--comment-without-space")  # mysql 에서 "--" 뒤에 공백이 없으면 주석이 아님
    assert len(st) == 9


D = b"`app`@`10.0.0.%`"


def test_mysql_prepare():
    assert mysql_prepare(b"SET @@SESSION.SQL_LOG_BIN= 0", D)[0] is None
    assert mysql_prepare(b"/*!80000 SET @@GLOBAL.GTID_PURGED=/*!80000 '+'*/ 'abc'*/", D)[0] is None
    stmt, reason = mysql_prepare(b"/*!50003 CREATE*/ /*!50017 DEFINER=`root`@`localhost`*/ /*!50003 TRIGGER x */", D)
    assert stmt == b"/*!50003 CREATE*/ /*!50017 DEFINER=`app`@`10.0.0.%`*/ /*!50003 TRIGGER x */"
    assert reason == "DEFINER → 앱 유저"
    stmt, _ = mysql_prepare(b"CREATE DEFINER = 'root' @ 'localhost' PROCEDURE p() SQL SECURITY DEFINER SELECT 1", D)
    assert stmt == b"CREATE DEFINER=`app`@`10.0.0.%` PROCEDURE p() SQL SECURITY DEFINER SELECT 1"
    stmt, reason = mysql_prepare(b"INSERT INTO t VALUES ('DEFINER=`a`@`b`')", D)
    assert stmt == b"INSERT INTO t VALUES ('DEFINER=`a`@`b`')" and reason is None  # 데이터는 건드리지 않는다
    for bad in (b"USE `other`", b"CREATE DATABASE x", b"/*!40000 CREATE DATABASE IF NOT EXISTS `x` */"):
        with pytest.raises(DumpError):
            mysql_prepare(b"-- c\n" + bad, D)


def test_mysql_definer_bypass_rejected():
    # 주석을 끼워 정규식을 피하려는 DEFINER 는 거부 (root 로 SQL SECURITY DEFINER 루틴을 만드는 권한 상승 방지)
    with pytest.raises(DumpError):
        mysql_prepare(b"CREATE DEFINER/**/=root@localhost PROCEDURE p() SELECT 1", D)


def test_splitter_custom_delimiter_multichar():
    sp = Splitter("mysql")
    sp.delim = b"$$"
    assert sp.feed(b"CREATE PROCEDURE p() BEGIN SELECT 1; END$$\n") == [b"CREATE PROCEDURE p() BEGIN SELECT 1; END"]


# ---------------------------------------------------------------- 입력 형식

def test_open_lines_gzip_and_plain():
    raw = b"SELECT 1;\nSELECT 2;\n"
    assert list(open_lines(io.BytesIO(raw))) == [b"SELECT 1;\n", b"SELECT 2;\n"]
    assert list(open_lines(io.BytesIO(gzip.compress(raw)))) == [b"SELECT 1;\n", b"SELECT 2;\n"]


@pytest.mark.parametrize("head", [b"PGDMP\x01\x0e", b"PK\x03\x04xxxx"])
def test_open_lines_rejects_unsupported(head):
    with pytest.raises(DumpError):
        open_lines(io.BytesIO(head))
    with pytest.raises(DumpError):
        open_lines(io.BytesIO(gzip.compress(head)))


def test_mysql_definer_validation():
    assert mysql_definer("my_app", "10.0.0.%") == b"`my_app`@`10.0.0.%`"
    with pytest.raises(ValueError):
        mysql_definer("x`", "%")


@pytest.mark.parametrize("stmt", [
    b"CREATE DEFINER#x\n=`root`@`localhost` PROCEDURE p() SQL SECURITY DEFINER SELECT 1",   # 실제로 재현된 우회
    b"CREATE DEFINER-- x\n=`ghost`@`10.0.0.%` PROCEDURE p() SELECT 1",                      # 다른 앱 소유자로
    b"CREATE /*!50017 DEFINER*/ = root@localhost PROCEDURE p() SELECT 1",
    b"CREATE DEFINER /* a */ /* b */ = root@localhost VIEW v AS SELECT 1",
    b"/*!50003 CREATE*/ /*!50017 DEFINER /*x*/=`root`@`localhost`*/ /*!50003 TRIGGER t BEFORE INSERT ON a FOR EACH ROW SET @x=1 */",
])
def test_mysql_definer_comment_bypass_rejected(stmt):
    with pytest.raises(DumpError):
        mysql_prepare(stmt, D)


def test_mysql_definer_word_in_strings_and_security_clause_is_fine():
    stmt, _ = mysql_prepare(b"CREATE DEFINER=`root`@`%` PROCEDURE p() SQL SECURITY DEFINER SELECT 'DEFINER = x', `definer` FROM t", D)
    assert stmt.startswith(b"CREATE DEFINER=`app`@`10.0.0.%` PROCEDURE")
    assert mysql_prepare(b"CREATE VIEW v AS SELECT 1", D) == (b"CREATE VIEW v AS SELECT 1", None)
    with pytest.raises(DumpError):
        mysql_prepare(b"CREATE VIEW v AS SELECT 1 /* \x00\x01CANON\x01\x00 */", D)


@pytest.mark.parametrize("stmt", [b"ALTER ROLE app PASSWORD 'x'", b"ALTER USER app SET search_path = evil", b"CREATE ROLE x SUPERUSER",
                                  b"DROP DATABASE other", b"ALTER DATABASE app SET search_path = evil", b"REASSIGN OWNED BY a TO b", b"ALTER SYSTEM SET x = 1"])
def test_pg_role_and_database_statements_rejected(stmt):
    with pytest.raises(DumpError):
        pg_skip_reason(b"-- c\n" + stmt)
