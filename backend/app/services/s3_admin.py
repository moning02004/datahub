"""RustFS(S3 호환) 조작.

- 버킷 생성/삭제/용량: 표준 S3 API(boto3)로 가능 → 구현됨
- 액세스 키: RustFS 관리 API (MinIO 호환 `/rustfs/admin/v3/*`, SigV4 서명, 평문 JSON) — RustFS 1.0.7 에서 확인
  루트 계정의 "서비스 계정"에 인라인 정책을 붙여 발급한다 → 정책 범위(앱 버킷, 객체 단위 동작)만 허용됨
boto3 는 동기 라이브러리라 라우터에서 run_in_threadpool 로 호출한다.
"""

from functools import lru_cache

import hashlib
import json
import time
from urllib.parse import quote, urlencode
from datetime import UTC, datetime, timedelta

import boto3
import httpx
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest
from botocore.config import Config
from botocore.credentials import Credentials
from botocore.exceptions import ClientError

from ..config import get_settings
from .errors import ResourceExists


@lru_cache
def client():
    return _make_client(get_settings().s3_endpoint)


@lru_cache
def quick_client():
    """화면 조회용(상태·버킷 목록·사용량): 짧은 시간 제한, 재시도 없음. RustFS 가 멈추면 빨리 포기한다."""
    s = get_settings()
    return _make_client(s.s3_endpoint, read_timeout=s.external_timeout, attempts=1)


@lru_cache
def public_client():
    """서명 URL 전용. 서명에 호스트가 들어가므로 외부에서 접속할 주소로 만든다 (네트워크 호출 없음)."""
    return _make_client(get_settings().s3_public_url)


def _make_client(endpoint: str, read_timeout: float = 15, attempts: int = 2):
    """read_timeout 은 소켓 읽기·쓰기 한 번의 제한 (업로드 분할 하나를 보내고 응답을 기다리는 시간 포함)."""
    s = get_settings()
    return boto3.client(
        "s3",
        endpoint_url=endpoint,
        region_name=s.s3_region,
        aws_access_key_id=s.rustfs_root_user,
        aws_secret_access_key=s.rustfs_root_password,
        config=Config(s3={"addressing_style": "path"}, signature_version="s3v4", retries={"total_max_attempts": attempts}, connect_timeout=3, read_timeout=read_timeout),
    )


def ping() -> bool:
    try:
        quick_client().list_buckets()
        return True
    except Exception:
        return False


def list_buckets() -> list[str]:
    return [b["Name"] for b in quick_client().list_buckets().get("Buckets", [])]


def bucket_usage(bucket: str, deadline: float | None = None) -> tuple[int, int]:
    """(bytes, objects). 객체 전체를 나열하므로 큰 버킷에선 느리다.
    deadline(time.monotonic 기준)을 넘기면 TimeoutError — 호출한 쪽이 기다리기를 포기해도
    스레드가 큰 버킷을 끝까지 나열하며 스레드 풀을 붙잡지 않게 한다.
    TODO(next): 캐시 + 백그라운드 갱신, 또는 RustFS 지표/관리 API 사용."""
    if deadline is None:
        deadline = time.monotonic() + get_settings().external_timeout
    size = count = 0
    for page in quick_client().get_paginator("list_objects_v2").paginate(Bucket=bucket):
        if time.monotonic() > deadline:
            raise TimeoutError(f"bucket_usage {bucket}")
        for obj in page.get("Contents", []):
            size += obj["Size"]
            count += 1
    return size, count


def bucket_exists(bucket: str) -> bool:
    """버킷이 이미 있으면 True (남의 소유라 403 이어도 True)."""
    try:
        client().head_bucket(Bucket=bucket)
        return True
    except ClientError as e:
        code = str(e.response.get("Error", {}).get("Code"))
        if code in ("404", "NoSuchBucket", "NotFound"):
            return False
        if code in ("403", "AccessDenied", "Forbidden"):
            return True
        raise


