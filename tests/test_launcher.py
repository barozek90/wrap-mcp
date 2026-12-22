import sys

import pytest

from conftest import run_cli
from wrap_mcp.envfix import harden
from wrap_mcp.errors import WrapError
from wrap_mcp.launcher import prepare, resolve_command


def test_env_references_are_resolved(fake, args):
    fake.update(op={"refs": {"op://Private/gitlab/token": "tok-1"}},
                bw={"items": [{"id": "1", "name": "grafana", "login": {"password": "tok-2"}}]})
    prepared = prepare(args(), fake.environ(
        GITLAB_TOKEN="op://Private/gitlab/token", GRAFANA_TOKEN="bw://grafana", PLAIN="value",
    ))
    assert prepared.env["GITLAB_TOKEN"] == "tok-1"
    assert prepared.env["GRAFANA_TOKEN"] == "tok-2"
    assert prepared.env["PLAIN"] == "value"
    assert prepared.set_vars == ["GITLAB_TOKEN", "GRAFANA_TOKEN"]
    assert all("tok-" not in line for line in prepared.summary)


def test_env_references_can_be_disabled(fake, args):
    prepared = prepare(args(no_resolve_env=True), fake.environ(X="op://Private/a/b"))
    assert prepared.env["X"] == "op://Private/a/b"
    assert fake.calls() == []


def test_own_variables_are_removed(fake, args):
    prepared = prepare(args(), fake.environ(WRAP_MCP_DEBUG="", WRAP_MCP_BACKEND="op",
                                            KEEPASSXC_PASSWORD="pw"))
    assert not any(k.startswith("WRAP_MCP_") for k in prepared.env)
    assert "KEEPASSXC_PASSWORD" not in prepared.env


def test_profile_unset_and_env_provider(fake, args):
    fake.update(op={"refs": {"op://Private/a/b": "v1"}})
    fake.profile('unset = ["DROP_ME"]\n[[provider]]\ntype = "env"\n[provider.vars]\nA = "op://Private/a/b"\n')
    prepared = prepare(args(profile="test"), fake.environ(DROP_ME="x"))
    assert prepared.env["A"] == "v1"
    assert "DROP_ME" not in prepared.env


def test_two_providers_same_variable(fake, args):
    fake.update(op={"refs": {"op://Private/a/b": "v1"}})
    fake.profile(
        '[[provider]]\ntype = "env"\n[provider.vars]\nA = "op://Private/a/b"\n'
        '[[provider]]\ntype = "env"\n[provider.vars]\nA = "op://Private/a/b"\n'
    )
    with pytest.raises(WrapError, match="kilku dostawców ustawia tę samą zmienną: A"):
        prepare(args(profile="test"), fake.environ())


def test_missing_command(fake, args):
    with pytest.raises(WrapError, match="brak polecenia serwera"):
        prepare(args(command=[]), fake.environ())


def test_stale_absolute_command_is_an_error(fake):
    """A wrong path must not silently become 'whatever has that name in PATH'."""
    assert resolve_command("op", f"{fake.bin}") == str(fake.bin / "op")
    with pytest.raises(WrapError, match="'/nonexistent/op' nie istnieje"):
        resolve_command("/nonexistent/op", f"{fake.bin}")


def test_cli_exec_passes_environment(fake):
    fake.update(op={"refs": {"op://Private/gitlab/token": "tok-1"}})
    env = fake.environ(GITLAB_TOKEN="op://Private/gitlab/token")
    proc = run_cli(env, "--", sys.executable, "-c", "import os; print(os.environ['GITLAB_TOKEN'])")
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout == "tok-1\n"
    # Only the "no policy" notice, and never the value.
    assert proc.stderr.startswith("wrap-mcp: UWAGA: polityka: BRAK") and proc.stderr.count("\n") == 1
    assert "tok-1" not in proc.stderr


def test_cli_exec_is_silent_without_secrets(fake):
    proc = run_cli(fake.environ(), "--", sys.executable, "-c", "print('ok')")
    assert (proc.returncode, proc.stdout, proc.stderr) == (0, "ok\n", "")


def test_cli_check_prints_no_secrets(fake):
    fake.update(op={"refs": {"op://Private/gitlab/token": "tok-1"}})
    proc = run_cli(fake.environ(GITLAB_TOKEN="op://Private/gitlab/token"), "--check")
    assert proc.returncode == 0, proc.stderr
    assert "env-ref: GITLAB_TOKEN <= op://Private/gitlab/token" in proc.stdout
    assert "tok-1" not in proc.stdout


def test_cli_error_exit_code(fake):
    proc = run_cli(fake.environ(), "--profile", "nope", "--check")
    assert proc.returncode == 1
    assert proc.stderr.startswith("wrap-mcp: BŁĄD [profil] nie znaleziono profilu 'nope'")
    assert proc.stdout == ""


def test_gui_like_environment(fake):
    """Minimal env like a desktop client gives: HOME/PATH are repaired."""
    fake.update(op={"refs": {"op://Private/a/b": "v"}})
    env = {"PATH": str(fake.bin), "FAKE_DB": str(fake.db_path), "X": "op://Private/a/b"}
    proc = run_cli(env, "--", "env")
    assert proc.returncode == 0, proc.stderr
    assert "X=v" in proc.stdout.splitlines()
    assert any(line.startswith("HOME=") for line in proc.stdout.splitlines())


def test_harden_keeps_client_path_first(fake):
    env = {"HOME": str(fake.home), "PATH": f"{fake.bin}:/usr/bin"}
    harden(env)
    parts = env["PATH"].split(":")
    assert parts[:2] == [str(fake.bin), "/usr/bin"]
    assert f"{fake.home}/.local/bin" in parts and parts.count("/usr/bin") == 1
