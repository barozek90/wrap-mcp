"""Run password-manager CLIs (``op``, ``bw``, ``vault``, ``keepassxc-cli``).

Every call gets a timeout (a CLI may wait for an unlock prompt that a GUI
client never shows) and either ``stdin=/dev/null`` or an explicit input
(the MCP stdio stream must never be touched). Error messages carry the stage
and the CLI's own stderr, never anything read from stdout.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from collections.abc import Mapping, Sequence
from typing import Any

from wrap_mcp.errors import WrapError

DEFAULT_TIMEOUT = 60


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
        path = self._environ.get("PATH", "")
        if "/" in self.exe:
            exe = os.path.expanduser(self.exe)
            if os.path.isfile(exe) and os.access(exe, os.X_OK):
                return exe
            raise WrapError(f"[{stage}] '{self.exe}' ({self.label}) nie istnieje lub nie jest wykonywalny")
        found = shutil.which(self.exe, path=path)
        if found is None:
            raise WrapError(f"[{stage}] polecenie '{self.exe}' ({self.label}) nie jest w PATH ({path})")
        return found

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
            stderr = (exc.stderr or "").strip()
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
