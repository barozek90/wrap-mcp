"""Error type shown to the user (stage + parameter, never secret values)."""


class WrapError(Exception):
    """A problem the user can fix; printed as ``wrap-mcp: BŁĄD <message>``."""
