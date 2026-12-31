"""Tell the backend which address a relayed call came from.

The hosted server calls the backend over the Docker overlay, so the backend sees this
container's address for every customer it serves. One count there must follow the
customer instead: unverified agent trial keys used per network (2026-12-30, the backend's
app/core/agent_trial_use.py), which every key used through this server skipped.

So each backend call carries what this server received, judged by nothing here:

- `x-vaquill-relay-forwarded-for`: the `X-Forwarded-For` it received, followed by its own
  TCP peer, which is the chain a transparent proxy would pass on;
- `x-vaquill-relay-cf-connecting-ip`: the `CF-Connecting-IP` it received.

The backend walks that chain exactly as it walks one Traefik forwards
(`rate_limit.relayed_client_ip`), and reads it only from a caller on our own overlay, so
a value forged at this server's origin is ignored there. Names are lowercase on purpose
(see `oauth.py`: a Cloudflare rule once matched a header name case-sensitively).
"""

from __future__ import annotations

RELAY_FORWARDED_FOR = "x-vaquill-relay-forwarded-for"
RELAY_CF_CONNECTING_IP = "x-vaquill-relay-cf-connecting-ip"

#: Entries kept, counted from the right. The backend reads at most 32 forwarded hops.
_MAX_ENTRIES = 32
#: Longest single entry kept: an address with a port in brackets fits easily.
_MAX_ENTRY = 64


def _clean(value: str) -> str | None:
    value = value.strip()
    if (
        not value
        or len(value) > _MAX_ENTRY
        or not value.isascii()
        or not value.isprintable()
    ):
        return None
    return value


def relay_headers(scope: object) -> dict[str, str]:
    """The relay headers for one inbound ASGI request. Never raises; {} when there is nothing."""
    try:
        forwarded: list[str] = []
        cf_connecting_ip: str | None = None
        for name, raw in scope.get("headers") or []:  # type: ignore[union-attr]
            key = name.lower()
            if key == b"x-forwarded-for":
                # Repeated headers concatenate left to right, as the backend reads them.
                forwarded.extend(raw.decode("latin-1").split(","))
            elif key == b"cf-connecting-ip":
                cf_connecting_ip = _clean(raw.decode("latin-1"))
        # An entry unfit to send stays as `unknown`, never dropped: the backend stops its
        # walk at an entry that is not an address, and dropping one would let the entries
        # to its left, which the client chose, be read in its place.
        chain = [_clean(part) or "unknown" for part in forwarded if part.strip()]
        client = scope.get("client")  # type: ignore[union-attr]
        peer = _clean(str(client[0])) if client and client[0] else None
        if peer:
            chain.append(peer)
        out: dict[str, str] = {}
        if chain:
            out[RELAY_FORWARDED_FOR] = ", ".join(chain[-_MAX_ENTRIES:])
        if cf_connecting_ip:
            out[RELAY_CF_CONNECTING_IP] = cf_connecting_ip
        return out
    except Exception:
        return {}
