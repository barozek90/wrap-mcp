"""Common parts of all backends."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, ClassVar

from wrap_mcp.errors import WrapError
from wrap_mcp.items import Item
from wrap_mcp.refs import Ref
from wrap_mcp.runner import CliRunner

# Marker for options that must be a list of strings (TOML array).
STR_LIST = "list[str]"


@dataclass(frozen=True)
class Env:
    """What a backend may use besides its own config."""

    environ: Mapping[str, str]
    timeout: int
    resolve: Callable[[str, str], str]   # (stage, reference) -> value, for cross-backend refs
    note: Callable[[str], None]
    # Like ``resolve`` but for references written in the (trusted) profile
    # itself, e.g. the KeePassXC master password; not subject to the policy.
    resolve_trusted: Callable[[str, str], str] | None = None


@dataclass(frozen=True)
class ItemRef:
    """A listed entry; ``load`` fetches the full item only when it is needed."""

    title: str
    load: Callable[[], Item]
    ref: str = ""            # reference-like name of the entry, checked against the policy


def check_options(
    options: Mapping[str, Any], spec: Mapping[str, Any], where: str, what: str
) -> None:
    unknown = set(options) - set(spec)
    if unknown:
        raise WrapError(f"[{where}] nieznane opcje {what}: {', '.join(sorted(unknown))}")
    for key, value in options.items():
        kind = spec[key]
        if kind == STR_LIST:
            ok = isinstance(value, list) and bool(value) and all(isinstance(v, str) for v in value)
            label = "niepustą listą tekstów"
        elif kind is bool:
            ok = isinstance(value, bool)
            label = "wartością true/false"
        else:
            ok = isinstance(value, str) and value.strip() != ""
            label = "niepustym tekstem"
        if not ok:
            raise WrapError(f"[{where}] opcja '{key}' musi być {label}")


def read_token_file(stage: str, path: str) -> str:
    try:
        value = Path(path).expanduser().read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise WrapError(f"[{stage}] nie mogę odczytać pliku {path}: {exc}") from None
    if not value:
        raise WrapError(f"[{stage}] plik {path} jest pusty")
    return value


class Backend:
    NAME: ClassVar[str]
    LABEL: ClassVar[str]                  # CLI name used in messages
    DEFAULT_CLI: ClassVar[str]
    CONFIG: ClassVar[dict[str, Any]] = {"cli": str}
    SELECTOR: ClassVar[dict[str, Any]] = {}   # openstack provider options for listing items
    TIMEOUT_HINT: ClassVar[str] = ""
    ERROR_HINTS: ClassVar[dict[str, str]] = {}
    # Variables that unlock the store itself; never passed on to the server.
    CREDENTIAL_ENV: ClassVar[tuple[str, ...]] = ()
    CREDENTIAL_ENV_PREFIXES: ClassVar[tuple[str, ...]] = ()

    def __init__(self, env: Env, config: Mapping[str, Any]) -> None:
        self.env = env
        self.config = dict(config)
        self.runner = CliRunner(
            self.LABEL,
            self.config.get("cli") or self.DEFAULT_CLI,
            env.environ,
            env.timeout,
            base_args=self.base_args(),
            timeout_hint=self.TIMEOUT_HINT,
            error_hints=self.ERROR_HINTS,
        )

    @classmethod
    def validate_config(cls, config: Mapping[str, Any], where: str) -> None:
        check_options(config, cls.CONFIG, where, f"backendu '{cls.NAME}'")

    def base_args(self) -> list[str]:
        return []

    def read(self, stage: str, ref: Ref) -> str:
        raise NotImplementedError

    def list_items(self, stage: str, selector: Mapping[str, str]) -> tuple[str, list[ItemRef]]:
        """Entries chosen by ``selector``; returns (description for messages, entries)."""
        raise NotImplementedError
