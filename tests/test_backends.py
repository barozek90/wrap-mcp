"""Each backend against its fake CLI: single references and item listing."""

import pytest

from conftest import kp_cloud, make_bw_item, make_kp_xml, make_op_item
from wrap_mcp.backends import BackendSet, canonical
from wrap_mcp.backends.keepassxc import KeePassXC
from wrap_mcp.errors import WrapError


def make_set(fake, configs=None, **env):
    return BackendSet(configs or {}, fake.environ(**env), 10, lambda m: None)


# -- registry ----------------------------------------------------------------

@pytest.mark.parametrize(
    "name, expected",
    [("op", "1password"), ("Vaultwarden", "bitwarden"), ("vault", "hashicorp"),
     ("openbao", "hashicorp"), ("keepass", "keepassxc"), ("keepassxc", "keepassxc")],
)
def test_canonical(name, expected):
    assert canonical(name, "x") == expected


def test_canonical_unknown():
    with pytest.raises(WrapError, match="nieznany backend 'lastpass'"):
        canonical("lastpass", "x")


# -- 1password -----------------------------------------------------------------

def test_op_read_and_account(fake):
    fake.update(op={"refs": {"op://Private/gitlab/token": "tok-1"}})
    backends = make_set(fake, {"1password": {"account": "acme.example"}})
    assert backends.resolve("s", "op://Private/gitlab/token") == "tok-1"
    assert fake.calls("op") == ["op --account acme.example read --no-newline op://Private/gitlab/token"]


def test_op_read_error_has_no_value(fake):
    fake.update(op={"refs": {}})
    with pytest.raises(WrapError, match=r"\[s\] 'op read' zwróciło kod 1: \[ERROR\] could not read"):
        make_set(fake).resolve("s", "op://Private/x/y")


def test_op_list_uses_env_overrides(fake):
    fake.update(op={"items": {"Ops": [make_op_item("EXAMPLE-CLOUD", tags=["T2"])]}})
    backend = make_set(fake, OP_VAULT="Ops", OP_TAG="T2").get("1password")
    where, refs = backend.list_items("s", {"vault": "Ignored", "tag": "Ignored"})
    assert where == "1password: sejf 'Ops', tag 'T2'"
    assert [r.title for r in refs] == ["EXAMPLE-CLOUD"]
    assert refs[0].load().get("website") == "https://keystone.example:5000/v3"


def test_op_list_vault_from_backend_config(fake):
    fake.update(op={"items": {"Team": [make_op_item("EXAMPLE-CLOUD")]}})
    backend = make_set(fake, {"1password": {"vault": "Team"}}).get("1password")
    assert [r.title for r in backend.list_items("s", {})[1]] == ["EXAMPLE-CLOUD"]


def test_op_timeout(fake):
    fake.update(op={"refs": {"op://a/b/c": "x"}})
    backends = BackendSet({}, fake.environ(FAKE_SLEEP="5"), 1, lambda m: None)
    with pytest.raises(WrapError, match="nie odpowiedziało w 1s - odblokuj 1Password"):
        backends.resolve("s", "op://a/b/c")


def test_missing_cli(fake):
    backends = BackendSet({}, {"PATH": str(fake.tmp / "empty")}, 5, lambda m: None)
    with pytest.raises(WrapError, match="polecenie 'op' \\(op\\) nie jest w zaufanym katalogu PATH"):
        backends.resolve("s", "op://a/b/c")


# -- bitwarden -----------------------------------------------------------------

def test_bw_read_fields(fake):
    item = make_bw_item("grafana", fields={"API Token": "tok-2"})
    fake.update(bw={"items": [item]})
    backends = make_set(fake)
    assert backends.resolve("s", "bw://grafana") == "s3cret-value"
    assert backends.resolve("s", "bw://grafana#username") == "tester"
    assert backends.resolve("s", "bw://grafana#api token") == "tok-2"
    assert backends.resolve("s", "bw://id-grafana#url") == "https://keystone.example:5000/v3"
    assert all("--nointeraction" in c for c in fake.calls("bw"))


def test_bw_locked_hint(fake):
    fake.update(bw={"session": "abc", "items": [make_bw_item("x")]})
    with pytest.raises(WrapError, match="Vault is locked. - odblokuj sejf \\(bw unlock\\)"):
        make_set(fake).resolve("s", "bw://x")


