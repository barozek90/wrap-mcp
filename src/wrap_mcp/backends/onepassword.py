"""1Password through the ``op`` CLI (desktop app integration or service account)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from wrap_mcp.backends.base import Backend, ItemRef
from wrap_mcp.items import Item, make_item
from wrap_mcp.refs import Ref

DEFAULT_VAULT = "Private"
DEFAULT_TAG = "OS_TAG"


def normalize(data: Mapping[str, Any]) -> Item:
    """``op item get --format json`` -> :class:`Item`; the item's URL wins over a 'website' field."""
    urls = data.get("urls") or []
    website = next(
        (u.get("href") for u in urls if (u.get("label") or "").casefold() == "website"), None
    ) or next((u.get("href") for u in urls if u.get("primary")), None)
    pairs: list[tuple[Any, Any]] = []
    if website:
        pairs.append(("website", website))
    pairs += [(f.get("label"), f.get("value")) for f in data.get("fields", [])]
    return make_item(data.get("title", ""), pairs)


class OnePassword(Backend):
    NAME = "1password"
    LABEL = "op"
    DEFAULT_CLI = "op"
    CONFIG = {"cli": str, "account": str, "vault": str}
    SELECTOR = {"vault": str, "tag": str}
    CREDENTIAL_ENV = ("OP_SERVICE_ACCOUNT_TOKEN", "OP_CONNECT_TOKEN")
    CREDENTIAL_ENV_PREFIXES = ("OP_SESSION_",)
    TIMEOUT_HINT = " - odblokuj 1Password i sprawdź integrację CLI (Settings -> Developer)"

    def base_args(self) -> list[str]:
        account = self.config.get("account")
        return ["--account", account] if account else []

    def read(self, stage: str, ref: Ref) -> str:
        return self.runner.run(stage, ["read", "--no-newline", ref.raw])

    def list_items(self, stage: str, selector: Mapping[str, str]) -> tuple[str, list[ItemRef]]:
        environ = self.env.environ
        vault = (
            environ.get("OP_VAULT", "").strip()
            or selector.get("vault")
            or self.config.get("vault")
            or DEFAULT_VAULT
        )
        tag = environ.get("OP_TAG", "").strip() or selector.get("tag") or DEFAULT_TAG
        entries = self.runner.json(
            stage, ["item", "list", "--vault", vault, "--tags", tag, "--format", "json"]
        ) or []

        def loader(item_id: str, title: str):
            return lambda: normalize(self.runner.json(
                f"1password/item '{title}'",
                ["item", "get", item_id, "--vault", vault, "--format", "json"],
            ))

        refs = [
            ItemRef(e["title"].strip(), loader(e["id"], e["title"].strip()),
                    f"op://{vault}/{e['title'].strip()}")
            for e in entries
        ]
        return f"1password: sejf '{vault}', tag '{tag}'", refs
