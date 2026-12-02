"""Providers: what to prepare for the server (variables, config files)."""

from types import ModuleType

from wrap_mcp.providers import envvars, openstack

REGISTRY: dict[str, ModuleType] = {m.NAME: m for m in (envvars, openstack)}
