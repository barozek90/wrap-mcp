"""KeePassXC database through ``keepassxc-cli``.

The database is unlocked once per run with ``keepassxc-cli export -f xml``
(one key derivation instead of one per value); the XML stays in memory only.
The master password comes, in this order, from ``password_command`` (e.g.
``["secret-tool", "lookup", "keepassxc", "main"]``), ``password_ref`` (a
reference to another backend, e.g. ``op://Private/keepassxc/password``) or
the ``KEEPASSXC_PASSWORD`` variable (which may itself hold a reference).
``no_password = true`` opens a database protected by ``key_file`` only.
"""

from __future__ import annotations

import subprocess
import xml.etree.ElementTree as ET
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from wrap_mcp.backends.base import STR_LIST, Backend, ItemRef, check_options
from wrap_mcp.errors import WrapError
from wrap_mcp.items import Item, make_item
from wrap_mcp.refs import Ref, entry_ref, scheme_of
from wrap_mcp.runner import clip, trusted_which

DEFAULT_GROUP = "OpenStack"
PASSWORD_ENV = "KEEPASSXC_PASSWORD"
DATABASE_ENV = "KEEPASSXC_DATABASE"
NULL_UUID = "AAAAAAAAAAAAAAAAAAAAAA=="


@dataclass(frozen=True)
class Entry:
    group: tuple[str, ...]      # path below the root group
    tags: frozenset[str]
    item: Item

    @property
    def path(self) -> str:
        return "/".join((*self.group, self.item.title))


def parse_export(xml_text: str) -> tuple[str, list[Entry]]:
    """Parse ``keepassxc-cli export -f xml``; returns (root group name, entries).

    History entries and the recycle bin are skipped.
    """
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise WrapError(f"[keepassxc/export] niepoprawny XML z keepassxc-cli: {exc}") from None
    meta = root.find("Meta")
    recycle = None
    if meta is not None and (meta.findtext("RecycleBinEnabled") or "").strip() == "True":
        recycle = (meta.findtext("RecycleBinUUID") or "").strip() or None
    top = root.find("Root/Group")
    if top is None:
        raise WrapError("[keepassxc/export] brak grupy głównej w eksporcie bazy")

    entries: list[Entry] = []

    def walk(group: ET.Element, path: tuple[str, ...]) -> None:
        for entry in group.findall("Entry"):
            strings = {
                (s.findtext("Key") or ""): (s.findtext("Value") or "")
                for s in entry.findall("String")
            }
            title = strings.pop("Title", "")
            tags = frozenset(
                t.strip().casefold()
                for t in (entry.findtext("Tags") or "").replace(",", ";").split(";")
                if t.strip()
            )
            entries.append(Entry(path, tags, make_item(title, strings.items())))
        for child in group.findall("Group"):
            uuid = (child.findtext("UUID") or "").strip()
            if recycle and recycle != NULL_UUID and uuid == recycle:
                continue
            walk(child, (*path, child.findtext("Name") or ""))

    walk(top, ())
    return top.findtext("Name") or "", entries


def _split(path: str) -> tuple[str, ...]:
    return tuple(p for p in path.strip("/").split("/") if p)


