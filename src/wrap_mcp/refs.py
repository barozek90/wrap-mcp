"""References to single values, e.g. ``op://Private/gitlab/token``.

    op://VAULT/ITEM/FIELD          1Password (passed verbatim to ``op read``)
    bw://ITEM[#FIELD]              Bitwarden / Vaultwarden, ITEM = name or id
    vault://MOUNT/PATH[#FIELD]     HashiCorp Vault / OpenBao KV (v1 or v2)
    kp://GROUP/.../ENTRY[#FIELD]   KeePassXC, path relative to the root group

FIELD defaults to ``password`` and is matched case-insensitively. Characters
that clash with the syntax (``#``, ``%``) can be percent-encoded.
"""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import unquote

from wrap_mcp.errors import WrapError

SCHEMES = {
    "op": "1password",
    "bw": "bitwarden",
    "vault": "hashicorp",
    "kp": "keepassxc",
}


@dataclass(frozen=True)
class Ref:
    raw: str
    backend: str          # canonical backend name
    path: str             # decoded part between '://' and '#'
    field: str | None     # decoded part after '#', None when absent


def entry_ref(scheme: str, path: str) -> str:
    """Reference to a whole entry, with ``%`` and ``#`` in ``path`` encoded."""
    return f"{scheme}://{path.replace('%', '%25').replace('#', '%23')}"


def scheme_of(value: str) -> str | None:
    head, sep, _ = value.partition("://")
    return head if sep and head in SCHEMES else None


def parse_ref(value: str) -> Ref | None:
    """Parse ``value``; ``None`` when it does not look like a reference at all."""
    scheme = scheme_of(value)
    if scheme is None:
        return None
    rest = value[len(scheme) + 3:]
    if scheme == "op":
        if rest.count("/") < 2:
            raise WrapError(f"[ref] niepoprawna referencja 1Password {value!r} (oczekiwane op://sejf/item/pole)")
        return Ref(raw=value, backend=SCHEMES[scheme], path=rest, field=None)
    path, sep, fld = rest.rpartition("#") if "#" in rest else (rest, "", "")
    path = unquote(path).strip("/")
    if not path:
        raise WrapError(f"[ref] pusta ścieżka w referencji {value!r}")
    field = unquote(fld).strip() if sep else None
    if sep and not field:
        raise WrapError(f"[ref] pusta nazwa pola po '#' w referencji {value!r}")
    return Ref(raw=value, backend=SCHEMES[scheme], path=path, field=field)
