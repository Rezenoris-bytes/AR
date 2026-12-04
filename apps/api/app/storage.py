"""Org-namespaced file storage (local disk now; same paths map to S3/Supabase Storage later)."""
import uuid
from pathlib import Path

from app.config import get_settings


def org_path(org_id: uuid.UUID | str, *parts: str) -> str:
    for p in parts:
        if "/" in p or "\\" in p or p in ("", ".", ".."):
            raise ValueError("invalid path part")
    return "/".join(("orgs", str(uuid.UUID(str(org_id))), *parts))


def _abs(rel: str) -> Path:
    root = Path(get_settings().storage_dir).resolve()
    p = (root / rel).resolve()
    if root not in p.parents:
        raise ValueError("path escapes storage root")
    return p


def write_bytes(rel: str, data: bytes) -> None:
    p = _abs(rel)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)


def read_bytes(rel: str) -> bytes:
    return _abs(rel).read_bytes()


def local_path(rel: str) -> Path:
    return _abs(rel)


def assert_org_path(org_id: uuid.UUID, rel: str) -> None:
    """Defence in depth: a tenant may only ever touch files under its own prefix."""
    if not rel.startswith(f"orgs/{org_id}/"):
        raise PermissionError("file belongs to another organisation")
