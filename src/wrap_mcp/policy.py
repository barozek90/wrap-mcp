"""Release policy: which references may be handed to which command.

Without a policy every reference found in the environment or in a profile is
resolved, so whoever can influence the server's environment (a project
``.envrc``, a copied client config) can ask for any entry in the store. The
policy is a user-owned allowlist in ``~/.config/wrap-mcp/policy.toml``; the
home directory comes from the password database, not from ``$HOME`` or
``$XDG_CONFIG_HOME``, so the environment cannot point the launcher elsewhere.

    [[allow]]
    refs     = ["op://Private/gitlab/*", "kp://Work/Jira"]
    commands = ["/usr/bin/uvx", "~/.local/bin/uvx"]       # optional
    argv     = ["* --from git+https://github.com/example/mcp-gitlab.git@* mcp-gitlab"]   # optional

``refs`` are shell-style patterns (``*`` also matches ``/``). A pattern naming
just an entry (``kp://Work/Jira``, ``op://Private/gitlab``) covers every field
of it; with a field (``bw://grafana#api_token``, ``op://Private/gitlab/token``)
only that one. ``commands`` are compared with the
resolved path of the server command, ``argv`` with the whole command line
joined by single spaces; a rule without them applies to every command.

When the file exists, a reference no rule allows is an error. When it does
not, everything is allowed and the launcher says so.
"""

from __future__ import annotations

import os
import pwd
import tomllib
from collections.abc import Sequence
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path

from wrap_mcp.errors import WrapError
from wrap_mcp.fsutil import check_trusted_file
from wrap_mcp.refs import parse_ref, scheme_of

_RULE_KEYS = {"refs", "commands", "argv"}


def policy_path() -> Path:
    try:
        home = pwd.getpwuid(os.getuid()).pw_dir
    except KeyError:
        raise WrapError(f"[polityka] brak użytkownika uid {os.getuid()} w bazie haseł") from None
    return Path(home) / ".config" / "wrap-mcp" / "policy.toml"


def canonical_ref(value: str) -> tuple[str, str]:
    """(reference with decoded path and field, the same reduced to the entry)."""
    scheme = scheme_of(value)
    if scheme is None:
        raise WrapError(f"[polityka] {value!r} nie jest referencją")
    if scheme == "op":
        # op://VAULT/ITEM[/SECTION]/FIELD[?query]; the entry is op://VAULT/ITEM.
        parts = value[len("op://"):].split("?", 1)[0].split("/")
        return value, "op://" + "/".join(parts[:2])
    ref = parse_ref(value)
    assert ref is not None
    base = f"{scheme}://{ref.path}"
    return (f"{base}#{ref.field}" if ref.field else base), base


@dataclass(frozen=True)
class Rule:
    refs: tuple[str, ...]
    commands: tuple[str, ...] = ()
    argv: tuple[str, ...] = ()

    def covers_command(self, command: str | None, args: Sequence[str]) -> bool:
        if command is None:          # --check without a command: nothing is started
            return True
        real = os.path.realpath(command)
        if self.commands and not any(
            fnmatchcase(real, os.path.realpath(os.path.expanduser(pattern)))
            or fnmatchcase(command, os.path.expanduser(pattern))
            for pattern in self.commands
        ):
            return False
        line = " ".join([real, *args])
        return not self.argv or any(fnmatchcase(line, pattern) for pattern in self.argv)

    def covers_ref(self, full: str, base: str) -> bool:
        return any(fnmatchcase(full, pattern) or fnmatchcase(base, pattern) for pattern in self.refs)


class Policy:
    def __init__(
        self,
        source: Path | None,
        rules: Sequence[Rule] = (),
        command: str | None = None,
        args: Sequence[str] = (),
    ) -> None:
        self.source = source
        self.rules = tuple(rules)
        self.command = command
        self.args = tuple(args)

    @property
    def active(self) -> bool:
        return self.source is not None

    def describe(self) -> str:
        if not self.active:
            return (
                "polityka: BRAK - każda referencja jest rozwiązywana "
                f"(utwórz {policy_path()}, patrz README)"
            )
        return f"polityka: {self.source} (reguły: {len(self.rules)})"

    def check(self, stage: str, value: str) -> None:
        """Raise unless a rule allows ``value`` for the current command."""
        if not self.active:
            return
        full, base = canonical_ref(value)
        if ".." in base.partition("://")[2].split("/"):
            raise WrapError(f"[{stage}] referencja {value} zawiera '..' - odrzucona przez politykę")
        for rule in self.rules:
            if rule.covers_ref(full, base) and rule.covers_command(self.command, self.args):
                return
        target = f" dla polecenia {self.command}" if self.command else ""
        raise WrapError(
            f"[{stage}] referencja {value} nie jest dozwolona{target} przez politykę {self.source}"
        )


def _strings(rule: dict, key: str, where: str, *, required: bool = False) -> tuple[str, ...]:
    value = rule.get(key, [])
    if (
        not isinstance(value, list)
        or not all(isinstance(x, str) and x.strip() for x in value)
        or (required and not value)
    ):
        raise WrapError(f"[{where}] '{key}' musi być {'niepustą ' if required else ''}listą tekstów")
    return tuple(value)


def load_policy(
    command: str | None = None, args: Sequence[str] = (), path: Path | None = None
) -> Policy:
    path = path or policy_path()
    if not path.exists():
        return Policy(None, command=command, args=args)
    where = f"polityka {path}"
    check_trusted_file(path, where)
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise WrapError(f"[{where}] nie mogę odczytać pliku: {exc}") from None
    except tomllib.TOMLDecodeError as exc:
        raise WrapError(f"[{where}] niepoprawny TOML: {exc}") from None
    unknown = set(data) - {"allow"}
    if unknown:
        raise WrapError(f"[{where}] nieznane klucze: {', '.join(sorted(unknown))}")
    entries = data.get("allow", [])
    if not isinstance(entries, list) or not all(isinstance(e, dict) for e in entries):
        raise WrapError(f"[{where}] 'allow' musi być listą sekcji [[allow]]")
    rules = []
    for index, entry in enumerate(entries, start=1):
        place = f"{where}, allow #{index}"
        extra = set(entry) - _RULE_KEYS
        if extra:
            raise WrapError(f"[{place}] nieznane klucze: {', '.join(sorted(extra))}")
        refs = _strings(entry, "refs", place, required=True)
        for pattern in refs:
            if scheme_of(pattern) is None:
                raise WrapError(
                    f"[{place}] wzorzec {pattern!r} musi zaczynać się od op://, bw://, vault:// lub kp://"
                )
        rules.append(Rule(refs, _strings(entry, "commands", place), _strings(entry, "argv", place)))
    return Policy(path, rules, command, args)
