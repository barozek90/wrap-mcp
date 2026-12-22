import json
import stat

import pytest

from conftest import kp_cloud, make_bw_item, make_kp_xml, make_op_item
from wrap_mcp.errors import WrapError
from wrap_mcp.items import make_item
from wrap_mcp.launcher import prepare
from wrap_mcp.providers.openstack import build_cloud, validate


def item(**fields):
    base = {"website": "https://keystone.example:5000/v3", "username": "u", "password": "p"}
    base.update(fields)
    return make_item("EXAMPLE-CLOUD", {k: v for k, v in base.items() if v is not None}.items())


# -- build_cloud -------------------------------------------------------------

def test_defaults():
    cloud, secure = build_cloud(item())
    assert cloud == {
        "auth": {
            "auth_url": "https://keystone.example:5000/v3",
            "username": "u",
            "user_domain_name": "Default",
            "project_name": "admin",
            "project_domain_name": "Default",
        },
        "region_name": "EXAMPLE-CLOUD",
        "interface": "public",
        "identity_api_version": 3,
        "verify": True,
    }
    assert secure == {"auth": {"password": "p"}}


def test_system_scope_and_overrides():
    cloud, _ = build_cloud(item(system_scope="ALL", region_name="R1", interface="internal",
                                identity_api_version="3", verify_cert="no"))
    assert cloud["auth"]["system_scope"] == "all"
    assert "project_name" not in cloud["auth"]
    assert (cloud["region_name"], cloud["interface"], cloud["verify"]) == ("R1", "internal", False)


@pytest.mark.parametrize(
    "fields, message",
    [
        ({"website": None, "password": None}, "brakuje wymaganych pól: website, password"),
        ({"identity_api_version": "v3"}, "nie jest liczbą"),
        ({"verify_cert": "maybe"}, "niedozwoloną wartość"),
        ({"system_scope": "domain"}, "dozwolone: all"),
        ({"system_scope": "all", "project_name": "x"}, "wyklucza pola: project_name"),
    ],
)
def test_errors(fields, message):
    with pytest.raises(WrapError, match=message):
        build_cloud(item(**fields))


def test_validate_options_per_backend():
    validate({"vault": "V", "tag": "T", "cloud": "c"}, "w", "1password")
    validate({"backend": "kp", "group": "G", "tag": "T", "cloud_name_var": ""}, "w", "1password")
    with pytest.raises(WrapError, match="nieznane opcje dostawcy 'openstack' \\(backend 'bitwarden'\\): tag"):
        validate({"backend": "bw", "tag": "T"}, "w", "1password")


# -- end to end through prepare(), one test per backend -----------------------

def read_outputs(prepared):
    clouds = json.loads(open(prepared.env["OS_CLIENT_CONFIG_FILE"]).read())
    secure = json.loads(open(prepared.env["OS_CLIENT_SECURE_FILE"]).read())
    return clouds["clouds"], secure["clouds"]


def assert_private(prepared):
    for var in ("OS_CLIENT_CONFIG_FILE", "OS_CLIENT_SECURE_FILE"):
        mode = stat.S_IMODE(__import__("os").stat(prepared.env[var]).st_mode)
        assert mode == 0o600


def test_1password_builtin_profile(fake, args):
    fake.update(op={"items": {"Private": [
        make_op_item("EXAMPLE-CLOUD"), make_op_item("Other-Cloud", password="pw2"),
    ]}})
    prepared = prepare(args(profile="openstack"), fake.environ(OP_TAG="OS_TAG"))
    clouds, secure = read_outputs(prepared)
    assert sorted(clouds) == ["EXAMPLE-CLOUD", "Other-Cloud"]
    assert secure["Other-Cloud"] == {"auth": {"password": "pw2"}}
    assert "OS_CLOUD" not in prepared.env
    assert "OP_TAG" not in prepared.env
    assert_private(prepared)


def test_os_cloud_selects_one(fake, args):
    fake.update(op={"items": {"Private": [make_op_item("EXAMPLE-CLOUD"), make_op_item("Other")]}})
    prepared = prepare(args(profile="openstack"), fake.environ(OS_CLOUD="example-cloud"))
    clouds, _ = read_outputs(prepared)
    assert list(clouds) == ["EXAMPLE-CLOUD"]
    assert prepared.env["OS_CLOUD"] == prepared.env["CLOUD_NAME"] == "EXAMPLE-CLOUD"
    assert not any("other" in c for c in fake.calls("op"))   # unselected item not fetched


def test_os_cloud_no_match(fake, args):
    fake.update(op={"items": {"Private": [make_op_item("EXAMPLE-CLOUD")]}})
    with pytest.raises(WrapError, match="nie pasuje do OS_CLOUD='nope'. Dostępne: EXAMPLE-CLOUD"):
        prepare(args(profile="openstack"), fake.environ(OS_CLOUD="nope"))


