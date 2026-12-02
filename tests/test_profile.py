import pytest

from wrap_mcp.errors import WrapError
from wrap_mcp.profile import load_profile


def test_builtin_default(fake):
    profile = load_profile(None, None, fake.environ())
    assert (profile.name, profile.backend, profile.providers) == ("default", "1password", ())


def test_builtin_openstack_with_backend(fake):
    profile = load_profile("openstack", None, fake.environ(), "kp")
    assert profile.backend == "keepassxc"
    assert profile.providers[0].type == "openstack"


def test_file_overrides_builtin(fake):
    fake.profile('backend = "bw"\n[[provider]]\ntype = "openstack"\nfolder = "Clouds"\n', name="openstack")
    profile = load_profile("openstack", None, fake.environ())
    assert profile.backend == "bitwarden"
    assert profile.providers[0].options == {"folder": "Clouds"}


def test_full_profile(fake):
    path = fake.profile(
        'backend = "keepassxc"\ntimeout = 30\nunset = ["A"]\nresolve_env = false\n'
        '[backends.keepassxc]\ndatabase = "~/db.kdbx"\npassword_command = ["secret-tool", "lookup", "k", "v"]\n'
        '[backends.vault]\naddress = "https://hcv.example:8200"\n'
        '[[provider]]\ntype = "openstack"\ngroup = "OpenStack"\n'
    )
    profile = load_profile(None, str(path), fake.environ())
    assert profile.name == "test"
    assert profile.timeout == 30
    assert profile.resolve_env is False
    assert set(profile.backends) == {"keepassxc", "hashicorp"}


def test_backend_override_changes_validation(fake):
    path = fake.profile('[[provider]]\ntype = "openstack"\ngroup = "OpenStack"\n')
    with pytest.raises(WrapError, match="backend '1password'"):
        load_profile(None, str(path), fake.environ())
    assert load_profile(None, str(path), fake.environ(), "keepassxc").backend == "keepassxc"


@pytest.mark.parametrize(
    "text, message",
    [
        ("nope = 1\n", "nieznane klucze: nope"),
        ('backend = "lastpass"\n', "nieznany backend"),
        ("timeout = 0\n", "dodatnią liczbą"),
        ('unset = "A"\n', "listą nazw"),
        ("resolve_env = false\n", "profil nic nie robi"),
        ('[backends.op]\nx = 1\n', "nieznane opcje backendu '1password': x"),
        ('[backends.op]\naccount = 1\n', "niepustym tekstem"),
        ('[backends.op]\n[backends.1password]\n', "dwa razy"),
        ('[[provider]]\ntype = "ssh"\n', "nieznany typ 'ssh'"),
        ('[[provider]]\ntype = "env"\n[provider.vars]\nA = "plain"\n', "musi być referencją"),
        ('[[provider]]\ntype = "env"\n[provider.vars]\n"1A" = "op://a/b/c"\n', "niepoprawna nazwa"),
        ("[[provider\n", "niepoprawny TOML"),
    ],
)
def test_errors(fake, text, message):
    path = fake.profile(text)
    with pytest.raises(WrapError, match=message):
        load_profile(None, str(path), fake.environ())


def test_unknown_name_lists_available(fake):
    fake.profile('[[provider]]\ntype = "openstack"\n', name="mine")
    with pytest.raises(WrapError, match="dostępne: default, mine, openstack"):
        load_profile("other", None, fake.environ())


def test_invalid_name(fake):
    with pytest.raises(WrapError, match="niepoprawna nazwa profilu"):
        load_profile("../x", None, fake.environ())
