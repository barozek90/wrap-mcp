import pytest

from wrap_mcp.errors import WrapError
from wrap_mcp.items import make_item, to_text
from wrap_mcp.refs import parse_ref


@pytest.mark.parametrize("value", ["", "plain", "https://example", "s3://bucket/key", "op:/x"])
def test_not_a_reference(value):
    assert parse_ref(value) is None


def test_op_reference_is_verbatim():
    ref = parse_ref("op://Private/gitlab/token")
    assert (ref.backend, ref.path, ref.field) == ("1password", "Private/gitlab/token", None)


def test_op_reference_needs_three_parts():
    with pytest.raises(WrapError, match="op://sejf/item/pole"):
        parse_ref("op://Private/gitlab")


@pytest.mark.parametrize(
    "value, backend, path, field",
    [
        ("bw://grafana", "bitwarden", "grafana", None),
        ("bw://grafana#api token", "bitwarden", "grafana", "api token"),
        ("vault://secret/app/db#password", "hashicorp", "secret/app/db", "password"),
        ("kp://Work/Jira#token", "keepassxc", "Work/Jira", "token"),
        ("kp:///Work/Jira%23x#a%23b", "keepassxc", "Work/Jira#x", "a#b"),
    ],
)
def test_parse(value, backend, path, field):
    ref = parse_ref(value)
    assert (ref.backend, ref.path, ref.field) == (backend, path, field)


@pytest.mark.parametrize("value, message", [("bw://", "pusta ścieżka"), ("kp://A/B#", "pusta nazwa pola")])
def test_parse_errors(value, message):
    with pytest.raises(WrapError, match=message):
        parse_ref(value)


def test_make_item_casefolds_and_skips_empty():
    item = make_item(" T ", [("UserName", "u"), ("Password", ""), ("password", "p"), ("USERNAME", "x")])
    assert item.title == "T"
    assert item.fields == {"username": "u", "password": "p"}


@pytest.mark.parametrize("alias", ["url", "auth_url"])
def test_website_alias(alias):
    assert make_item("t", [(alias, "https://k.example")]).get("website") == "https://k.example"


def test_website_field_wins_over_alias():
    item = make_item("t", [("url", "https://a.example"), ("website", "https://b.example")])
    assert item.get("website") == "https://b.example"


def test_pick_default_and_missing():
    item = make_item("t", [("password", "pw-value"), ("token", "tok-value")])
    assert item.pick("s", None) == "pw-value"
    assert item.pick("s", "TOKEN") == "tok-value"
    with pytest.raises(WrapError) as exc:
        item.pick("s", "nope")
    assert "dostępne pola: password, token" in str(exc.value)
    assert "value" not in str(exc.value)


def test_to_text():
    assert to_text(True) == "true"
    assert to_text(3) == "3"
    assert to_text({"a": 1}) == '{"a": 1}'
    assert to_text(None) == ""
