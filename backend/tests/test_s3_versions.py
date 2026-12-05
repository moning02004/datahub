"""s3_admin 버저닝 함수 (boto3 클라이언트는 가짜). 실제 RustFS 1.0.7 동작은 모듈 설명 참고."""

from datetime import UTC, datetime

import pytest

from app.config import get_settings
from app.services import s3_admin

T = [datetime(2026, 12, d, tzinfo=UTC) for d in range(1, 6)]


class FakeClient:
    def __init__(self, pages=None):
        self.pages = pages or []
        self.calls = []

    def list_object_versions(self, **kw):
        self.calls.append(("list", kw))
        return self.pages.pop(0)

    def put_bucket_versioning(self, **kw):
        self.calls.append(("versioning", kw["VersioningConfiguration"]["Status"]))

    def put_bucket_lifecycle_configuration(self, **kw):
        self.calls.append(("lifecycle", kw["LifecycleConfiguration"]["Rules"][0]))

    def delete_bucket_lifecycle(self, **kw):
        self.calls.append(("lifecycle_delete", kw["Bucket"]))
        if getattr(self, "no_lifecycle", False):
            from botocore.exceptions import ClientError
            raise ClientError({"Error": {"Code": "NoSuchLifecycleConfiguration"}}, "DeleteBucketLifecycle")

    def delete_object(self, **kw):
        self.calls.append(("delete", kw.get("VersionId")))


@pytest.fixture
def fake(monkeypatch):
    def use(pages=None):
        c = FakeClient(pages)
        monkeypatch.setattr(s3_admin, "client", lambda: c)
        return c
    return use


def test_object_versions_filters_other_keys_and_orders(fake):
    fake([{"Versions": [
        {"Key": "a.txt", "VersionId": "v1", "Size": 1, "LastModified": T[0], "IsLatest": False},
        {"Key": "a.txt.bak", "VersionId": "x", "Size": 9, "LastModified": T[4], "IsLatest": True},  # Prefix 로 섞인 다른 파일
        {"Key": "a.txt", "VersionId": "v2", "Size": 2, "LastModified": T[1], "IsLatest": False}],
        "DeleteMarkers": [{"Key": "a.txt", "VersionId": "m", "LastModified": T[2], "IsLatest": True}]}])
    vs = s3_admin.object_versions("b", "a.txt")
    assert [(v["version_id"], v["delete_marker"]) for v in vs] == [("m", True), ("v2", False), ("v1", False)]


def test_deleted_objects_only_latest_markers_and_paginates(fake):
    c = fake([
        {"DeleteMarkers": [{"Key": "d/x", "VersionId": "m1", "LastModified": T[1], "IsLatest": True},
                           {"Key": "d/y", "VersionId": "m2", "LastModified": T[0], "IsLatest": False}],  # 되살린 뒤 다시 쓴 파일
         "IsTruncated": True, "NextKeyMarker": "d/y", "NextVersionIdMarker": "m2"},
        {"DeleteMarkers": [{"Key": "d/z", "VersionId": "m3", "LastModified": T[3], "IsLatest": True}]}])
    r = s3_admin.deleted_objects("b", "d/")
    assert [o["key"] for o in r["objects"]] == ["d/z", "d/x"] and r["truncated"] is False
    assert c.calls[0][1]["Delimiter"] == "/" and c.calls[1][1]["KeyMarker"] == "d/y"


def test_undelete_removes_latest_marker_only(fake):
    c = fake([{"DeleteMarkers": [{"Key": "k", "VersionId": "m", "LastModified": T[1], "IsLatest": True}],
               "Versions": [{"Key": "k", "VersionId": "v", "Size": 1, "LastModified": T[0], "IsLatest": False}]}])
    s3_admin.undelete("b", "k")
    assert ("delete", "m") in c.calls
    fake([{"Versions": [{"Key": "k", "VersionId": "v", "Size": 1, "LastModified": T[0], "IsLatest": True}]}])
    with pytest.raises(s3_admin.ObjectNotFound):  # 지워진 파일이 아니면 아무것도 지우지 않는다
        s3_admin.undelete("b", "k")


def test_enable_versioning_sets_retention_rule(fake, monkeypatch):
    c = fake()
    s3_admin.enable_versioning("b")
    rule = dict(c.calls)["lifecycle"]
    assert c.calls[0] == ("versioning", "Enabled")
    assert rule["NoncurrentVersionExpiration"] == {"NoncurrentDays": 30} and rule["Filter"] == {"Prefix": ""}
    monkeypatch.setattr(get_settings(), "bucket_version_days", 0)  # 0 = 계속 보관 → 규칙 없음
    c = fake()
    s3_admin.enable_versioning("b")  # 예전 규칙은 지운다
    assert c.calls == [("versioning", "Enabled"), ("lifecycle_delete", "b")]
    c = fake()
    c.no_lifecycle = True  # 규칙이 원래 없어도 성공
    s3_admin.enable_versioning("b")
