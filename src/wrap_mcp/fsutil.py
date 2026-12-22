"""Private runtime directories and atomic 0600 writes for files with secrets."""

from __future__ import annotations

import contextlib
import fcntl
import grp
import os
import pwd
import stat
import tempfile
from collections.abc import Callable, Mapping
from pathlib import Path

from wrap_mcp.errors import WrapError

SHM_DIR = Path("/dev/shm")
RUN_USER_FMT = "/run/user/{uid}"


def trusted_owners() -> set[int]:
    """Users whose files we trust: root, ourselves and the owner of ``/``.

    The owner of ``/`` is root everywhere except inside a user namespace
    without a root mapping, where root-owned files show up under another uid.
    """
    owners = {0, os.getuid()}
    with contextlib.suppress(OSError):
        owners.add(os.stat("/").st_uid)
    return owners


def _private_group(gid: int) -> bool:
    """True for our own user-private group (Ubuntu: umask 002, group = user name)."""
    try:
        user = pwd.getpwuid(os.getuid())
        group = grp.getgrgid(gid)
    except KeyError:
        return False
    return gid == user.pw_gid and group.gr_name == user.pw_name and set(group.gr_mem) <= {user.pw_name}


def untrusted_reason(st: os.stat_result) -> str | None:
    """Why somebody else could have written this file or directory, or ``None``."""
    if st.st_uid not in trusted_owners():
        return f"należy do innego użytkownika (uid {st.st_uid})"
    if st.st_mode & 0o002:
        return f"jest zapisywalny dla wszystkich ({oct(st.st_mode & 0o777)})"
    if st.st_mode & 0o020 and not _private_group(st.st_gid):
        return f"jest zapisywalny dla grupy gid {st.st_gid} ({oct(st.st_mode & 0o777)})"
    return None


def check_trusted_file(path: Path, stage: str) -> None:
    """Refuse a config file (or its directory) that another user could modify."""
    try:
        st = path.stat()
        parent = path.parent.stat()
    except OSError as exc:
        raise WrapError(f"[{stage}] nie mogę odczytać pliku: {exc}") from None
    if not stat.S_ISREG(st.st_mode):
        raise WrapError(f"[{stage}] {path} nie jest zwykłym plikiem")
    for what, item in ((str(path), st), (f"katalog {path.parent}", parent)):
        reason = untrusted_reason(item)
        if reason:
            raise WrapError(f"[{stage}] {what} {reason} - popraw właściciela/uprawnienia (chmod go-w)")


def secret_fd(name: str, text: str) -> str:
    """Put ``text`` in a sealed in-memory file; returns its ``/proc/self/fd/N`` path.

    The descriptor is inheritable, so the path works in the server after
    ``exec`` (and in its children that keep descriptors open). Nothing is
    written to any file system and the content disappears with the last
    process holding the descriptor.
    """
    try:
        fd = os.memfd_create(name, os.MFD_ALLOW_SEALING)
        os.fchmod(fd, 0o600)
        data = text.encode("utf-8")
        view = memoryview(data)
        while view:
            view = view[os.write(fd, view):]
        # Read-only from here on, also for the server. Linux constants are
        # spelled out because some Python builds lack fcntl.F_ADD_SEALS.
        add_seals = getattr(fcntl, "F_ADD_SEALS", 1033)
        seals = 0x0001 | 0x0002 | 0x0004 | 0x0008     # SEAL, SHRINK, GROW, WRITE
        fcntl.fcntl(fd, add_seals, seals)
        os.set_inheritable(fd, True)
    except (OSError, AttributeError) as exc:
        raise WrapError(f"[write] nie mogę utworzyć pliku w pamięci ({name}): {exc}") from None
    return f"/proc/self/fd/{fd}"


def usable(path: Path) -> bool:
    return path.is_dir() and os.access(path, os.W_OK | os.X_OK)


def private_dir(path: Path) -> Path:
    """Create ``path`` (0700) and verify it is ours, not a symlink, not open."""
    try:
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        st = path.lstat()
    except OSError as exc:
        raise WrapError(f"[write] nie mogę utworzyć {path}: {exc}") from None
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
        raise WrapError(f"[write] {path} nie jest zwykłym katalogiem (symlink?)")
    if st.st_uid != os.getuid():
        raise WrapError(f"[write] {path} należy do innego użytkownika (uid {st.st_uid})")
    if st.st_mode & 0o077:
        raise WrapError(
            f"[write] {path} ma zbyt szerokie uprawnienia "
            f"({oct(st.st_mode & 0o777)}), oczekiwane 0700"
        )
    return path


def runtime_base(environ: Mapping[str, str], note: Callable[[str], None]) -> Path:
    """Where to keep files with secrets: RAM-backed user directories first."""
    uid = os.getuid()
    candidates = []
    xdg = environ.get("XDG_RUNTIME_DIR", "").strip()
    if xdg:
        candidates.append(Path(xdg))
    candidates.append(Path(RUN_USER_FMT.format(uid=uid)))
    for candidate in candidates:
        if usable(candidate):
            return candidate

    if usable(SHM_DIR):
        note(f"brak XDG_RUNTIME_DIR i /run/user/{uid}, używam {SHM_DIR} (tmpfs)")
        return private_dir(SHM_DIR / f"wrap-mcp-{uid}")
    tmp = Path(environ.get("TMPDIR", "").strip() or "/tmp")
    note(f"UWAGA: brak katalogu w RAM, pliki z sekretami trafią na dysk w {tmp}")
    return private_dir(tmp / f"wrap-mcp-{uid}")


def write_private_atomic(path: Path, text: str) -> None:
    """Write ``text`` to ``path`` with mode 0600 via temp file + rename.

    Atomic replace keeps concurrent launchers (terminal and desktop client)
    from ever reading a half-written file.
    """
    tmp_name = None
    try:
        fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            os.fchmod(fh.fileno(), 0o600)
            fh.write(text)
        os.replace(tmp_name, path)
    except OSError as exc:
        if tmp_name:
            with contextlib.suppress(OSError):
                os.unlink(tmp_name)
        raise WrapError(f"[write] nie mogę zapisać {path}: {exc}") from None
