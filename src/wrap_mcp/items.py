"""Backend-neutral view of one entry (1Password item, Bitwarden item, KV path, KeePass entry)."""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from wrap_mcp.errors import WrapError

# The first present one becomes ``website`` when the entry has no such field.
WEBSITE_ALIASES = ("url", "auth_url")
DEFAULT_FIELD = "password"


def to_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (dict, list)):
        return json.dumps(value)
    return str(value)


@dataclass(frozen=True)
class Item:
    title: str
    fields: dict[str, str] = field(default_factory=dict)   # casefolded label -> non-empty value

    def get(self, name: str) -> str | None:
        return self.fields.get(name.strip().casefold())

    def pick(self, stage: str, name: str | None) -> str:
        """Value of field ``name`` (``password`` when omitted), with a clear error."""
        wanted = (name or DEFAULT_FIELD).strip()
        value = self.get(wanted)
        if value is None:
            available = ", ".join(sorted(self.fields)) or "<brak>"
            raise WrapError(
                f"[{stage}] wpis '{self.title}' nie ma pola '{wanted}' (dostępne pola: {available})"
            )
        return value


def make_item(title: str, pairs: Iterable[tuple[Any, Any]]) -> Item:
    """Build an :class:`Item`; earlier pairs win, empty values are skipped."""
    fields: dict[str, str] = {}
    for label, value in pairs:
        key = to_text(label).strip().casefold()
        text = to_text(value)
        if key and text != "":
            fields.setdefault(key, text)
    if "website" not in fields:
        alias = next((fields[a] for a in WEBSITE_ALIASES if a in fields), None)
        if alias is not None:
            fields["website"] = alias
    return Item(title=title.strip(), fields=fields)
