import pytest

from app.services import naming


@pytest.mark.parametrize("name", ["ghost", "my-app", "n8n", "a1"])
def test_valid_names(name):
    assert naming.validate_name(name) == name


@pytest.mark.parametrize("name", ["Ghost", "1app", "a", "x;drop", "app_name", "a" * 33, "앱"])
def test_invalid_names(name):
    with pytest.raises(ValueError):
        naming.validate_name(name)


def test_derived_names():
    assert naming.db_name("my-app") == "my_app"
    assert naming.bucket_name("my-app") == "my-app-files"
    assert naming.bucket_name("my-app", "public") == "my-app-public"
    for bad in ("", "-a", "a-", "a--b", "A", "a_b"):
        with pytest.raises(ValueError):
            naming.bucket_name("my-app", bad)
    assert naming.pg_ident("my_app") == '"my_app"'


def test_password_charset():
    pw = naming.new_password()
    assert len(pw) == 32 and pw.isalnum()


def test_unsafe_host_pattern():
    with pytest.raises(ValueError):
        naming.mysql_host("10.0.0.%'; DROP")
