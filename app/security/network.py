"""Network exposure policy: who may reach the API and under which Host names.

Two checks live here:

* :func:`check_bind_safety` refuses to start the API on a non-loopback address
  while ``app.api_key`` is empty. Upstream only logs a warning, which is easy to
  miss and leaves every paid provider credit open to the LAN.
* :func:`parse_allowed_hosts` feeds Starlette's ``TrustedHostMiddleware``. A Host
  allow-list is the standard defence against DNS rebinding, where a web page on
  ``evil.example`` re-resolves to your server's IP and calls the API from your
  own browser with a matching Origin.
"""

from __future__ import annotations

import ipaddress
from collections.abc import Iterable, Mapping

ALLOW_UNAUTHENTICATED_ENV = "MPT_ALLOW_UNAUTHENTICATED_BIND"
DEFAULT_ALLOWED_HOSTS: tuple[str, ...] = ("localhost", "127.0.0.1")
_TRUTHY = {"1", "true", "yes", "on"}


class UnsafeBindError(RuntimeError):
    """Raised when the API would listen beyond loopback without a key."""


def is_loopback_host(host: str) -> bool:
    """True for ``localhost`` and loopback IPs; False for wildcard/LAN addresses."""
    candidate = (host or "").strip().strip("[]").lower()
    if candidate == "localhost":
        return True
    try:
        return ipaddress.ip_address(candidate).is_loopback
    except ValueError:
        # A hostname other than localhost may resolve anywhere; treat as exposed.
        return False


def check_bind_safety(
    listen_host: str, api_key: object, environ: Mapping[str, str]
) -> None:
    """Fail closed when the API would be reachable from the network without auth.

    Set ``MPT_ALLOW_UNAUTHENTICATED_BIND=1`` to opt out explicitly, e.g. when a
    separate firewall or authenticating proxy is the only path to the port.
    """
    if is_loopback_host(listen_host):
        return
    if isinstance(api_key, str) and api_key.strip():
        return
    if environ.get(ALLOW_UNAUTHENTICATED_ENV, "").strip().lower() in _TRUTHY:
        return
    raise UnsafeBindError(
        f"refusing to listen on {listen_host!r} without app.api_key. "
        "Set app.api_key (or MPT__APP__API_KEY), bind to 127.0.0.1, or set "
        f"{ALLOW_UNAUTHENTICATED_ENV}=1 if another layer enforces auth."
    )


def parse_allowed_hosts(raw: object) -> list[str]:
    """Normalize the ``app.allowed_hosts`` setting into a host list.

    Accepts a TOML list or a comma-separated string (the form env overrides
    produce). Empty or missing means the safe default, localhost only. ``"*"``
    disables the check and must be written explicitly.
    """
    if raw is None:
        items: Iterable[object] = ()
    elif isinstance(raw, str):
        items = raw.split(",")
    elif isinstance(raw, (list, tuple)):
        items = raw
    else:
        raise ValueError("app.allowed_hosts must be a list or comma-separated string")

    hosts = []
    for item in items:
        host = str(item).strip().lower()
        if host and host not in hosts:
            hosts.append(host)
    return hosts or list(DEFAULT_ALLOWED_HOSTS)


def is_truthy(raw: object) -> bool:
    """Interpret a config flag that may be a TOML bool or an env-var string."""
    if isinstance(raw, bool):
        return raw
    return str(raw or "").strip().lower() in _TRUTHY
