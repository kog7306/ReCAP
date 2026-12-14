"""Canonical identifiers and input checks shared by the response policy."""

from __future__ import annotations

import hashlib
import json

PACKET_SCHEMA = "recap.lawful-packet.v1"
LEDGER_SCHEMA = "recap.own-evidence-ledger.v1"

OWNERS = tuple(f"blue_agent_{i}" for i in range(5))
FAMILIES = (
    "Sleep",
    "Monitor",
    "Analyse",
    "DeployDecoy",
    "Remove",
    "Restore",
    "BlockTrafficZone",
    "AllowTrafficZone",
)


DURATIONS = dict(zip(FAMILIES, (1, 1, 2, 2, 3, 5, 1, 1)))
OWNED_ZONES = {
    OWNERS[0]: ("restricted_zone_a_subnet",),
    OWNERS[1]: ("operational_zone_a_subnet",),
    OWNERS[2]: ("restricted_zone_b_subnet",),
    OWNERS[3]: ("operational_zone_b_subnet",),
    OWNERS[4]: ("public_access_zone_subnet", "admin_network_subnet", "office_network_subnet"),
}
ZONES = tuple(z for zs in OWNED_ZONES.values() for z in zs) + (
    "contractor_network_subnet",
    "internet_subnet",
)


def phase_at_observation(t, horizon):
    q, r = divmod(horizon, 3)
    lengths = [q + int(i < r) for i in range(3)]
    step = max(0, t - 1)
    return 0 if step < lengths[0] else 1 if step < sum(lengths[:2]) else 2


def host_zone(host):
    return next((z for z in ZONES if type(host) is str and host.startswith(z + "_")), None)


class ContractError(ValueError):
    """Invalid data must not silently become a successful or zero-valued record."""


def require(condition, message):
    if not condition:
        raise ContractError(message)


def canonical(value):
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    )


def sha(value):
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def integer(value, name, low=0, high=None):
    require(type(value) is int and value >= low and (high is None or value <= high), name)
    return value
