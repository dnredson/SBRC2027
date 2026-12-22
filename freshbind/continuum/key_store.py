"""Optional per-user credential for FreshBind on Linux. Never executes file contents."""
import os
from pathlib import Path
import stat
import tempfile

ENV = "FRESHBIND_ANTHROPIC_API_KEY"


class KeyProblem(ValueError):
    pass


def location():
    return Path.home() / ".config" / "freshbind" / "anthropic.key"


def valid(value):
    # A raw value, not an export command, JSON document or .env file.
    if not value or len(value) > 4096 or not value.startswith("sk-ant-") or any(
            not (33 <= ord(c) <= 126) for c in value):
        raise KeyProblem("expected one Anthropic key, without quotes, spaces or shell commands")
    return value


def check_directory(folder):
    st = folder.lstat()
    if (not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid()
            or stat.S_IMODE(st.st_mode) != 0o700):
        raise KeyProblem("expected a private, user-owned directory with mode 0700")


def load_file():
    path = location()
    check_directory(path.parent)
    fd = os.open(str(path), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as f:
        st = os.fstat(f.fileno())
        if (not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid()
                or st.st_nlink != 1 or stat.S_IMODE(st.st_mode) != 0o600):
            raise KeyProblem("expected a private, user-owned regular file with mode 0600")
        raw = f.read(4098)
    try:
        value = raw.decode("ascii")
    except UnicodeDecodeError:
        raise KeyProblem("invalid credential format") from None
    return valid(value[:-1] if value.endswith("\n") else value)


def save(value, replace=False):
    value = valid(value)
    path = location()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    check_directory(path.parent)
    fd, name = tempfile.mkstemp(prefix=".new-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as f:
            os.fchmod(f.fileno(), 0o600)
            f.write((value + "\n").encode("ascii"))
            f.flush()
            os.fsync(f.fileno())
        if replace:
            os.replace(name, str(path))
        else:
            try:
                os.link(name, str(path))
            except FileExistsError:
                raise KeyProblem("key already exists; use save --replace to rotate") from None
    finally:
        try:
            os.unlink(name)
        except FileNotFoundError:
            pass
