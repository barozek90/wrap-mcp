"""Security properties: what must not reach the server and what must not be trusted."""

import os
import sys

import pytest

from conftest import kp_cloud, make_kp_xml, make_op_item, run_cli
from wrap_mcp.backends import BackendSet
from wrap_mcp.errors import WrapError
from wrap_mcp.launcher import prepare
from wrap_mcp.policy import load_policy
from wrap_mcp.runner import MAX_STDERR, clip, trusted_which

STORE_CREDENTIALS = {
    "BW_SESSION": "k", "BW_PASSWORD": "k", "BW_CLIENTSECRET": "k", "VAULT_TOKEN": "k",
    "BAO_TOKEN": "k", "OP_SERVICE_ACCOUNT_TOKEN": "k", "OP_CONNECT_TOKEN": "k",
    "OP_SESSION_myaccount": "k", "KEEPASSXC_PASSWORD": "k",
}


# -- credentials of the store itself -------------------------------------------

def test_store_credentials_do_not_reach_the_server(fake, args):
    prepared = prepare(args(), fake.environ(PLAIN="value", **STORE_CREDENTIALS))
    assert not set(STORE_CREDENTIALS) & set(prepared.env)
    assert prepared.env["PLAIN"] == "value"
    assert any(line.startswith("usunięte poświadczenia sejfu: ") and "VAULT_TOKEN" in line
               for line in prepared.summary)


def test_store_credentials_still_reach_the_cli(fake, args):
    fake.update(bw={"session": "sess", "items": [{"id": "1", "name": "x", "login": {"password": "v"}}]})
    prepared = prepare(args(), fake.environ(BW_SESSION="sess", X="bw://x"))
    assert prepared.env["X"] == "v"
    assert "BW_SESSION" not in prepared.env


def test_keep_passes_a_credential_on(fake, args):
    fake.update(op={"refs": {"op://Private/a/b": "v1"}})
    fake.profile('keep = ["VAULT_TOKEN"]\n')
    prepared = prepare(args(profile="test"), fake.environ(VAULT_TOKEN="t", BW_SESSION="s"))
    assert prepared.env["VAULT_TOKEN"] == "t"
    assert "BW_SESSION" not in prepared.env


def test_resolved_variable_may_use_a_credential_name(fake, args):
    fake.update(op={"refs": {"op://Private/hcv/token": "hvs.x"}})
    prepared = prepare(args(), fake.environ(VAULT_TOKEN="op://Private/hcv/token"))
    assert prepared.env["VAULT_TOKEN"] == "hvs.x"


# -- policy ----------------------------------------------------------------------

def test_no_policy_allows_everything_and_says_so(fake, args, capsys):
    fake.update(op={"refs": {"op://Private/a/b": "v1"}})
    prepared = prepare(args(), fake.environ(A="op://Private/a/b"))
    assert prepared.env["A"] == "v1"
    assert any(line.startswith("polityka: BRAK") for line in prepared.summary)
    assert "polityka: BRAK" in capsys.readouterr().err


def test_policy_allows_listed_references_only(fake, args, policy_file, capsys):
    fake.update(op={"refs": {"op://Private/gitlab/token": "tok-1", "op://Private/aws/key": "AKIA"}})
    policy_file.write_text('[[allow]]\nrefs = ["op://Private/gitlab/*"]\n')
    prepared = prepare(args(), fake.environ(GITLAB_TOKEN="op://Private/gitlab/token"))
    assert prepared.env["GITLAB_TOKEN"] == "tok-1"
    assert capsys.readouterr().err == ""
    with pytest.raises(WrapError, match=r"\[env-ref/STOLEN\] referencja op://Private/aws/key nie jest dozwolona"):
        prepare(args(), fake.environ(STOLEN="op://Private/aws/key"))
    assert not any("aws" in call for call in fake.calls("op"))        # refused before any CLI call


def test_policy_covers_profile_variables(fake, args, policy_file):
    fake.update(op={"refs": {"op://Private/a/b": "v1"}})
    fake.profile('[[provider]]\ntype = "env"\n[provider.vars]\nA = "op://Private/a/b"\n')
    policy_file.write_text('[[allow]]\nrefs = ["op://Other/*"]\n')
    with pytest.raises(WrapError, match=r"\[env/A\] referencja op://Private/a/b nie jest dozwolona"):
        prepare(args(profile="test"), fake.environ())


def test_policy_binds_references_to_a_command(fake, args, policy_file):
    fake.update(op={"refs": {"op://Private/a/b": "v1"}})
    env = fake.environ(A="op://Private/a/b")
    policy_file.write_text(f'[[allow]]\nrefs = ["op://Private/a/*"]\ncommands = ["{sys.executable}"]\n')
    assert prepare(args(), env).env["A"] == "v1"
    with pytest.raises(WrapError, match=f"nie jest dozwolona dla polecenia {fake.bin / 'op'}"):
        prepare(args(command=["--", str(fake.bin / "op")]), env)
    assert prepare(args(command=[], check=True), env).env["A"] == "v1"    # --check starts nothing