def test_bw_session_file_and_sync(fake):
    session = fake.tmp / "bw-session"
    session.write_text("abc\n")
    fake.update(bw={"session": "abc", "items": [make_bw_item("x")]})
    backends = make_set(fake, {"bitwarden": {"session_file": str(session), "sync": True}})
    assert backends.resolve("s", "bw://x") == "s3cret-value"
    assert backends.resolve("s", "bw://x#username") == "tester"
    assert [c.split()[2] for c in fake.calls("bw")] == ["sync", "get", "get"]


def test_bw_list_folder(fake):
    fake.update(bw={
        "folders": [{"id": "f-os", "name": "OpenStack"}, {"id": "f-2", "name": "OpenStack old"}],
        "items": [make_bw_item("EXAMPLE-CLOUD"), make_bw_item("other", folder="f-2")],
    })
    where, refs = make_set(fake).get("bitwarden").list_items("s", {})
    assert where == "bitwarden: folder 'OpenStack'"
    assert [r.title for r in refs] == ["EXAMPLE-CLOUD"]
    assert refs[0].load().get("website") == "https://keystone.example:5000/v3"


def test_bw_missing_folder(fake):
    fake.update(bw={"folders": [{"id": "f", "name": "Other"}], "items": []})
    with pytest.raises(WrapError, match="brak folderu 'Clouds'"):
        make_set(fake).get("bitwarden").list_items("s", {"folder": "Clouds"})


# -- hashicorp -------------------------------------------------------------------

HCV = {"cli": "hcv"}


@pytest.mark.parametrize("v1", [False, True])
def test_hcv_read(fake, v1):
    fake.update(hcv={"v1": v1, "kv": {
        "secret/app/db": {"password": "pw", "user": "app"},
        "secret/app/token": {"value": "tok-3"},
    }})
    backends = make_set(fake, {"hashicorp": HCV})
    assert backends.resolve("s", "vault://secret/app/db") == "pw"
    assert backends.resolve("s", "vault://secret/app/db#USER") == "app"
    assert backends.resolve("s", "vault://secret/app/token") == "tok-3"   # single key


def test_hcv_token_file_and_address(fake):
    token = fake.tmp / "token"
    token.write_text("t-1\n")
    fake.update(hcv={"token": "t-1", "kv": {"secret/a": {"password": "pw"}}})
    backend = make_set(fake, {"hashicorp": {**HCV, "token_file": str(token),
                                            "address": "https://hcv.example:8200"}}).get("hashicorp")
    assert backend.runner.extra_env["VAULT_ADDR"] == "https://hcv.example:8200"
    assert make_set(fake, {"hashicorp": {**HCV, "token_file": str(token)}}).resolve("s", "vault://secret/a") == "pw"


def test_hcv_permission_hint(fake):
    fake.update(hcv={"token": "t-1", "kv": {"secret/a": {"password": "pw"}}})
    with pytest.raises(WrapError, match="permission denied - sprawdź token"):
        make_set(fake, {"hashicorp": HCV}).resolve("s", "vault://secret/a")


def test_hcv_list(fake):
    fake.update(hcv={"kv": {
        "secret/openstack/EXAMPLE-CLOUD": {"auth_url": "https://keystone.example/v3",
                                           "username": "u", "password": "p"},
        "secret/openstack/nested/deep": {"x": "y"},
    }})
    where, refs = make_set(fake, {"hashicorp": HCV}).get("hashicorp").list_items("s", {})
    assert where == "hashicorp: ścieżka 'secret/openstack'"
    assert [r.title for r in refs] == ["EXAMPLE-CLOUD"]
    assert refs[0].load().get("website") == "https://keystone.example/v3"


# -- keepassxc -------------------------------------------------------------------

def kp_setup(fake, **kp):
    xml = make_kp_xml(
        {
            "OpenStack": [kp_cloud("EXAMPLE-CLOUD", region_name="RegionOne")],
            "Work": [kp_cloud("Jira", token="tok-4", tags="api;work")],
            "Work/Sub": [kp_cloud("Deep")],
        },
        root_entries=[kp_cloud("Top")],
        recycle=[kp_cloud("Jira", password="deleted", tags="api")],
    )
    fake.update(kp={"password": "master", "xml": xml, **kp})


def kp_config(fake, **extra):
    return {"keepassxc": {"database": str(fake.kdbx), **extra}}