def create_bucket(bucket: str, versioning: bool = False) -> None:
    """새 버킷. 이미 있으면 ResourceExists — RustFS 는 내 버킷의 CreateBucket 을 성공 처리하므로
    먼저 확인하지 않으면 남의(다른 앱의) 버킷을 내가 만든 것으로 알고 실패 시 지워 버린다.
    (확인과 생성 사이의 경쟁은 locks.provisioning 이 막는다)"""
    if bucket_exists(bucket):
        raise ResourceExists(f"버킷 {bucket} 이(가) 이미 있어요")
    client().create_bucket(Bucket=bucket)
    if versioning:
        client().put_bucket_versioning(Bucket=bucket, VersioningConfiguration={"Status": "Enabled"})


def delete_bucket(bucket: str) -> None:
    client().delete_bucket(Bucket=bucket)  # 비어 있을 때만 성공


def public_read_policy(bucket: str) -> str:
    """익명 GetObject 만 허용 (목록 조회·쓰기는 불가). RustFS 에서 동작 확인함."""
    return json.dumps({
        "Version": "2012-10-17",
        "Statement": [{
            "Effect": "Allow", "Principal": {"AWS": ["*"]},
            "Action": ["s3:GetObject"], "Resource": [f"arn:aws:s3:::{bucket}/*"],
        }],
    })


def set_public_read(bucket: str, public: bool) -> None:
    if public:
        client().put_bucket_policy(Bucket=bucket, Policy=public_read_policy(bucket))
    else:
        try:
            client().delete_bucket_policy(Bucket=bucket)
        except ClientError as e:
            if e.response.get("Error", {}).get("Code") not in ("NoSuchBucketPolicy", "NoSuchPolicy"):
                raise


def public_url(bucket: str) -> str:
    return f"{get_settings().s3_public_url}/{bucket}"


def list_objects(bucket: str, prefix: str = "", limit: int = 200) -> list[dict]:
    r = client().list_objects_v2(Bucket=bucket, Prefix=prefix, MaxKeys=limit)
    return [{"key": o["Key"], "size": o["Size"], "last_modified": o["LastModified"]} for o in r.get("Contents", [])]


def browse(bucket: str, prefix: str = "", token: str | None = None, limit: int = 200) -> dict:
    """폴더처럼 보기: prefix 바로 아래의 '폴더'(공통 접두어)와 파일. 많으면 next_token 으로 이어서."""
    params = {"Bucket": bucket, "Prefix": prefix, "Delimiter": "/", "MaxKeys": limit}
    if token:
        params["ContinuationToken"] = token
    r = client().list_objects_v2(**params)
    return {
        "prefixes": [p["Prefix"] for p in r.get("CommonPrefixes", [])],
        "objects": [{"key": o["Key"], "size": o["Size"], "last_modified": o["LastModified"]}
                    for o in r.get("Contents", []) if o["Key"] != prefix],  # 폴더 표시용 빈 객체 제외
        "next_token": r.get("NextContinuationToken") if r.get("IsTruncated") else None,
    }


def upload_file(bucket: str, key: str, path: str, content_type: str | None) -> None:
    """로컬 임시 파일을 올린다 (크면 boto3 가 알아서 분할 업로드)."""
    extra = {"ContentType": content_type} if content_type else None
    client().upload_file(path, bucket, key, ExtraArgs=extra)


def delete_object(bucket: str, key: str) -> None:
    client().delete_object(Bucket=bucket, Key=key)


def object_exists(bucket: str, key: str) -> bool:
    try:
        client().head_object(Bucket=bucket, Key=key)
        return True
    except ClientError as e:
        if e.response.get("Error", {}).get("Code") in ("404", "NoSuchKey", "NotFound"):
            return False
        raise


class ObjectNotFound(Exception):
    pass