def test_duplicate_names(fake, args):
    fake.update(op={"items": {"Private": [make_op_item("Cloud", item_id="a"),
                                          make_op_item("CLOUD", item_id="b")]}})
    with pytest.raises(WrapError, match="zduplikowana nazwa chmury"):
        prepare(args(profile="openstack"), fake.environ())


def test_bitwarden_via_backend_flag(fake, args):
    fake.update(bw={"folders": [{"id": "f-os", "name": "OpenStack"}],
                    "items": [make_bw_item("EXAMPLE-CLOUD", fields={"region_name": "R1"})]})
    prepared = prepare(args(profile="openstack", backend="vaultwarden"), fake.environ())
    clouds, secure = read_outputs(prepared)
    assert clouds["EXAMPLE-CLOUD"]["region_name"] == "R1"
    assert secure["EXAMPLE-CLOUD"]["auth"]["password"] == "s3cret-value"


def test_hashicorp_profile(fake, args):
    fake.update(hcv={"kv": {"kv/clouds/EXAMPLE-CLOUD": {
        "auth_url": "https://keystone.example/v3", "username": "u", "password": "p",
        "verify_cert": False,
    }}})
    fake.profile(
        'backend = "vault"\n[backends.vault]\ncli = "hcv"\n'
        '[[provider]]\ntype = "openstack"\npath = "kv/clouds"\n'
    )
    prepared = prepare(args(profile="test"), fake.environ())
    clouds, _ = read_outputs(prepared)
    assert clouds["EXAMPLE-CLOUD"]["auth"]["auth_url"] == "https://keystone.example/v3"
    assert clouds["EXAMPLE-CLOUD"]["verify"] is False
    assert any("weryfikacja certyfikatu TLS wyłączona" in s for s in prepared.summary)


def test_keepassxc_profile_with_env_provider(fake, args):
    xml = make_kp_xml({"Clouds": [kp_cloud("EXAMPLE-CLOUD", tags="os")],
                       "Work": [kp_cloud("Jira", token="tok-4")]})
    fake.update(kp={"password": "master", "xml": xml})
    fake.profile(
        f'[backends.keepassxc]\ndatabase = "{fake.kdbx}"\n'
        '[[provider]]\ntype = "openstack"\nbackend = "keepassxc"\ngroup = "Clouds"\ntag = "OS"\n'
        '[[provider]]\ntype = "env"\n[provider.vars]\nJIRA_TOKEN = "kp://Work/Jira#token"\n'
    )
    prepared = prepare(args(profile="test"), fake.environ(KEEPASSXC_PASSWORD="master"))
    clouds, _ = read_outputs(prepared)
    assert list(clouds) == ["EXAMPLE-CLOUD"]
    assert prepared.env["JIRA_TOKEN"] == "tok-4"
    assert "KEEPASSXC_PASSWORD" not in prepared.env
    assert len(fake.calls("keepassxc-cli")) == 1


def test_same_inputs_same_directory(fake, args):
    fake.update(op={"items": {"Private": [make_op_item("EXAMPLE-CLOUD")]}})
    fake.profile('[[provider]]\ntype = "openstack"\nfiles = "tmpfs"\n')
    first = prepare(args(profile="test"), fake.environ())
    second = prepare(args(profile="test"), fake.environ())
    third = prepare(args(profile="test"), fake.environ(OS_CLOUD="EXAMPLE-CLOUD"))
    assert first.env["OS_CLIENT_CONFIG_FILE"] == second.env["OS_CLIENT_CONFIG_FILE"]
    assert first.env["OS_CLIENT_CONFIG_FILE"] != third.env["OS_CLIENT_CONFIG_FILE"]
    assert first.env["OS_CLIENT_SECURE_FILE"].startswith(str(fake.run))
    assert_private(first)


def test_default_leaves_no_files(fake, args):
    fake.update(op={"items": {"Private": [make_op_item("EXAMPLE-CLOUD")]}})
    prepared = prepare(args(profile="openstack"), fake.environ())
    assert prepared.env["OS_CLIENT_SECURE_FILE"].startswith("/proc/self/fd/")
    assert list(fake.run.iterdir()) == []
    with pytest.raises(OSError):                       # sealed: the server cannot alter it
        open(prepared.env["OS_CLIENT_SECURE_FILE"], "w")


def test_files_option_is_validated():
    with pytest.raises(WrapError, match="'files' musi mieć wartość 'memfd' lub 'tmpfs'"):
        validate({"files": "disk"}, "w", "1password")
