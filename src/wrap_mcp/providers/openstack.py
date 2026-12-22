"""``openstack`` provider: one entry per cloud -> clouds.yaml + secure.yaml.

Works with every backend; the entry's title (KV key for HashiCorp) is the
cloud name, copied 1:1 and matched case-insensitively against ``OS_CLOUD``.
Which entries are used:

    1password   vault (OP_VAULT, default Private) + tag (OP_TAG, default OS_TAG)
    bitwarden   folder (default OpenStack)
    hashicorp   path, every key under it (default secret/openstack)
    keepassxc   group (default OpenStack) and/or tag

Fields (labels are matched case-insensitively):

    website / url / auth_url            required, Keystone auth URL
    username, password                  required
    region_name                         default: entry title
    user_domain_name                    default: Default
    project_name, project_domain_name   defaults: admin, Default
    system_scope = all                  system scope (excludes project_* fields)
    interface                           default: public
    identity_api_version                default: 3
    verify_cert                         default: true (false = ignore TLS certificate)

The two files are sealed in-memory files (``memfd``) passed to the server as
``/proc/self/fd/N``. ``files = "tmpfs"`` writes them to the private runtime
directory instead, for servers started through something that closes
inherited descriptors; those files stay until logout.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from wrap_mcp.backends import REGISTRY, canonical
from wrap_mcp.backends.base import check_options
from wrap_mcp.errors import WrapError
from wrap_mcp.fsutil import private_dir, secret_fd, write_private_atomic
from wrap_mcp.items import Item
from wrap_mcp.providers.base import Context, Result

NAME = "openstack"
REQUIRED = ["website", "username", "password"]
DEFAULTS = {
    "interface": "public",
    "identity_api_version": "3",
    "user_domain_name": "Default",
    "project_name": "admin",
    "project_domain_name": "Default",
    "verify_cert": "true",
}
PROJECT_SCOPE_FIELDS = ["project_name", "project_domain_name"]
COMMON_OPTIONS = {"backend": str, "cloud": str, "cloud_name_var": str, "files": str}
FILES_MEMFD = "memfd"
FILES_TMPFS = "tmpfs"
_TRUE = {"true", "yes", "1"}
_FALSE = {"false", "no", "0"}


def backend_of(options: dict[str, Any], default_backend: str, where: str) -> str:
    return canonical(options["backend"], where) if "backend" in options else default_backend


def validate(options: dict[str, Any], where: str, default_backend: str) -> None:
    backend = backend_of(options, default_backend, where)
    spec = {**COMMON_OPTIONS, **REGISTRY[backend].SELECTOR}
    # cloud_name_var = "" is allowed: it disables exporting the cloud name.
    checked = {k: v for k, v in options.items() if not (k == "cloud_name_var" and v == "")}
    check_options(checked, spec, where, f"dostawcy 'openstack' (backend '{backend}')")
    if options.get("files", FILES_MEMFD) not in (FILES_MEMFD, FILES_TMPFS):
        raise WrapError(f"[{where}] opcja 'files' musi mieć wartość '{FILES_MEMFD}' lub '{FILES_TMPFS}'")


def _parse_bool(stage: str, name: str, value: Any) -> bool:
    text = str(value).strip().casefold()
    if text in _TRUE:
        return True
    if text in _FALSE:
        return False
    raise WrapError(f"[{stage}] pole '{name}' ma niedozwoloną wartość (dozwolone: true, false)")


def build_cloud(item: Item) -> tuple[dict[str, Any], dict[str, Any]]:
    """Turn one entry into (clouds.yaml entry, secure.yaml entry)."""
    title = item.title
    stage = f"openstack/wpis '{title}'"
    fields = item.fields

    missing = [name for name in REQUIRED if name not in fields]
    if missing:
        raise WrapError(f"[{stage}] brakuje wymaganych pól: {', '.join(missing)}")

    api_version = fields.get("identity_api_version", DEFAULTS["identity_api_version"])
    try:
        api_version = int(api_version)
    except (TypeError, ValueError):
        raise WrapError(f"[{stage}] pole 'identity_api_version' nie jest liczbą: {api_version!r}") from None

    verify = _parse_bool(stage, "verify_cert", fields.get("verify_cert", DEFAULTS["verify_cert"]))

    auth: dict[str, Any] = {
        "auth_url": fields["website"],
        "username": fields["username"],
        "user_domain_name": fields.get("user_domain_name", DEFAULTS["user_domain_name"]),
    }

    system_scope = fields.get("system_scope")
    if system_scope is not None:
        if system_scope.strip().casefold() != "all":
            raise WrapError(
                f"[{stage}] pole 'system_scope' ma niedozwoloną wartość {system_scope!r} (dozwolone: all)"
            )
        conflicting = [name for name in PROJECT_SCOPE_FIELDS if name in fields]
        if conflicting:
            raise WrapError(f"[{stage}] 'system_scope' wyklucza pola: {', '.join(conflicting)}")
        auth["system_scope"] = "all"
    else:
        for name in PROJECT_SCOPE_FIELDS:
            auth[name] = fields.get(name, DEFAULTS[name])

    cloud = {
        "auth": auth,
        "region_name": fields.get("region_name", title),
        "interface": fields.get("interface", DEFAULTS["interface"]),
        "identity_api_version": api_version,
        "verify": verify,
    }
    return cloud, {"auth": {"password": fields["password"]}}


def apply(ctx: Context, options: dict[str, Any]) -> Result:
    backend_name = backend_of(options, ctx.default_backend, "openstack")
    backend = ctx.backends.get(backend_name)
    selector = {k: v for k, v in options.items() if k in backend.SELECTOR}
    wanted_raw = ctx.environ.get("OS_CLOUD", "").strip() or options.get("cloud", "")
    wanted = wanted_raw.strip().casefold() or None
    cloud_name_var = options.get("cloud_name_var", "CLOUD_NAME")

    where, entries = backend.list_items("openstack/list", selector)
    if not entries:
        raise WrapError(f"[openstack/list] brak wpisów ({where})")

    clouds: dict[str, Any] = {}
    secure: dict[str, Any] = {}
    seen: dict[str, str] = {}
    for entry in entries:
        title = entry.title
        folded = title.casefold()
        if wanted and folded != wanted:
            continue
        if folded in seen:
            raise WrapError(
                f"[openstack/list] zduplikowana nazwa chmury '{title}' (koliduje z "
                f"'{seen[folded]}', porównanie bez rozróżniania wielkości liter)"
            )
        seen[folded] = title
        if entry.ref:
            ctx.backends.check_ref(f"openstack/wpis '{title}'", entry.ref)
        item = entry.load()
        clouds[title], secure[title] = build_cloud(Item(title=title, fields=item.fields))

    if not clouds:
        available = ", ".join(sorted(e.title for e in entries))
        raise WrapError(
            f"[openstack/list] żaden wpis ({where}) nie pasuje do OS_CLOUD='{wanted_raw}'. "
            f"Dostępne: {available}"
        )

    # JSON is valid YAML, and needs no YAML library.
    clouds_text = json.dumps({"clouds": clouds}, indent=2)
    secure_text = json.dumps({"clouds": secure}, indent=2)
    if options.get("files", FILES_MEMFD) == FILES_MEMFD:
        # Sealed in-memory files inherited by the server: nothing is left
        # behind when it exits (after exec nobody could clean up).
        clouds_path = secret_fd("wrap-mcp-clouds.yaml", clouds_text)
        secure_path = secret_fd("wrap-mcp-secure.yaml", secure_text)
    else:
        # Same inputs -> same directory and content, so concurrent launchers
        # (terminal + desktop client) can safely replace the files atomically.
        key = f"{backend_name}|{json.dumps(selector, sort_keys=True)}|{wanted or '*'}"
        digest = hashlib.sha256(key.encode()).hexdigest()[:10]
        out = private_dir(ctx.runtime() / f"openstack-{digest}")
        write_private_atomic(out / "clouds.yaml", clouds_text)
        write_private_atomic(out / "secure.yaml", secure_text)
        clouds_path, secure_path = str(out / "clouds.yaml"), str(out / "secure.yaml")
        ctx.note(f"UWAGA: pliki z hasłami OpenStack zostają w {out} po zakończeniu serwera (files = \"tmpfs\")")

    result = Result(
        env={
            "OS_CLIENT_CONFIG_FILE": clouds_path,
            "OS_CLIENT_SECURE_FILE": secure_path,
        }
    )
    if wanted:
        exact = next(iter(clouds))
        result.env["OS_CLOUD"] = exact
        if cloud_name_var:
            result.env[cloud_name_var] = exact
    result.summary.append(f"openstack: {where}, chmury ({len(clouds)}): {', '.join(clouds)}")
    insecure = [name for name, cloud in clouds.items() if cloud["verify"] is False]
    if insecure:
        result.summary.append(
            f"openstack: UWAGA, weryfikacja certyfikatu TLS wyłączona dla: {', '.join(insecure)}"
        )
    return result
