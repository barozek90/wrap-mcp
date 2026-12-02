"""Command line entry point: ``wrap-mcp [options] -- COMMAND [ARGS...]``."""

from __future__ import annotations

import argparse
import os
import sys

from wrap_mcp import __version__
from wrap_mcp.backends import REGISTRY as BACKENDS
from wrap_mcp.errors import WrapError
from wrap_mcp.launcher import execute, prepare


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="wrap-mcp",
        description=(
            "Read entries from 1Password, Bitwarden/Vaultwarden, HashiCorp Vault or KeePassXC "
            "and start an MCP server with them (environment variables, OpenStack clouds.yaml)."
        ),
    )
    parser.add_argument("--profile",
                        help="profile name (~/.config/wrap-mcp/profiles/NAME.toml or built-in "
                             "'default' / 'openstack'); default: 'default'")
    parser.add_argument("--profile-file", help="explicit path to a profile TOML file")
    parser.add_argument("--backend",
                        help=f"default backend, overrides the profile ({', '.join(BACKENDS)})")
    parser.add_argument("--no-resolve-env", action="store_true",
                        help="do not resolve references (op://, bw://, vault://, kp://) found in the environment")
    parser.add_argument("--check", action="store_true",
                        help="prepare everything, print a summary (no secrets) and exit without starting the server")
    parser.add_argument("--debug", action="store_true", help="print environment diagnostics to stderr")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("command", nargs=argparse.REMAINDER,
                        help="server command and its arguments, after '--'")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        prepared = prepare(args, os.environ)
        if args.check:
            print(f"profil: {prepared.profile.name} ({prepared.profile.source})")
            print(f"domyślny backend: {prepared.profile.backend}")
            print(f"polecenie: {prepared.command or '<nie podano>'}")
            for line in prepared.summary:
                print(line)
            print(f"zmienne ustawiane dla serwera: {', '.join(prepared.set_vars) or '<brak>'}")
            return 0
        execute(prepared)
    except WrapError as exc:
        print(f"wrap-mcp: BŁĄD {exc}", file=sys.stderr)
        return 1
    return 0
