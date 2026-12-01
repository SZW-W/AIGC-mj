import uuid
from pathlib import Path

from ..config import settings


def project_dir(project_id: int, module: str) -> Path:
    path = settings.STORAGE_DIR / "projects" / str(project_id) / module
    path.mkdir(parents=True, exist_ok=True)
    return path


def save_bytes(project_id: int, module: str, content: bytes, ext: str) -> tuple[Path, str]:
    folder = project_dir(project_id, module)
    filename = f"{uuid.uuid4().hex}.{ext.lstrip('.')}"
    path = folder / filename
    path.write_bytes(content)
    rel = path.relative_to(settings.STORAGE_DIR).as_posix()
    return path, f"/files/{rel}"


def absolute_url(rel_url: str) -> str:
    if not rel_url:
        return ""
    if rel_url.startswith("http"):
        return rel_url
    return f"{settings.PUBLIC_BASE_URL}{rel_url}"


def local_path_from_url(url: str) -> Path | None:
    if not url or url.startswith("http"):
        return None
    prefix = "/files/"
    if not url.startswith(prefix):
        return None
    return settings.STORAGE_DIR / url[len(prefix):]
