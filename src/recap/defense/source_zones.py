"""Resolve incoming directions from one owner's public CAGE4 action labels."""

from ipaddress import IPv4Address, IPv4Network
import re

from .common import OWNED_ZONES, ZONES, canonical, require


_BLOCK = re.compile(r"BlockTrafficZone (\S+) \(([^)]+)\) <- (\S+) \(([^)]+)\)")


class SourceZones:
    """A fixed, owner-local map for one Enterprise episode."""

    def __init__(self, owner, labels):
        networks = {}
        routes = set()
        for label in labels:
            match = _BLOCK.fullmatch(label)
            if not match:
                continue
            dst, dst_cidr, src, src_cidr = match.groups()
            require(
                dst in OWNED_ZONES[owner] and src in ZONES and src != dst,
                "Traffic label outside the owner's directions",
            )
            for zone, cidr in ((dst, dst_cidr), (src, src_cidr)):
                network = IPv4Network(cidr)
                require(networks.setdefault(zone, network) == network, "Conflicting subnet labels")
            routes.add((src, dst))

        # Validate at reset so a changed simulator label format cannot silently
        # disable direction inference or assign one address to multiple zones.
        expected = len(OWNED_ZONES[owner]) * (len(ZONES) - 1)
        require(len(routes) == expected, "Incomplete CAGE4 traffic labels")
        for zone, network in networks.items():
            for other, subnet in networks.items():
                if zone != other:
                    require(not network.overlaps(subnet), "Overlapping subnet labels")

        self._incoming = {
            dst: tuple(
                (networks[src], canonical({"from_zone": src, "to_owned_zone": dst}))
                for src in ZONES
                if (src, dst) in routes
            )
            for dst in OWNED_ZONES[owner]
        }

    def direction(self, remote_address, destination):
        """Return only a direction key. No remote host identity is inferred."""
        try:
            address = IPv4Address(remote_address)
        except (TypeError, ValueError):
            return None
        for network, key in self._incoming.get(destination, ()):
            if address in network:
                return key
        return None
