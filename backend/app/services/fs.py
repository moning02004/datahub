import os
import shutil

from ..schemas import DiskUsage


def disk_usage(path: str) -> DiskUsage | None:
    try:
        u = shutil.disk_usage(path)
    except OSError:
        return None
    return DiskUsage(total_bytes=u.total, used_bytes=u.used, free_bytes=u.free)


def disk_path(data_root: str) -> str:
    """데이터 디스크 사용량을 잴 경로. api 컨테이너에는 /srv 전체가 아니라 사용량 계산에 필요한
    하위 폴더(volumes, backups)만 마운트하므로, 마운트된 하위 폴더가 있으면 그 파일시스템을 잰다."""
    for sub in ("volumes", "backups"):
        p = os.path.join(data_root, sub)
        if os.path.ismount(p):
            return p
    return data_root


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