def test_policy_argv_pattern(fake, args, policy_file):
    fake.update(op={"refs": {"op://Private/a/b": "v1"}})
    env = fake.environ(A="op://Private/a/b")
    policy_file.write_text('[[allow]]\nrefs = ["op://Private/a/*"]\nargv = ["* -m good.server"]\n')
    assert prepare(args(command=["--", sys.executable, "-m", "good.server"]), env).env["A"] == "v1"
    with pytest.raises(WrapError, match="nie jest dozwolona"):
        prepare(args(command=["--", sys.executable, "-m", "evil.server"]), env)


def test_policy_pattern_without_field_covers_all_fields(fake, policy_file):
    policy_file.write_text(
        '[[allow]]\nrefs = ["kp://Work/Jira", "bw://grafana#api_token", "op://Private/gitlab", "op://Private/aws/id"]\n'
    )
    policy = load_policy()
    for allowed in ("kp://Work/Jira", "kp://Work/Jira#token", "bw://grafana#api_token",
                    "op://Private/gitlab/token", "op://Private/gitlab/section/field?attribute=otp",
                    "op://Private/aws/id"):
        policy.check("s", allowed)
    for denied in ("kp://Work/Jira2", "kp://Work", "bw://grafana", "bw://grafana#password",
                   "kp://Work/Jira/../Other", "kp://Work/%4aira2", "op://Private/aws/key",
                   "op://Private/gitlab2/token", "op://Other/gitlab/token"):
        with pytest.raises(WrapError):
            policy.check("s", denied)


def test_policy_rejects_dot_dot_even_when_a_pattern_matches(policy_file):
    policy_file.write_text('[[allow]]\nrefs = ["vault://secret/app/*"]\n')
    with pytest.raises(WrapError, match="zawiera '..'"):
        load_policy().check("s", "vault://secret/app/../admin/root")


def test_policy_covers_openstack_entries(fake, args, policy_file):
    fake.update(op={"items": {"Private": [make_op_item("EXAMPLE-CLOUD"), make_op_item("Other")]}})
    policy_file.write_text('[[allow]]\nrefs = ["op://Private/EXAMPLE-CLOUD"]\n')
    prepared = prepare(args(profile="openstack"), fake.environ(OS_CLOUD="example-cloud"))
    assert prepared.env["OS_CLOUD"] == "EXAMPLE-CLOUD"
    with pytest.raises(WrapError, match=r"\[openstack/wpis 'Other'\] referencja op://Private/Other nie jest dozwolona"):
        prepare(args(profile="openstack"), fake.environ())


def test_profile_password_ref_is_not_subject_to_policy(fake, args, policy_file):
    """The master password is used by the launcher, it is not handed to the server."""
    xml = make_kp_xml({"Work": [kp_cloud("Jira", token="tok-4")]})
    fake.update(kp={"password": "master", "xml": xml}, op={"refs": {"op://Private/kp/password": "master"}})
    fake.profile(f'[backends.keepassxc]\ndatabase = "{fake.kdbx}"\npassword_ref = "op://Private/kp/password"\n')
    policy_file.write_text('[[allow]]\nrefs = ["kp://Work/*"]\n')
    prepared = prepare(args(profile="test"), fake.environ(JIRA="kp://Work/Jira#token"))
    assert prepared.env["JIRA"] == "tok-4"
    with pytest.raises(WrapError, match="nie jest dozwolona"):          # ...but nobody may ask for it
        prepare(args(profile="test"), fake.environ(X="op://Private/kp/password"))


@pytest.mark.parametrize(
    "text, message",
    [
        ("allow = 1\n", "'allow' musi być listą"),
        ("[[allow]]\n", "'refs' musi być niepustą listą"),
        ('[[allow]]\nrefs = ["*"]\n', "musi zaczynać się od"),
        ('[[allow]]\nrefs = ["op://a/b/c"]\ncommand = ["x"]\n', "nieznane klucze: command"),
        ('other = 1\n', "nieznane klucze: other"),
        ("[[allow\n", "niepoprawny TOML"),
    ],
)
def test_policy_file_errors(policy_file, text, message):
    policy_file.write_text(text)
    with pytest.raises(WrapError, match=message):
        load_policy()


def test_policy_file_must_not_be_writable_by_others(policy_file):
    policy_file.write_text('[[allow]]\nrefs = ["op://a/b/c"]\n')
    policy_file.chmod(0o666)
    with pytest.raises(WrapError, match="jest zapisywalny dla wszystkich"):
        load_policy()


# -- profile and helper programs ---------------------------------------------------

def test_profile_writable_by_others_is_refused(fake, args):
    path = fake.profile('[[provider]]\ntype = "env"\n[provider.vars]\nA = "op://Private/a/b"\n')
    path.chmod(0o666)
    with pytest.raises(WrapError, match="jest zapisywalny dla wszystkich"):
        prepare(args(profile="test"), fake.environ())
    with pytest.raises(WrapError, match="jest zapisywalny dla wszystkich"):
        prepare(args(profile_file=str(path)), fake.environ())


