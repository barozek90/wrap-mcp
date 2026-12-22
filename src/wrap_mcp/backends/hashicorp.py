"""HashiCorp Vault (or OpenBao with ``cli = "bao"``) KV engine through its CLI.

The CLI finds the server and token the usual way: ``VAULT_ADDR`` and
``VAULT_TOKEN`` or the token helper (``~/.vault-token`` written by
``vault login``). ``address``, ``namespace`` and ``token_file`` in
``[backends.hashicorp]`` are passed to the CLI only, never to the MCP server.
KV v1 and v2 are both handled (the CLI detects the engine version).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from wrap_mcp.backends.base import Backend, Env, ItemRef, read_token_file
from wrap_mcp.errors import WrapError
from wrap_mcp.items import Item, make_item
from wrap_mcp.refs import Ref, entry_ref

DEFAULT_PATH = "secret/openstack"
_TOKEN_HINT = " - sprawdź token (vault login, ~/.vault-token, VAULT_TOKEN albo 'token_file')"


class HashiCorp(Backend):
    NAME = "hashicorp"
    LABEL = "vault"
    DEFAULT_CLI = "vault"
    CONFIG = {"cli": str, "address": str, "namespace": str, "token_file": str}
    SELECTOR = {"path": str}
    CREDENTIAL_ENV = ("VAULT_TOKEN", "BAO_TOKEN")
    TIMEOUT_HINT = " - sprawdź VAULT_ADDR / 'address' i dostępność serwera"
    ERROR_HINTS = {"permission denied": _TOKEN_HINT, "missing client token": _TOKEN_HINT}

    def __init__(self, env: Env, config: Mapping[str, Any]) -> None:
        super().__init__(env, config)
        extra = self.runner.extra_env
        if self.config.get("address"):
            extra["VAULT_ADDR"] = self.config["address"]
        if self.config.get("namespace"):
            extra["VAULT_NAMESPACE"] = self.config["namespace"]
        if self.config.get("token_file"):
            extra["VAULT_TOKEN"] = read_token_file("hashicorp/token_file", self.config["token_file"])

    def _data(self, stage: str, path: str) -> dict[str, Any]:
        out = self.runner.json(stage, ["kv", "get", "-format=json", path]) or {}
        data = out.get("data") or {}
        if isinstance(data.get("data"), dict) and "metadata" in data:   # KV v2
            data = data["data"]
        if not isinstance(data, dict):
            raise WrapError(f"[{stage}] nieoczekiwany format odpowiedzi dla '{path}'")
        return data

    def item(self, stage: str, path: str) -> Item:
        return make_item(path.rsplit("/", 1)[-1], self._data(stage, path).items())

    def read(self, stage: str, ref: Ref) -> str:
        item = self.item(stage, ref.path)
        if ref.field is None and len(item.fields) == 1:
            return next(iter(item.fields.values()))
        return item.pick(stage, ref.field)

    def list_items(self, stage: str, selector: Mapping[str, str]) -> tuple[str, list[ItemRef]]:
        base = (selector.get("path") or DEFAULT_PATH).strip("/")
        keys = self.runner.json(stage, ["kv", "list", "-format=json", base]) or []
        refs = [
            ItemRef(key, (lambda key=key: self.item(f"hashicorp/{base}/{key}", f"{base}/{key}")),
                    entry_ref("vault", f"{base}/{key}"))
            for key in keys
            if isinstance(key, str) and not key.endswith("/")
        ]
        return f"hashicorp: ścieżka '{base}'", refs
