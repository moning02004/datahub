import pytest

from app.deps import current_actor
from app.main import app


@pytest.fixture(autouse=True)
def logged_in(request):
    """기본은 로그인한 상태로 테스트한다. 인증 자체를 테스트할 땐 @pytest.mark.no_login."""
    if request.node.get_closest_marker("no_login"):
        yield
        return
    app.dependency_overrides[current_actor] = lambda: "tester"
    yield
    app.dependency_overrides.pop(current_actor, None)


def pytest_configure(config):
    config.addinivalue_line("markers", "no_login: 로그인 우회 없이 실행")