def presign_get(bucket: str, key: str, expires: int, download: bool = False) -> tuple[str, datetime]:
    """비공개 객체를 잠깐 공개하는 서명 URL. 객체가 없으면 ObjectNotFound."""
    try:
        client().head_object(Bucket=bucket, Key=key)
    except ClientError as e:
        if e.response.get("Error", {}).get("Code") in ("404", "NoSuchKey", "NotFound"):
            raise ObjectNotFound(key) from e
        raise
    params = {"Bucket": bucket, "Key": key}
    if download:
        name = key.rsplit("/", 1)[-1]
        ascii_name = name.encode("ascii", "replace").decode().replace('"', "").replace("?", "_") or "download"
        # RFC 6266/5987: 한글 등 비ASCII 파일명은 filename* 로
        params["ResponseContentDisposition"] = f'attachment; filename="{ascii_name}"; filename*=UTF-8\'\'{quote(name)}'
    url = public_client().generate_presigned_url("get_object", Params=params, ExpiresIn=expires)
    return url, datetime.now(UTC) + timedelta(seconds=expires)


# 앱 키에 줄 동작. s3:* 는 버킷 정책 변경·버킷 삭제까지 허용하므로 쓰지 않는다 (RustFS 에서 확인함).
_ACTIONS = {
    "ro": ["s3:GetObject", "s3:GetObjectVersion", "s3:ListBucket", "s3:ListBucketVersions", "s3:GetBucketLocation"],
    "wo": ["s3:PutObject", "s3:AbortMultipartUpload", "s3:ListMultipartUploadParts", "s3:GetBucketLocation"],
}
_ACTIONS["rw"] = sorted(set(_ACTIONS["ro"] + _ACTIONS["wo"] + [
    "s3:DeleteObject", "s3:DeleteObjectVersion", "s3:ListBucketMultipartUploads",
]))


def key_policy(buckets: list[str], permission: str) -> dict:
    if permission not in _ACTIONS or not buckets:
        raise ValueError("invalid key scope")
    resources = [r for b in buckets for r in (f"arn:aws:s3:::{b}", f"arn:aws:s3:::{b}/*")]
    return {"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Action": _ACTIONS[permission], "Resource": resources}]}


def _admin(method: str, path: str, params: dict | None = None, body: dict | None = None) -> dict:
    s = get_settings()
    url = f"{s.s3_endpoint.rstrip('/')}/rustfs/admin/v3/{path}"
    if params:
        url += "?" + urlencode(params)
    data = json.dumps(body).encode() if body is not None else b""
    req = AWSRequest(method=method, url=url, data=data, headers={"x-amz-content-sha256": hashlib.sha256(data).hexdigest()})
    SigV4Auth(Credentials(s.rustfs_root_user, s.rustfs_root_password), "s3", s.s3_region).add_auth(req)
    r = httpx.request(method, url, content=data, headers=dict(req.headers), timeout=httpx.Timeout(s.external_timeout * 2, connect=3))
    if r.status_code >= 300:
        raise RuntimeError(f"RustFS admin {path}: HTTP {r.status_code} {r.text[:200]}")
    return r.json() if r.content else {}


def issue_bucket_key(buckets: list[str], name: str, permission: str) -> tuple[str, str]:
    """앱 버킷들 전용 액세스 키 발급 → (access_key_id, secret). 시크릿은 저장하지 않는다."""
    body = {"policy": json.dumps(key_policy(buckets, permission)), "name": name[:32],
            "description": f"data-console {permission} {','.join(buckets)}"[:256], "accessKey": "", "secretKey": ""}
    c = _admin("PUT", "add-service-accounts", body=body)["credentials"]
    return c["accessKey"], c["secretKey"]


def revoke_key(access_key_id: str) -> None:
    _admin("DELETE", "delete-service-accounts", params={"accessKey": access_key_id})


def list_keys() -> list[dict]:
    return _admin("GET", "list-service-accounts").get("accounts", [])
