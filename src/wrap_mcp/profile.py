"""Profiles: what to prepare before the MCP server starts.

A profile is a TOML file in ``~/.config/wrap-mcp/profiles/<name>.toml``
(``$XDG_CONFIG_HOME`` is honoured). It holds backend settings, vault/tag
names and references, never secrets.

    backend     = "1password"   # default backend for providers without 'backend'
    timeout     = 60            # seconds per CLI call
    unset       = ["OP_TAG"]    # variables not passed on to the server
    keep        = ["VAULT_TOKEN"]   # vault credentials the server may inherit after all
    resolve_env = true          # resolve references found in the environment

    [backends.keepassxc]
    database = "~/Passwords.kdbx"
    password_command = ["secret-tool", "lookup", "keepassxc", "main"]

    [[provider]]
    type = "openstack"
    backend = "keepassxc"
    group = "OpenStack"

    [[provider]]
    type = "env"
    [provider.vars]
    GITLAB_TOKEN = "op://Private/gitlab/token"
"""

from __future__ import annotations

import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from wrap_mcp.backends import DEFAULT_BACKEND, REGISTRY as BACKENDS, canonical
from wrap_mcp.errors import WrapError
from wrap_mcp.fsutil import check_trusted_file
from wrap_mcp.providers import REGISTRY as PROVIDERS

_NAME = re.compile(r"^[A-Za-z0-9_.-]+$")
_TOP_KEYS = {"backend", "timeout", "unset", "keep", "resolve_env", "backends", "provider"}
BUILTIN_DEFAULT = "default"
BUILTIN_OPENSTACK = "openstack"


@dataclass(frozen=True)
class ProviderSpec:
    type: str
    options: dict[str, Any]


@dataclass(frozen=True)
class Profile:
    name: str
    source: str
    backend: str                                   # canonical default backend
    timeout: int | None = None
    unset: tuple[str, ...] = ()
    keep: tuple[str, ...] = ()                     # vault credentials passed on to the server
    resolve_env: bool = True
    backends: dict[str, dict[str, Any]] = field(default_factory=dict)
    providers: tuple[ProviderSpec, ...] = ()


def builtin(name: str, backend: str) -> Profile | None:
    if name == BUILTIN_DEFAULT:
        return Profile(name=name, source="wbudowany", backend=backend)
    if name == BUILTIN_OPENSTACK:
        return Profile(
            name=name, source="wbudowany", backend=backend, unset=("OP_TAG",),
            providers=(ProviderSpec("openstack", {}),),
        )
    return None


def profiles_dir(environ: Mapping[str, str]) -> Path:
    xdg = environ.get("XDG_CONFIG_HOME", "").strip()
    base = Path(xdg) if xdg else Path(environ.get("HOME") or "~").expanduser() / ".config"
    return base / "wrap-mcp" / "profiles"


def _parse(path: Path, name: str, backend_override: str | None) -> Profile:
    where = f"profil {path}"
    # A profile can run commands (password_command), so it must be ours alone.
    check_trusted_file(path, where)
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise WrapError(f"[{where}] nie mogę odczytać pliku: {exc}") from None
    except tomllib.TOMLDecodeError as exc:
        raise WrapError(f"[{where}] niepoprawny TOML: {exc}") from None

    unknown = set(data) - _TOP_KEYS
    if unknown:
        raise WrapError(f"[{where}] nieznane klucze: {', '.join(sorted(unknown))}")

    backend = backend_override or canonical(data.get("backend", DEFAULT_BACKEND), where)
    timeout = data.get("timeout")
    if timeout is not None and (not isinstance(timeout, int) or isinstance(timeout, bool) or timeout <= 0):
        raise WrapError(f"[{where}] 'timeout' musi być dodatnią liczbą sekund")
    unset = data.get("unset", [])
    if not isinstance(unset, list) or not all(isinstance(x, str) for x in unset):
        raise WrapError(f"[{where}] 'unset' musi być listą nazw zmiennych")
    keep = data.get("keep", [])
    if not isinstance(keep, list) or not all(isinstance(x, str) for x in keep):
        raise WrapError(f"[{where}] 'keep' musi być listą nazw zmiennych")
    resolve_env = data.get("resolve_env", True)
    if not isinstance(resolve_env, bool):
        raise WrapError(f"[{where}] 'resolve_env' musi być true/false")

    configs: dict[str, dict[str, Any]] = {}
    tables = data.get("backends", {})
    if not isinstance(tables, dict):
        raise WrapError(f"[{where}] 'backends' musi być tabelą [backends.<nazwa>]")
    for raw_name, config in tables.items():
        place = f"{where}, [backends.{raw_name}]"
        kind = canonical(raw_name, place)
        if kind in configs:
            raise WrapError(f"[{place}] backend '{kind}' skonfigurowany dwa razy (alias?)")
        if not isinstance(config, dict):
            raise WrapError(f"[{place}] musi być tabelą")
        BACKENDS[kind].validate_config(config, place)
        configs[kind] = dict(config)

    specs = []
    entries = data.get("provider", [])
    if not isinstance(entries, list):
        raise WrapError(f"[{where}] 'provider' musi być listą sekcji [[provider]]")
    for index, entry in enumerate(entries, start=1):
        options = dict(entry)
        kind = options.pop("type", None)
        place = f"{where}, provider #{index}"
        if kind not in PROVIDERS:
            raise WrapError(f"[{place}] nieznany typ {kind!r} (dostępne: {', '.join(sorted(PROVIDERS))})")
        PROVIDERS[kind].validate(options, place, backend)
        specs.append(ProviderSpec(kind, options))
    if not specs and not resolve_env:
        raise WrapError(f"[{where}] brak sekcji [[provider]] i wyłączone 'resolve_env' - profil nic nie robi")

    return Profile(
        name=name, source=str(path), backend=backend, timeout=timeout, unset=tuple(unset),
        keep=tuple(keep), resolve_env=resolve_env, backends=configs, providers=tuple(specs),
    )


def load_profile(
    name: str | None,
    file: str | None,
    environ: Mapping[str, str],
    backend_override: str | None = None,
) -> Profile:
    override = canonical(backend_override, "--backend") if backend_override else None
    if file:
        path = Path(file).expanduser()
        return _parse(path, path.stem, override)
    name = name or BUILTIN_DEFAULT
    if not _NAME.match(name):
        raise WrapError(f"[profil] niepoprawna nazwa profilu: {name!r}")
    directory = profiles_dir(environ)
    path = directory / f"{name}.toml"
    if path.is_file():
        return _parse(path, name, override)
    found = builtin(name, override or DEFAULT_BACKEND)
    if found is not None:
        return found
    available = sorted(p.stem for p in directory.glob("*.toml")) if directory.is_dir() else []
    available = sorted({*available, BUILTIN_DEFAULT, BUILTIN_OPENSTACK})
    raise WrapError(f"[profil] nie znaleziono profilu '{name}' w {directory} (dostępne: {', '.join(available)})")
