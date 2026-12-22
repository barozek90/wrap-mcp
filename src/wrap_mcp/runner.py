"""Run password-manager CLIs (``op``, ``bw``, ``vault``, ``keepassxc-cli``).

Every call gets a timeout (a CLI may wait for an unlock prompt that a GUI
client never shows) and either ``stdin=/dev/null`` or an explicit input
(the MCP stdio stream must never be touched). Error messages carry the stage
and the CLI's own stderr, never anything read from stdout.
"""

from __future__ import annotations

import json
import os
import subprocess
from collections.abc import Mapping, Sequence
from typing import Any

from wrap_mcp.errors import WrapError
from wrap_mcp.fsutil import untrusted_reason

DEFAULT_TIMEOUT = 60
MAX_STDERR = 500


def clip(text: str) -> str:
    """CLI stderr for an error message, bounded in length."""
    text = text.strip()
    return text if len(text) <= MAX_STDERR else text[:MAX_STDERR] + " […]"


def trusted_which(exe: str, path: str, stage: str, label: str = "") -> str:
    """Find a helper that receives secrets (vault CLI, password command).

    A name with ``/`` is used as given. A bare name is searched in ``path``,
    skipping relative entries and directories or files that another user
    could have written, so a planted ``op`` or ``keepassxc-cli`` earlier in
    PATH is not picked up.
    """
    what = f"'{exe}'" + (f" ({label})" if label else "")
    if "/" in exe:
        full = os.path.expanduser(exe)
        if not (os.path.isfile(full) and os.access(full, os.X_OK)):
            raise WrapError(f"[{stage}] {what} nie istnieje lub nie jest wykonywalny")
        reason = untrusted_reason(os.stat(full))
        if reason:
            raise WrapError(f"[{stage}] {what} {reason}")
        return full
    skipped: list[str] = []
    for entry in (p for p in path.split(":") if p):
        if not os.path.isabs(entry):
            skipped.append(f"{entry} (ścieżka względna)")
            continue
        candidate = os.path.join(entry, exe)
        try:
            directory = os.stat(entry)
            if not (os.path.isfile(candidate) and os.access(candidate, os.X_OK)):
                continue
            reason = untrusted_reason(directory) or untrusted_reason(os.stat(candidate))
        except OSError:
            continue
        if reason:
            skipped.append(f"{candidate} ({reason})")
            continue
        return candidate
    hint = f"; pominięte: {'; '.join(skipped)}" if skipped else ""
    raise WrapError(
        f"[{stage}] polecenie {what} nie jest w zaufanym katalogu PATH ({path}){hint} "
        f"- podaj pełną ścieżkę w profilu"
    )


class CliRunner:
    def __init__(
        self,
        label: str,
        exe: str,
        environ: Mapping[str, str],
        timeout: int = DEFAULT_TIMEOUT,
        *,
        base_args: Sequence[str] = (),
        extra_env: Mapping[str, str] | None = None,
        timeout_hint: str = "",
        error_hints: Mapping[str, str] | None = None,
    ) -> None:
        self.label = label
        self.exe = exe
        self.timeout = timeout
        self.base_args = list(base_args)
        self.extra_env = dict(extra_env or {})
        self.timeout_hint = timeout_hint
        self.error_hints = dict(error_hints or {})
        self._environ = dict(environ)

    def executable(self, stage: str) -> str:
        return trusted_which(self.exe, self._environ.get("PATH", ""), stage, self.label)

    def _hint(self, stderr: str) -> str:
        low = stderr.casefold()
        return "".join(hint for needle, hint in self.error_hints.items() if needle.casefold() in low)

    def run(self, stage: str, args: Sequence[str], *, input: str | None = None) -> str:
        exe = self.executable(stage)
        env = dict(self._environ)
        env.update(self.extra_env)
        io: dict[str, Any] = {"input": input} if input is not None else {"stdin": subprocess.DEVNULL}
        try:
            result = subprocess.run(
                [exe, *self.base_args, *args],
                check=True,
                capture_output=True,
                text=True,
                timeout=self.timeout,
                env=env,
                **io,
            )
        except subprocess.TimeoutExpired:
            raise WrapError(
                f"[{stage}] '{self.label}' nie odpowiedziało w {self.timeout}s{self.timeout_hint}"
            ) from None
        except subprocess.CalledProcessError as exc:
            stderr = clip(exc.stderr or "")
            raise WrapError(
                f"[{stage}] '{self.label} {args[0] if args else ''}' zwróciło kod "
                f"{exc.returncode}: {stderr}{self._hint(stderr)}"
            ) from None
        except OSError as exc:
            raise WrapError(f"[{stage}] nie mogę uruchomić {exe}: {exc}") from None
        return result.stdout

    def json(self, stage: str, args: Sequence[str], *, input: str | None = None) -> Any:
        out = self.run(stage, args, input=input)
        try:
            return json.loads(out)
        except json.JSONDecodeError as exc:
            raise WrapError(f"[{stage}] niepoprawny JSON z '{self.label}': {exc}") from None