def test_kp_read_with_env_password(fake):
    kp_setup(fake)
    backends = make_set(fake, kp_config(fake), KEEPASSXC_PASSWORD="master")
    assert backends.resolve("s", "kp://Work/Jira#token") == "tok-4"
    assert backends.resolve("s", "kp://Work/Jira") == "s3cret-value"
    assert backends.resolve("s", "kp://Passwords/Work/Sub/Deep#username") == "tester"
    assert backends.resolve("s", "kp://Top#url") == "https://keystone.example:5000/v3"
    assert len(fake.calls("keepassxc-cli")) == 1     # unlocked once


def test_kp_database_from_env(fake):
    kp_setup(fake)
    backends = make_set(fake, {}, KEEPASSXC_PASSWORD="master", KEEPASSXC_DATABASE=str(fake.kdbx))
    assert backends.resolve("s", "kp://Work/Jira#token") == "tok-4"


def test_kp_wrong_password(fake):
    kp_setup(fake)
    with pytest.raises(WrapError, match="Invalid credentials"):
        make_set(fake, kp_config(fake), KEEPASSXC_PASSWORD="bad").resolve("s", "kp://Top")


def test_kp_no_password_source(fake):
    kp_setup(fake)
    with pytest.raises(WrapError, match="brak hasła do bazy KeePassXC"):
        make_set(fake, kp_config(fake)).resolve("s", "kp://Top")


def test_kp_password_command(fake):
    kp_setup(fake)
    helper = fake.bin / "pw-helper"
    helper.write_text("#!/bin/sh\necho master\n")
    helper.chmod(0o755)
    backends = make_set(fake, kp_config(fake, password_command=[str(helper), "arg"]))
    assert backends.resolve("s", "kp://Top") == "s3cret-value"


def test_kp_password_ref_and_env_ref(fake):
    kp_setup(fake)
    fake.update(op={"refs": {"op://Private/kp/password": "master"}})
    assert make_set(fake, kp_config(fake, password_ref="op://Private/kp/password")).resolve(
        "s", "kp://Top") == "s3cret-value"
    assert make_set(fake, kp_config(fake), KEEPASSXC_PASSWORD="op://Private/kp/password").resolve(
        "s", "kp://Top") == "s3cret-value"


def test_kp_key_file_only(fake):
    key = fake.tmp / "db.keyx"
    key.write_text("k")
    kp_setup(fake, key_file=str(key))
    backends = make_set(fake, kp_config(fake, key_file=str(key), no_password=True))
    assert backends.resolve("s", "kp://Top") == "s3cret-value"
    assert "--no-password" in fake.calls("keepassxc-cli")[0]


def test_kp_missing_entry(fake):
    kp_setup(fake)
    with pytest.raises(WrapError, match="brak wpisu 'Work/Nope'"):
        make_set(fake, kp_config(fake), KEEPASSXC_PASSWORD="master").resolve("s", "kp://Work/Nope")


def test_kp_list_group_and_tag(fake):
    kp_setup(fake)
    backend = make_set(fake, kp_config(fake), KEEPASSXC_PASSWORD="master").get("keepassxc")
    where, refs = backend.list_items("s", {})
    assert (where, [r.title for r in refs]) == ("keepassxc: grupa 'OpenStack'", ["EXAMPLE-CLOUD"])
    assert refs[0].load().get("region_name") == "RegionOne"
    # recycle bin and history are skipped
    assert [r.title for r in backend.list_items("s", {"tag": "API"})[1]] == ["Jira"]
    assert [r.title for r in backend.list_items("s", {"group": "Passwords/Work"})[1]] == ["Jira"]
    assert [r.title for r in backend.list_items("s", {"group": "Work", "tag": "nope"})[1]] == []


@pytest.mark.parametrize(
    "config, message",
    [
        ({"no_password": True}, "wymaga 'key_file'"),
        ({"password_ref": "kp://x/y"}, "innego backendu"),
        ({"password_ref": "plain"}, "innego backendu"),
        ({"password_ref": "op://a/b/c", "password_command": ["x"]}, "tylko jedno źródło"),
        ({"password_command": "secret-tool"}, "niepustą listą tekstów"),
        ({"databse": "x"}, "nieznane opcje"),
    ],
)
def test_kp_config_validation(config, message):
    with pytest.raises(WrapError, match=message):
        KeePassXC.validate_config(config, "w")