class KeePassXC(Backend):
    NAME = "keepassxc"
    LABEL = "keepassxc-cli"
    DEFAULT_CLI = "keepassxc-cli"
    CONFIG = {
        "cli": str,
        "database": str,
        "key_file": str,
        "no_password": bool,
        "password_command": STR_LIST,
        "password_ref": str,
    }
    SELECTOR = {"group": str, "tag": str}
    CREDENTIAL_ENV = (PASSWORD_ENV,)
    TIMEOUT_HINT = " - sprawdź ścieżkę bazy i źródło hasła"

    @classmethod
    def validate_config(cls, config: Mapping[str, Any], where: str) -> None:
        check_options(config, cls.CONFIG, where, f"backendu '{cls.NAME}'")
        sources = [k for k in ("password_command", "password_ref") if k in config]
        if config.get("no_password"):
            sources.append("no_password")
        if len(sources) > 1:
            raise WrapError(f"[{where}] podaj tylko jedno źródło hasła (jest: {', '.join(sources)})")
        if config.get("no_password") and not config.get("key_file"):
            raise WrapError(f"[{where}] 'no_password = true' wymaga 'key_file'")
        ref = config.get("password_ref")
        if ref is not None and scheme_of(ref) in (None, "kp"):
            raise WrapError(
                f"[{where}] 'password_ref' musi być referencją do innego backendu (op://, bw://, vault://)"
            )

    def __init__(self, env, config) -> None:
        super().__init__(env, config)
        self._loaded: tuple[str, list[Entry]] | None = None

    # -- unlocking -----------------------------------------------------------

    def _database(self, stage: str) -> str:
        database = self.config.get("database") or self.env.environ.get(DATABASE_ENV, "").strip()
        if not database:
            raise WrapError(
                f"[{stage}] nie podano bazy KeePassXC ('database' w [backends.keepassxc] "
                f"albo zmienna {DATABASE_ENV})"
            )
        path = Path(database).expanduser()
        if not path.is_file():
            raise WrapError(f"[{stage}] baza KeePassXC {path} nie istnieje")
        return str(path)

    def _password(self, stage: str) -> str | None:
        if self.config.get("no_password"):
            return None
        command = self.config.get("password_command")
        if command:
            return self._run_password_command(stage, command)
        ref = self.config.get("password_ref")
        if ref:
            return (self.env.resolve_trusted or self.env.resolve)(f"{stage}/password_ref", ref)
        value = self.env.environ.get(PASSWORD_ENV, "")
        if value:
            if scheme_of(value) not in (None, "kp"):
                return self.env.resolve(f"{stage}/{PASSWORD_ENV}", value)
            self.env.note(
                f"UWAGA: {PASSWORD_ENV} zawiera jawne hasło główne - użyj 'password_command' "
                f"albo referencji (op://, bw://, vault://)"
            )
            return value
        raise WrapError(
            f"[{stage}] brak hasła do bazy KeePassXC: ustaw 'password_command', "
            f"'password_ref' lub 'no_password' w [backends.keepassxc] albo zmienną {PASSWORD_ENV}"
        )

    def _run_password_command(self, stage: str, command: list[str]) -> str:
        where = f"{stage}/password_command"
        exe = trusted_which(command[0], self.env.environ.get("PATH", ""), where)
        try:
            result = subprocess.run(
                [exe, *command[1:]], check=True, capture_output=True, text=True,
                stdin=subprocess.DEVNULL, timeout=self.env.timeout, env=dict(self.env.environ),
            )
        except subprocess.TimeoutExpired:
            raise WrapError(f"[{where}] '{command[0]}' nie odpowiedziało w {self.env.timeout}s") from None
        except subprocess.CalledProcessError as exc:
            raise WrapError(
                f"[{where}] '{command[0]}' zwróciło kod {exc.returncode}: {clip(exc.stderr or '')}"
            ) from None
        except OSError as exc:
            raise WrapError(f"[{where}] nie mogę uruchomić '{command[0]}': {exc}") from None
        value = result.stdout.removesuffix("\n").removesuffix("\r")
        if not value:
            raise WrapError(f"[{where}] '{command[0]}' zwróciło puste hasło")
        return value

    def _entries(self, stage: str) -> tuple[str, list[Entry]]:
        if self._loaded is None:
            database = self._database(stage)
            args = ["export", "-q", "-f", "xml"]
            if self.config.get("key_file"):
                args += ["-k", str(Path(self.config["key_file"]).expanduser())]
            password = self._password(stage)
            if password is None:
                args.append("--no-password")
            args.append(database)
            xml_text = self.runner.run(
                f"{stage}/export", args, input=None if password is None else password + "\n"
            )
            self._loaded = parse_export(xml_text)
        return self._loaded

    # -- lookups -------------------------------------------------------------

    def find(self, stage: str, path: str) -> Item:
        root_name, entries = self._entries(stage)
        wanted = "/".join(_split(path))
        matches = [e for e in entries if e.path == wanted]
        if not matches and root_name and wanted.startswith(root_name + "/"):
            wanted = wanted[len(root_name) + 1:]
            matches = [e for e in entries if e.path == wanted]
        if not matches:
            raise WrapError(f"[{stage}] brak wpisu '{path}' w bazie KeePassXC")
        if len(matches) > 1:
            raise WrapError(f"[{stage}] kilka wpisów o ścieżce '{path}' w bazie KeePassXC")
        return matches[0].item

    def read(self, stage: str, ref: Ref) -> str:
        return self.find(stage, ref.path).pick(stage, ref.field)

    def list_items(self, stage: str, selector: Mapping[str, str]) -> tuple[str, list[ItemRef]]:
        root_name, entries = self._entries(stage)
        tag = (selector.get("tag") or "").strip().casefold() or None
        group_raw = selector.get("group") or (None if tag else DEFAULT_GROUP)
        group = _split(group_raw) if group_raw is not None else None
        if group and root_name and group[0] == root_name and not any(e.group[:1] == group[:1] for e in entries):
            group = group[1:]
        chosen = [
            e for e in entries
            if (group is None or e.group == group) and (tag is None or tag in e.tags)
        ]
        parts = []
        if group is not None:
            parts.append(f"grupa '{'/'.join(group) or root_name}'")
        if tag:
            parts.append(f"tag '{tag}'")
        refs = [ItemRef(e.item.title, (lambda e=e: e.item), entry_ref("kp", e.path)) for e in chosen]
        return f"keepassxc: {', '.join(parts)}", refs
