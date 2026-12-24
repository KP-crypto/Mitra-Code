"""Windows path handling. Reject junctions, device names and hard-linked files."""
import os
import stat
import tempfile
from pathlib import Path


def reparse(path):
    return bool(getattr(path.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def target(root, parts, create=False):
    root = Path(root)
    current = root
    for index, part in enumerate(parts):
        current /= part
        if not current.exists() and not current.is_symlink():
            if create and index < len(parts) - 1:
                current.mkdir()
            else:
                continue
        if reparse(current) or not current.resolve().is_relative_to(root.resolve()):
            raise PermissionError("Unsafe Windows path")
    return current


def read(path):
    info = path.lstat()
    if (reparse(path) or not stat.S_ISREG(info.st_mode) or
            info.st_nlink != 1 or info.st_size > 64000):
        raise PermissionError(path)
    with path.open("rb") as f:
        if not os.path.samestat(info, os.fstat(f.fileno())):
            raise PermissionError("File changed while opening")
        data = f.read(64001)
    if len(data) > 64000 or b"\0" in data:
        raise PermissionError(path)
    return data.decode()


def write(root, parts, before, after):
    path = target(root, parts, before is None)
    if before is not None and read(path) != before:
        raise PermissionError("Stale file")
    if after is None:
        path.unlink()
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        f.write(after.encode())
        f.flush()
        os.fsync(f.fileno())
    try:
        target(root, parts)
        if before is None:
            tmp.rename(path)  # Windows rename refuses to overwrite.
        else:
            if read(path) != before:
                raise PermissionError("File changed during edit")
            tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)
