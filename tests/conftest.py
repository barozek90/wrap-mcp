"""Shared fixtures: fake ``op``, ``bw``, HashiCorp CLI and ``keepassxc-cli`` backed by JSON.

The HashiCorp fake is installed as ``hcv`` and selected with ``cli = "hcv"``.
Only placeholders are used in test data (EXAMPLE-CLOUD, *.example).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

FAKE_CLI = r'''#!__PYTHON__
import json, os, sys, time

tool = os.path.basename(sys.argv[0])
db = json.load(open(os.environ["FAKE_DB"]))
a = sys.argv[1:]
log = os.environ.get("FAKE_LOG")
if log:
    with open(log, "a") as fh:
        fh.write(tool + " " + " ".join(a) + "\n")
if os.environ.get("FAKE_SLEEP"):
    time.sleep(float(os.environ["FAKE_SLEEP"]))


def opt(name):
    return a[a.index(name) + 1]


def fail(msg, code=1):
    sys.stderr.write(msg + "\n")
    sys.exit(code)


if tool == "op":
    if a[:1] == ["--account"]:
        a = a[2:]
    op = db.get("op", {})
    if a[:2] == ["item", "list"]:
        items = [i for i in op.get("items", {}).get(opt("--vault"), []) if opt("--tags") in i.get("tags", [])]
        print(json.dumps([{"id": i["id"], "title": i["title"]} for i in items]))
    elif a[:2] == ["item", "get"]:
        for i in op.get("items", {}).get(opt("--vault"), []):
            if i["id"] == a[2]:
                print(json.dumps(i))
                break
        else:
            fail("[ERROR] item not found")
    elif a[:1] == ["read"]:
        ref = a[-1]
        if ref in op.get("refs", {}):
            sys.stdout.write(op["refs"][ref])
        else:
            fail("[ERROR] could not read secret")
    else:
        sys.exit(2)

elif tool == "bw":
    bw = db.get("bw", {})
    a = [x for x in a if x != "--nointeraction"]
    if bw.get("session") and os.environ.get("BW_SESSION") != bw["session"]:
        fail("Vault is locked.")
    if a[:1] == ["sync"]:
        print("Syncing complete.")
    elif a[:2] == ["get", "item"]:
        hits = [i for i in bw.get("items", []) if a[2] in (i["id"], i["name"])]
        if not hits:
            fail("Not found.")
        if len(hits) > 1:
            fail("More than one result was found.")
        print(json.dumps(hits[0]))
    elif a[:2] == ["list", "folders"]:
        s = opt("--search").casefold()
        print(json.dumps([f for f in bw.get("folders", []) if s in f["name"].casefold()]))
    elif a[:2] == ["list", "items"]:
        fid = opt("--folderid")
        print(json.dumps([i for i in bw.get("items", []) if i.get("folderId") == fid]))
    else:
        sys.exit(2)

elif tool == "hcv":
    hcv = db.get("hcv", {})
    if hcv.get("token") and os.environ.get("VAULT_TOKEN") != hcv["token"]:
        fail("Error making API request.\nCode: 403. Errors:\n* permission denied", 2)
    kv = hcv.get("kv", {})
    path = a[-1].strip("/")
    if a[:2] == ["kv", "get"]:
        if path not in kv:
            fail("No value found at " + path, 2)
        if hcv.get("v1"):
            print(json.dumps({"data": kv[path]}))
        else:
            print(json.dumps({"data": {"data": kv[path], "metadata": {"version": 1}}}))
    elif a[:2] == ["kv", "list"]:
        keys = set()
        for k in kv:
            if k.startswith(path + "/"):
                rest = k[len(path) + 1:]
                keys.add(rest.split("/")[0] + ("/" if "/" in rest else ""))
        if not keys:
            fail("No value found at " + path, 2)
        print(json.dumps(sorted(keys)))
    else:
        sys.exit(2)

elif tool == "keepassxc-cli":
    kp = db.get("kp", {})
    if a[:1] != ["export"] or "xml" not in a:
        sys.exit(2)
    if "--no-password" in a:
        if kp.get("key_file") is None or kp.get("key_file") != (opt("-k") if "-k" in a else None):
            fail("Error while reading the database: Invalid credentials were provided, please try again.")
    else:
        password = sys.stdin.readline().rstrip("\n")
        if password != kp.get("password"):
            fail("Error while reading the database: Invalid credentials were provided, please try again.")
    if not os.path.isfile(a[-1]):
        fail("Failed to open database file " + a[-1])
    sys.stdout.write(kp["xml"])

else:
    sys.exit(3)
'''

TOOLS = ("op", "bw", "hcv", "keepassxc-cli")


def make_op_item(title, item_id=None, tags=("OS_TAG",), website="https://keystone.example:5000/v3",
                 username="tester", password="s3cret-value", extra=None, urls=None):
    fields = []
    if username is not None:
        fields.append({"label": "username", "value": username})
    if password is not None:
        fields.append({"label": "password", "value": password})
    for label, value in (extra or {}).items():
        fields.append({"label": label, "value": value})
    if urls is None:
        urls = [{"label": "website", "primary": True, "href": website}] if website else []
    return {"id": item_id or title.lower(), "title": title, "tags": list(tags),
            "fields": fields, "urls": urls}


def make_bw_item(name, item_id=None, folder="f-os", username="tester", password="s3cret-value",
                 uri="https://keystone.example:5000/v3", fields=None):
    return {
        "id": item_id or f"id-{name.lower()}",
        "name": name,
        "folderId": folder,
        "type": 1,
        "notes": None,
        "login": {
            "username": username,
            "password": password,
            "uris": [{"uri": uri}] if uri else [],
        },
        "fields": [{"name": k, "value": v, "type": 0} for k, v in (fields or {}).items()],
    }


def _kp_entry(title, strings, tags="", history=""):
    parts = [f"<String><Key>Title</Key><Value>{title}</Value></String>"]
    for key, value in strings.items():
        parts.append(f"<String><Key>{key}</Key><Value>{value}</Value></String>")
    return f"<Entry><Tags>{tags}</Tags>{''.join(parts)}<History>{history}</History></Entry>"


def kp_cloud(title, password="s3cret-value", tags="", **extra):
    strings = {"UserName": "tester", "Password": password,
               "URL": "https://keystone.example:5000/v3", "Notes": ""}
    strings.update(extra)
    return _kp_entry(title, strings, tags)


def make_kp_xml(groups: dict[str, list[str]], root_entries=(), recycle=None):
    """``groups``: name -> list of entry XML (nested groups via 'A/B' names one level deep)."""
    recycle_uuid = "UkVDWUNMRQ=="
    meta = (
        "<Meta><RecycleBinEnabled>True</RecycleBinEnabled>"
        f"<RecycleBinUUID>{recycle_uuid}</RecycleBinUUID></Meta>"
    )
    body = []
    nested: dict[str, dict[str, list[str]]] = {}
    for name, entries in groups.items():
        top, _, sub = name.partition("/")
        nested.setdefault(top, {})[sub] = entries
    for top, subs in nested.items():
        inner = "".join(
            f"<Group><UUID>u-{top}-{sub}</UUID><Name>{sub}</Name>{''.join(e)}</Group>"
            for sub, e in subs.items() if sub
        )
        own = "".join(subs.get("", []))
        body.append(f"<Group><UUID>u-{top}</UUID><Name>{top}</Name>{own}{inner}</Group>")
    if recycle:
        body.append(f"<Group><UUID>{recycle_uuid}</UUID><Name>Recycle Bin</Name>{''.join(recycle)}</Group>")
    return (
        '<?xml version="1.0" encoding="UTF-8"?><KeePassFile>' + meta +
        "<Root><Group><UUID>root</UUID><Name>Passwords</Name>" + "".join(root_entries) +
        "".join(body) + "</Group></Root></KeePassFile>"
    )


class Fake:
    def __init__(self, tmp_path: Path) -> None:
        self.tmp = tmp_path
        self.bin = tmp_path / "bin"
        self.bin.mkdir()
        script = FAKE_CLI.replace("__PYTHON__", sys.executable)
        for tool in TOOLS:
            exe = self.bin / tool
            exe.write_text(script)
            exe.chmod(0o755)
        self.db_path = tmp_path / "db.json"
        self.log = tmp_path / "calls.log"
        self.home = tmp_path / "home"
        self.home.mkdir()
        self.run = tmp_path / "run"
        self.run.mkdir(mode=0o700)
        self.kdbx = tmp_path / "test.kdbx"
        self.kdbx.write_text("not a real database")
        self.db: dict = {}
        self.set_db({})

    def set_db(self, db: dict) -> None:
        self.db = db
        self.db_path.write_text(json.dumps(db))

    def update(self, **parts) -> None:
        self.set_db({**self.db, **parts})

    def calls(self, tool: str | None = None) -> list[str]:
        lines = self.log.read_text().splitlines() if self.log.exists() else []
        return [line for line in lines if tool is None or line.split(" ", 1)[0] == tool]

    def environ(self, **extra: str) -> dict[str, str]:
        env = {
            "HOME": str(self.home),
            "PATH": f"{self.bin}:/usr/bin:/bin",
            "XDG_RUNTIME_DIR": str(self.run),
            "XDG_CONFIG_HOME": str(self.home / ".config"),
            "FAKE_DB": str(self.db_path),
            "FAKE_LOG": str(self.log),
        }
        env.update(extra)
        return env

    def profile(self, text: str, name: str = "test") -> Path:
        directory = self.home / ".config" / "wrap-mcp" / "profiles"
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{name}.toml"
        path.write_text(text)
        return path


@pytest.fixture
def fake(tmp_path):
    return Fake(tmp_path)


@pytest.fixture(autouse=True)
def policy_file(tmp_path, monkeypatch):
    """The policy lives in the real home directory; tests get their own (absent) file."""
    path = tmp_path / "policy.toml"
    monkeypatch.setattr("wrap_mcp.policy.policy_path", lambda: path)
    return path


ROOT = Path(__file__).resolve().parents[1]


def run_cli(env, *argv):
    """Run the launcher as a real process (it reads the real user's policy file)."""
    from wrap_mcp import policy

    real = Path(policy.pwd.getpwuid(os.getuid()).pw_dir) / ".config" / "wrap-mcp" / "policy.toml"
    if real.exists():
        pytest.skip(f"{real} istnieje - testy procesowe wymagają braku polityki użytkownika")
    env = {**env, "PYTHONPATH": str(ROOT / "src")}
    return subprocess.run([sys.executable, "-m", "wrap_mcp", *argv], capture_output=True, text=True,
                          env=env, stdin=subprocess.DEVNULL, timeout=60)


def make_args(command=None, profile=None, profile_file=None, backend=None, check=False,
              debug=False, no_resolve_env=False):
    return SimpleNamespace(
        command=command if command is not None else ["--", sys.executable],
        profile=profile, profile_file=profile_file, backend=backend, check=check,
        debug=debug, no_resolve_env=no_resolve_env,
    )


@pytest.fixture
def args():
    return make_args


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for name in list(os.environ):
        if name.startswith(("WRAP_MCP_", "OP_", "BW_", "VAULT_", "KEEPASSXC_", "OS_")):
            monkeypatch.delenv(name, raising=False)
