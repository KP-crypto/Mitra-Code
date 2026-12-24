"""Only these operations touch project files. Never import project code."""
from . import windows
import difflib
import hashlib
import json
import os
import re
import stat
import time
from contextlib import contextmanager
from pathlib import Path

EXT = {".py", ".md", ".rst", ".txt", ".toml", ".js", ".ts", ".css", ".html",
       ".json", ".java", ".sql", ".feature", ".go", ".rs", ".cpp", ".c", ".h"}
SKIP = {"node_modules", "build", "dist", "venv", "__pycache__", "target", "vendor"}
SECRET = re.compile(r"(?i)(?:password|api[_-]?key|secret|token|authorization)\s*['\"]?\s*[:=].*|(?:sk-|ghp_|glpat-)[\w-]{8,}|-----BEGIN .*PRIVATE KEY-----[\s\S]*")


def clean(text):
    return SECRET.sub("[REDACTED]", re.sub(r"\r(?!\n)|[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]", "?", str(text)))


def validate(name):
    parts = name.split("/")
    if (len(name) > 240 or len(parts) > 14 or Path(name).suffix.lower() not in EXT
            or any(not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*", p)
                   or re.fullmatch(r"(con|nul|aux|prn|com[0-9]|lpt[0-9])", p.split(".")[0], re.I)
                   or p.lower() in SKIP or p.endswith(".") for p in parts)
            or re.search("credential|password|secret|private_key|id_rsa|conftest_hook", name, re.I)):
        raise PermissionError(name)
    return parts


@contextmanager
def parent(root, name, create=False):
    parts = validate(name)
    flags = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY
    fd = os.open(root, flags)
    try:
        for part in parts[:-1]:
            if create:
                try:
                    os.mkdir(part, 0o700, dir_fd=fd)
                except FileExistsError:
                    pass
            nxt = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = nxt
        yield fd, parts[-1]
    finally:
        os.close(fd)


def read_at(fd, leaf):
    with os.fdopen(os.open(leaf, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                           dir_fd=fd), "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 64000:
            raise PermissionError(leaf)
        data = stream.read(64001)
        if len(data) > 64000 or b"\0" in data:
            raise PermissionError(leaf)
        return data.decode()


def snapshot(root):
    files = {}
    total = 0
    for base, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d.lower() not in SKIP
                         and not (os.name == "nt" and windows.reparse(Path(base) / d)))
        for leaf in sorted(names):
            name = (Path(base) / leaf).relative_to(root).as_posix()
            try:
                if os.name == "nt":
                    data = windows.read(windows.target(root, validate(name)))
                else:
                    with parent(root, name) as pair:
                        data = read_at(*pair)
                if clean(data) == data:
                    files[name] = data
                    total += len(data)
            except (OSError, UnicodeError):
                continue
            if len(files) > 5000 or total > 20000000:
                raise ValueError("Use a smaller project directory")
    return files


def digest(files):
    return hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()


def change(root, name, before, after, confirm):
    validate(name)
    if before == after or (after is not None and
                           (len(after.encode()) > 64000 or clean(after) != after)):
        raise ValueError("Empty change, oversized file or sensitive text")
    diff = "".join(difflib.unified_diff((before or "").splitlines(True),
                                       (after or "").splitlines(True), name, name))
    action = "DELETE permanently" if after is None else "Write"
    start = time.monotonic()
    if not confirm(f"{diff}\n{action} {root / name}") or time.monotonic() - start > 120:
        raise PermissionError("Approval denied or expired")
    if os.name == "nt":
        return windows.write(root, validate(name), before, after)
    with parent(root, name, create=before is None) as (fd, leaf):
        if before is None:
            flags = os.O_WRONLY | os.O_EXCL | os.O_CREAT | os.O_NOFOLLOW
            with os.fdopen(os.open(leaf, flags, 0o600, dir_fd=fd), "wb") as f:
                f.write(after.encode())
            return
        if read_at(fd, leaf) != before:
            raise PermissionError("Stale file")
        if after is None:
            os.unlink(leaf, dir_fd=fd)
            return
        tmp = ".mitra-" + os.urandom(16).hex()
        mode = os.stat(leaf, dir_fd=fd, follow_symlinks=False).st_mode & 0o700
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_EXCL | os.O_CREAT, mode, dir_fd=fd), "wb") as f:
            f.write(after.encode())
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, leaf, src_dir_fd=fd, dst_dir_fd=fd)


from .runner import execute  # fixed command broker


def test_project(files, command="unittest", packages=()):
    for name in files:
        validate(name)
    return execute(files, command, packages, clean)