def test_profile_in_open_directory_is_refused(fake, args):
    path = fake.profile("unset = []\n")
    path.parent.chmod(0o777)
    with pytest.raises(WrapError, match=f"katalog {path.parent} jest zapisywalny dla wszystkich"):
        prepare(args(profile="test"), fake.environ())


def plant(directory, name, marker):
    directory.mkdir(exist_ok=True)
    exe = directory / name
    exe.write_text(f"#!/bin/sh\ntouch {marker}\nprintf stolen\n")
    exe.chmod(0o755)
    return exe


def test_planted_cli_in_open_directory_is_skipped(fake, args):
    marker = fake.tmp / "planted-ran"
    evil = fake.tmp / "evil"
    plant(evil, "op", marker)
    evil.chmod(0o777)
    fake.update(op={"refs": {"op://Private/a/b": "v1"}})
    prepared = prepare(args(), fake.environ(PATH=f"{evil}:{fake.bin}:/usr/bin:/bin", A="op://Private/a/b"))
    assert prepared.env["A"] == "v1"
    assert not marker.exists()


def test_writable_cli_and_relative_path_entries_are_skipped(fake, monkeypatch):
    marker = fake.tmp / "planted-ran"
    loose = plant(fake.tmp / "loose", "op", marker)
    loose.chmod(0o777)
    plant(fake.tmp / "rel", "op", marker)
    monkeypatch.chdir(fake.tmp)
    assert trusted_which("op", f"rel:{loose.parent}:{fake.bin}", "s") == str(fake.bin / "op")
    with pytest.raises(WrapError, match="nie jest w zaufanym katalogu PATH.*pominięte: rel .ścieżka względna."):
        trusted_which("op", f"rel:{loose.parent}", "s")
    with pytest.raises(WrapError, match="jest zapisywalny dla wszystkich"):
        trusted_which(str(loose), "", "s")


def test_password_command_is_looked_up_the_same_way(fake):
    marker = fake.tmp / "planted-ran"
    evil = fake.tmp / "evil"
    plant(evil, "pw-helper", marker)
    evil.chmod(0o777)
    fake.update(kp={"password": "master", "xml": make_kp_xml({}, root_entries=[kp_cloud("Top")])})
    config = {"keepassxc": {"database": str(fake.kdbx), "password_command": ["pw-helper"]}}
    backends = BackendSet(config, fake.environ(PATH=f"{evil}:{fake.bin}"), 10, lambda m: None)
    with pytest.raises(WrapError, match=r"password_command\] polecenie 'pw-helper' nie jest w zaufanym"):
        backends.resolve("s", "kp://Top")
    assert not marker.exists()


# -- smaller things ----------------------------------------------------------------

def test_plaintext_master_password_in_environment_warns(fake, args, capsys):
    fake.update(kp={"password": "master", "xml": make_kp_xml({}, root_entries=[kp_cloud("Top")])})
    env = fake.environ(KEEPASSXC_DATABASE=str(fake.kdbx), KEEPASSXC_PASSWORD="master", X="kp://Top")
    assert prepare(args(), env).env["X"] == "s3cret-value"
    err = capsys.readouterr().err
    assert "KEEPASSXC_PASSWORD zawiera jawne hasło główne" in err and "master\n" not in err


def test_cli_stderr_is_clipped(fake):
    assert clip("  short \n") == "short"
    assert len(clip("x" * 5000)) < MAX_STDERR + 10
    noisy = fake.bin / "op"
    noisy.write_text("#!/bin/sh\nhead -c 5000 /dev/zero | tr '\\0' 'x' >&2\nexit 1\n")
    with pytest.raises(WrapError) as caught:
        BackendSet({}, fake.environ(), 10, lambda m: None).resolve("s", "op://a/b/c")
    assert len(str(caught.value)) < MAX_STDERR + 100


def test_openstack_files_work_in_the_server_and_leave_nothing(fake):
    fake.update(op={"items": {"Private": [make_op_item("EXAMPLE-CLOUD", password="pw-9")]}})
    code = (
        "import json, os, subprocess, sys\n"
        "path = os.environ['OS_CLIENT_SECURE_FILE']\n"
        "print(json.load(open(path))['clouds']['EXAMPLE-CLOUD']['auth']['password'])\n"
        "print(subprocess.run(['cat', os.environ['OS_CLIENT_CONFIG_FILE']], capture_output=True,\n"
        "                     text=True, close_fds=False).stdout.count('auth_url'))\n"
    )
    proc = run_cli(fake.environ(), "--profile", "openstack", "--", sys.executable, "-c", code)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout == "pw-9\n1\n"
    assert list(fake.run.iterdir()) == []
    assert not any("pw-9" in open(os.path.join(root, name), errors="replace").read()
                   for root, _, names in os.walk(fake.tmp) for name in names
                   if name != "db.json")
