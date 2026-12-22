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
from wrap_mcp.policy import Policy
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
        policy: Policy | None = None,
    ) -> None:
        self._configs = configs
        self._policy = policy
        self._env = Env(environ=environ, timeout=timeout, resolve=self.resolve, note=note,
                        resolve_trusted=self.resolve_trusted)
        self._made: dict[str, Backend] = {}

    def check_ref(self, stage: str, value: str) -> None:
        """Raise when the policy does not allow handing ``value`` to the server."""
        if self._policy is not None:
            self._policy.check(stage, value)

    def get(self, name: str) -> Backend:
        if name not in self._made:
            self._made[name] = REGISTRY[name](self._env, self._configs.get(name, {}))
        return self._made[name]

    def resolve(self, stage: str, value: str) -> str:
        """Value of a reference that came from the environment or a provider."""
        if parse_ref(value) is not None:
            self.check_ref(stage, value)
        return self.resolve_trusted(stage, value)

    def resolve_trusted(self, stage: str, value: str) -> str:
        """Value of a reference the profile uses for itself (not policy-checked)."""
        ref = parse_ref(value)
        if ref is None:
            raise WrapError(f"[{stage}] {value!r} nie jest referencją (op://, bw://, vault://, kp://)")
        result = self.get(ref.backend).read(stage, ref)
        if result == "":
            raise WrapError(f"[{stage}] referencja {value} zwróciła pustą wartość")
        return result
