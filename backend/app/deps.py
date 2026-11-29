from fastapi import Header


async def current_actor(x_forwarded_user: str | None = Header(default=None)) -> str:
    """SSO(리버스 프록시 forward-auth)가 넣어주는 사용자 헤더.
    TODO(next): 프록시에서만 오는 요청인지 검증 (공유 시크릿 헤더 또는 네트워크 제한)."""
    return x_forwarded_user or "admin"
