"""Bitwarden / Vaultwarden through the official ``bw`` CLI.

The CLI must be logged in (``bw config server https://vw.example`` once for
Vaultwarden, then ``bw login``) and unlocked; the session key comes from
``BW_SESSION`` or from the file named by ``session_file``. ``--nointeraction``
makes a locked vault fail fast instead of prompting on the MCP stdio stream.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from wrap_mcp.backends.base import Backend, Env, ItemRef, read_token_file
from wrap_mcp.errors import WrapError
from wrap_mcp.items import Item, make_item
from wrap_mcp.refs import Ref, entry_ref

DEFAULT_FOLDER = "OpenStack"
_UNLOCK_HINT = (
    " - odblokuj sejf (bw unlock) i przekaż klucz sesji przez BW_SESSION "
    "albo 'session_file' w [backends.bitwarden]"
)


def normalize(data: Mapping[str, Any]) -> Item:
    login = data.get("login") or {}
    uris = [u.get("uri") for u in (login.get("uris") or []) if u.get("uri")]
    pairs: list[tuple[Any, Any]] = [
        ("username", login.get("username")),
        ("password", login.get("password")),
        ("url", uris[0] if uris else None),
        ("notes", data.get("notes")),
    ]
    pairs += [(f.get("name"), f.get("value")) for f in data.get("fields") or []]
    return make_item(data.get("name", ""), pairs)


class Bitwarden(Backend):
    NAME = "bitwarden"
    LABEL = "bw"
    DEFAULT_CLI = "bw"
    CONFIG = {"cli": str, "session_file": str, "sync": bool}
    SELECTOR = {"folder": str}
    CREDENTIAL_ENV = ("BW_SESSION", "BW_PASSWORD", "BW_CLIENTID", "BW_CLIENTSECRET")
    TIMEOUT_HINT = _UNLOCK_HINT
    ERROR_HINTS = {
        "locked": _UNLOCK_HINT,
        "not logged in": " - zaloguj się: bw config server <adres> && bw login",
    }

    def __init__(self, env: Env, config: Mapping[str, Any]) -> None:
        super().__init__(env, config)
        if self.config.get("session_file"):
            self.runner.extra_env["BW_SESSION"] = read_token_file(
                "bitwarden/session_file", self.config["session_file"]
            )
        self._synced = not self.config.get("sync", False)

    def base_args(self) -> list[str]:
        return ["--nointeraction"]

    def _sync(self, stage: str) -> None:
        if not self._synced:
            self.runner.run(stage, ["sync"])
            self._synced = True

    def read(self, stage: str, ref: Ref) -> str:
        self._sync(stage)
        return normalize(self.runner.json(stage, ["get", "item", ref.path])).pick(stage, ref.field)

    def list_items(self, stage: str, selector: Mapping[str, str]) -> tuple[str, list[ItemRef]]:
        self._sync(stage)
        folder = selector.get("folder") or DEFAULT_FOLDER
        found = self.runner.json(stage, ["list", "folders", "--search", folder]) or []
        matches = [f for f in found if (f.get("name") or "").casefold() == folder.casefold()]
        if len(matches) != 1:
            names = ", ".join(sorted(f.get("name") or "" for f in found)) or "<brak>"
            what = "brak folderu" if not matches else "kilka folderów o nazwie"
            raise WrapError(f"[{stage}] {what} '{folder}' (znalezione: {names})")
        items = self.runner.json(stage, ["list", "items", "--folderid", matches[0]["id"]]) or []
        refs = [
            ItemRef(i.get("name", "").strip(), (lambda i=i: normalize(i)),
                    entry_ref("bw", i.get("name", "").strip()))
            for i in items
        ]
        return f"bitwarden: folder '{folder}'", refs
