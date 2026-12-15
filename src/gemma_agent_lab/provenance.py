"""SHA256 manifests of explicitly selected files, containing metadata only."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import stat
from typing import Iterable

from .validation import ValidationError


_SENSITIVE_NAMES = {"credentials", "credentials.json", "kaggle.json", "secrets.json", "id_rsa", "id_ed25519"}


def _is_link(path: Path) -> bool:
    # Windows junctions are reparse points, but is_symlink() alone misses them.
    metadata = path.lstat()
    return stat.S_ISLNK(metadata.st_mode) or bool(
        getattr(metadata, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    )


def manifest_files(root: str | Path, paths: Iterable[str | Path]) -> dict:
    """Hash explicit relative files under root; reject hidden, sensitive, or escaping paths.

    No recursion, absolute root paths, file contents, or environment values appear
    in the returned manifest. This is a provenance aid, not a privacy classifier.
    """
    # abspath normalizes lexically without requiring a Windows directory handle.
    # Reject links/reparse points explicitly below rather than silently resolving.
    root = Path(os.path.abspath(root))
    if not root.is_dir():
        raise ValidationError("manifest root must be a directory")
    if _is_link(root):
        raise ValidationError("manifest root must not be a symlink or reparse point")
    files = []
    seen: set[str] = set()
    for raw_path in paths:
        relative = Path(raw_path)
        if relative.anchor or not relative.parts or ".." in relative.parts:
            raise ValidationError("manifest paths must be relative files without '..'")
        for part in relative.parts:
            name = part.lower()
            if name.startswith(".") or name in _SENSITIVE_NAMES or name.endswith((".pem", ".key", ".p12", ".pfx")):
                raise ValidationError(f"refusing hidden or potentially sensitive manifest path: {relative}")
        candidate = root / relative
        current = candidate
        while current != root:
            if _is_link(current):
                raise ValidationError(f"manifest paths must not contain symlinks: {relative}")
            current = current.parent
        if not candidate.is_relative_to(root) or not candidate.is_file():
            raise ValidationError(f"manifest input must be a file under root: {relative}")
        name = candidate.relative_to(root).as_posix()
        canonical = name.casefold() if os.name == "nt" else name
        if canonical in seen:
            raise ValidationError(f"duplicate manifest file: {name}")
        seen.add(canonical)
        before = candidate.stat()
        digest = hashlib.sha256()
        with candidate.open("rb") as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(chunk)
        after = candidate.stat()
        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            raise ValidationError(f"file changed while hashing: {name}")
        files.append({"path": name, "size_bytes": after.st_size, "sha256": digest.hexdigest()})
    if not files:
        raise ValidationError("manifest requires at least one explicit file")
    return {"schema_version": 1, "algorithm": "sha256", "files": sorted(files, key=lambda entry: entry["path"])}
