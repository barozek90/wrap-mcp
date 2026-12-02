"""Backends (password managers / secret stores) and the per-run set of them."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from wrap_mcp.backends.base import Backend, Env
from wrap_mcp.backends.bitwarden import Bitwarden
from wrap_mcp.backends.hashicorp import HashiCorp
from wrap_mcp.backends.keepassxc import KeePassXC
from wrap_mcp.backends.onepassword import OnePassword
from wrap_mcp.errors import WrapError
from wrap_mcp.refs import parse_ref

REGISTRY: dict[str, type[Backend]] = {
    cls.NAME: cls for cls in (OnePassword, Bitwarden, HashiCorp, KeePassXC)
}
ALIASES = {
    "op": "1password",
    "onepassword": "1password",
    "bw": "bitwarden",
    "vaultwarden": "bitwarden",
    "vault": "hashicorp",
    "openbao": "hashicorp",
    "kp": "keepassxc",
    "keepass": "keepassxc",
}
DEFAULT_BACKEND = "1password"


def canonical(name: Any, where: str) -> str:
    key = str(name).strip().casefold()
    key = ALIASES.get(key, key)
    if key not in REGISTRY:
        raise WrapError(
            f"[{where}] nieznany backend {name!r} (dostępne: {', '.join(REGISTRY)}; "
            f"aliasy: {', '.join(sorted(ALIASES))})"
        )
    return key


class BackendSet:
    """Backends created lazily on first use, with their config from the profile."""

    def __init__(
        self,
        configs: Mapping[str, Mapping[str, Any]],
        environ: Mapping[str, str],
        timeout: int,
        note: Callable[[str], None],
    ) -> None:
        self._configs = configs
        self._env = Env(environ=environ, timeout=timeout, resolve=self.resolve, note=note)
        self._made: dict[str, Backend] = {}

    def get(self, name: str) -> Backend:
        if name not in self._made:
            self._made[name] = REGISTRY[name](self._env, self._configs.get(name, {}))
        return self._made[name]

    def resolve(self, stage: str, value: str) -> str:
        ref = parse_ref(value)
        if ref is None:
            raise WrapError(f"[{stage}] {value!r} nie jest referencją (op://, bw://, vault://, kp://)")
        result = self.get(ref.backend).read(stage, ref)
        if result == "":
            raise WrapError(f"[{stage}] referencja {value} zwróciła pustą wartość")
        return result
