import os
import stat

import pytest

from wrap_mcp.errors import WrapError
from wrap_mcp.fsutil import private_dir, runtime_base, write_private_atomic


def test_private_dir_and_atomic_write(tmp_path):
    directory = private_dir(tmp_path / "a" / "b")
    assert stat.S_IMODE(directory.stat().st_mode) == 0o700
    target = directory / "f.yaml"
    write_private_atomic(target, "one")
    write_private_atomic(target, "two")
    assert target.read_text() == "two"
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    assert [p.name for p in directory.iterdir()] == ["f.yaml"]


def test_private_dir_rejects_open_permissions(tmp_path):
    open_dir = tmp_path / "open"
    open_dir.mkdir(mode=0o755)
    os.chmod(open_dir, 0o755)
    with pytest.raises(WrapError, match="zbyt szerokie uprawnienia"):
        private_dir(open_dir)


def test_private_dir_rejects_symlink(tmp_path):
    real = tmp_path / "real"
    real.mkdir(mode=0o700)
    link = tmp_path / "link"
    link.symlink_to(real)
    with pytest.raises(WrapError, match="symlink"):
        private_dir(link)


def test_runtime_base_prefers_xdg(tmp_path):
    run = tmp_path / "run"
    run.mkdir(mode=0o700)
    assert runtime_base({"XDG_RUNTIME_DIR": str(run)}, lambda m: None) == run
