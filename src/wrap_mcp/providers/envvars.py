"""``env`` provider: references -> environment variables of the server.

    [[provider]]
    type = "env"
    [provider.vars]
    GITLAB_TOKEN = "op://Private/gitlab/token"
    GRAFANA_TOKEN = "bw://grafana#api_token"
    DB_PASSWORD = "vault://secret/app/db#password"
    JIRA_TOKEN = "kp://Work/Jira#token"
"""

from __future__ import annotations

import re
from typing import Any

from wrap_mcp.errors import WrapError
from wrap_mcp.providers.base import Context, Result
from wrap_mcp.refs import parse_ref

NAME = "env"
VAR_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def validate(options: dict[str, Any], where: str, default_backend: str) -> None:
    unknown = set(options) - {"vars"}
    if unknown:
        raise WrapError(f"[{where}] nieznane opcje dostawcy 'env': {', '.join(sorted(unknown))}")
    variables = options.get("vars")
    if not isinstance(variables, dict) or not variables:
        raise WrapError(f"[{where}] dostawca 'env' wymaga niepustej tabeli [provider.vars]")
    for name, ref in variables.items():
        if not VAR_NAME.match(name):
            raise WrapError(f"[{where}] niepoprawna nazwa zmiennej: {name!r}")
        if not isinstance(ref, str) or parse_ref(ref) is None:
            raise WrapError(
                f"[{where}] {name}: wartość musi być referencją (op://, bw://, vault://, kp://)"
            )


def apply(ctx: Context, options: dict[str, Any]) -> Result:
    result = Result()
    for name, ref in sorted(options["vars"].items()):
        result.env[name] = ctx.backends.resolve(f"env/{name}", ref)
        result.summary.append(f"env: {name} <= {ref}")
    return result
