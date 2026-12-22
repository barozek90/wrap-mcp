"""The TOML examples in the documentation must be accepted by the launcher."""

import re
from pathlib import Path

import pytest

from wrap_mcp.policy import load_policy
from wrap_mcp.profile import load_profile

ROOT = Path(__file__).resolve().parents[1]
BLOCK = re.compile(r"^[ ]*```toml\n(.*?)^[ ]*```", re.S | re.M)


def toml_blocks(name):
    return [(f"{name}#{i}", text) for i, text in enumerate(BLOCK.findall((ROOT / name).read_text()), 1)]


BLOCKS = toml_blocks("QUICKSTART.md") + toml_blocks("README.md")


def test_documents_have_examples():
    assert len(toml_blocks("QUICKSTART.md")) >= 4


@pytest.mark.parametrize("label, text", BLOCKS, ids=[label for label, _ in BLOCKS])
def test_toml_example_is_valid(fake, policy_file, label, text):
    if "[[allow]]" in text:
        policy_file.write_text(text)
        assert load_policy().rules
    else:
        path = fake.profile(text, name="doc")
        assert load_profile(None, str(path), fake.environ()).name == "doc"


@pytest.mark.parametrize("name", ["profile.toml", "policy.toml"])
def test_example_files_are_valid(fake, policy_file, name):
    text = (ROOT / "examples" / name).read_text()
    if name == "policy.toml":
        policy_file.write_text(text)
        assert len(load_policy().rules) == 3
    else:
        path = fake.profile(text, name="example")
        assert load_profile(None, str(path), fake.environ()).providers
