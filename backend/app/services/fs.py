import os
import shutil

from ..schemas import DiskUsage


def disk_usage(path: str) -> DiskUsage | None:
    try:
        u = shutil.disk_usage(path)
    except OSError:
        return None
    return DiskUsage(total_bytes=u.total, used_bytes=u.used, free_bytes=u.free)


def dir_size(path: str) -> int:
    """TODO(next): 큰 디렉터리는 느림 → 주기적 계산 후 캐시."""
    total = 0
    for root, _dirs, files in os.walk(path, onerror=lambda _e: None):
        for f in files:
            try:
                total += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
    return total
