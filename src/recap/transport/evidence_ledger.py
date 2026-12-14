"""Lossless normalized own receipts plus explicit, non-oracular local summaries."""

import copy
import enum
import hashlib
import math

from ..defense.common import LEDGER_SCHEMA, canonical, host_zone
from .message_codec import receive


def normalize(value):
    if value is None or type(value) in (str, bool, int):
        return value
    if isinstance(value, enum.Enum):
        return {"enum": type(value).__name__, "name": value.name}
    if isinstance(value, float):
        return value if math.isfinite(value) else {"nonfinite": str(value)}
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            key = str(key)
            if key in result:
                raise ValueError("normalization key collision")
            result[key] = normalize(item)
        return result
    if isinstance(value, (list, tuple)):
        return [normalize(v) for v in value]
    if hasattr(value, "tolist"):
        return normalize(value.tolist())
    if type(value).__module__ == "ipaddress":
        return str(value)
    if type(value).__module__.startswith("CybORG.Simulator.Actions"):
        # Public action display is preserved; private Python action internals are not traversed.
        return {"action_class": type(value).__name__, "display": str(value)}
    raise TypeError("unsupported public observation value: " + type(value).__name__)


def success_value(value):
    if type(value) is bool:
        return value
    if isinstance(value, dict) and value.get("enum") == "TernaryEnum":
        return {"TRUE": True, "FALSE": False}.get(value.get("name"))
    return None


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def host_records(raw, aliases=None):
    for key, value in raw.items():
        if not isinstance(value, dict) or key in ("success", "action", "message"):
            continue
        host = value.get("System info", {}).get("Hostname", (aliases or {}).get(key, key))
        if host_zone(host) is not None:
            yield str(host), value


def evidence_collections(data):
    """Public collections, with process identity and connection events separate.

    Presence of an explicit empty list is reported negative evidence. A missing
    or malformed collection is not a negative observation.
    """
    processes = data.get("Processes")
    if isinstance(processes, list):
        yield (
            "Processes",
            [
                {k: v for k, v in p.items() if k != "Connections"} if isinstance(p, dict) else p
                for p in processes
            ],
        )
        for process in processes:
            if isinstance(process, dict) and isinstance(process.get("Connections"), list):
                yield "Connections", process["Connections"]
    for kind in ("Connections", "Files"):
        if isinstance(data.get(kind), list):
            yield kind, data[kind]


class EvidenceLedger:
    def __init__(self, agent, *, max_receipt_bytes=128 * 1024 * 1024):
        self.agent = agent
        self.max_receipt_bytes = max_receipt_bytes
        self.tick = -1
        self.raw_receipts = []
        self.raw_bytes = 0
        self.hosts = {}
        self.address_aliases = {}
        self.unresolved_host_receipts = []
        self.signatures = {}
        self.new_evidence = []
        self.reported_evidence = set()
        self.peer_last = {}
        self.peer_receipts = []
        self.commits = []
        self.completions = []
        self.last_raw = None

    def observe(self, raw, tick, expected_completion=None):
        """Record a normalized observation and its scheduled completion, if any."""
        if type(tick) is not int or tick != self.tick + 1:
            raise ValueError("one consecutive own observation per tick")
        if not isinstance(raw, dict) or any(
            k in raw
            for k in ("True", "true_state", "reward", "rewards", "evaluation", "private_targets")
        ):
            raise ValueError("raw own observation only, no truth/reward envelope")
        if any(str(k).startswith("blue_agent_") for k in raw):
            raise ValueError("joint agent observation rejected")
        size = len(canonical(raw).encode())
        if self.raw_bytes + size > self.max_receipt_bytes:
            raise MemoryError("raw receipt limit; no silent history truncation")
        # An agent may lawfully receive facts about a foreign host. Preserve
        # those facts; ownership constrains actions, not received information.
        for host, data in host_records(raw, self.address_aliases):
            for interface in data.get("Interface", []):
                address = interface.get("ip_address")
                if isinstance(address, str):
                    previous = self.address_aliases.get(address, host)
                    self.address_aliases[address] = host if previous == host else None
        for key, data in raw.items():
            if isinstance(data, dict) and host_zone(
                data.get("System info", {}).get("Hostname", "")
            ):
                host = data["System info"]["Hostname"]
                if key != host:
                    previous = self.address_aliases.get(key, host)
                    self.address_aliases[key] = host if previous == host else None
        self.tick = tick
        self.raw_bytes += size
        self.raw_receipts.append({"tick": tick, "raw": copy.deepcopy(raw), "sha256": digest(raw)})
        self.last_raw = raw
        self.new_evidence = []
        for host, data in host_records(raw, self.address_aliases):
            item = self.hosts.setdefault(
                host, {"containers": {}, "first_receipt_tick": tick, "last_receipt_tick": tick}
            )
            item["last_receipt_tick"] = tick
            last_self_tick = next(
                (
                    r["tick"]
                    for r in reversed(self.commits)
                    if (r["descriptor"].get("target") or {}).get("host_id") == host
                ),
                None,
            )
            completed_here = (
                expected_completion is not None
                and (expected_completion.get("target") or {}).get("host_id") == host
            )
            for container, records in data.items():
                item["containers"][container] = {
                    "value": copy.deepcopy(records),
                    "receipt_tick": tick,
                    "event_tick": None,
                    "origin": "UNKNOWN_OR_MIXED",
                    "self_completion_window": completed_here,
                    "last_self_commit_tick": last_self_tick,
                    "self_relation_is_causation": False,
                }
            for container, records in evidence_collections(data):
                for record in records:
                    # Fingerprint event content, never refresh first_seen on repeated receipts.
                    fingerprint = digest({"host": host, "container": container, "record": record})
                    if fingerprint not in self.signatures:
                        self.signatures[fingerprint] = {
                            "first_seen": tick,
                            "last_receipt": tick,
                            "host": host,
                            "container": container,
                            "origin": "UNKNOWN_OR_MIXED",
                        }
                        if tick > 0:
                            self.new_evidence.append(fingerprint)
                    else:
                        self.signatures[fingerprint]["last_receipt"] = tick
        packets = raw.get("message", [])
        receipt = receive(packets, owner=self.agent, tick=tick)
        for item in self.peer_last.values():
            item.update(received_this_tick=False, report_age=tick - item["last_receipt_tick"])
        for sender in receipt["duplicate_senders"]:
            if sender in self.peer_last:
                self.peer_last[sender]["current_receipt_invalid"] = True
        for item in receipt["reports"]:
            old = self.peer_last.get(item["sender_claim"])
            item["same_byte_refresh"] = old is not None and old["byte"] == item["byte"]
            self.peer_last[item["sender_claim"]] = item
        self.peer_receipts.append({"tick": tick, **receipt})
        if expected_completion is not None:
            self.completions.append(
                {
                    "tick": tick,
                    "descriptor": copy.deepcopy(expected_completion),
                    "scheduled_completion": True,
                    "public_success": success_value(raw.get("success")),
                    "effect": None,
                    "action_receipt": copy.deepcopy(raw.get("action")),
                }
            )

    def commit(self, descriptor, message_code):
        self.commits.append(
            {
                "tick": self.tick,
                "descriptor": copy.deepcopy(descriptor),
                "message_code": message_code,
            }
        )
        if message_code & 7 == 1:
            from .message_codec import decode

            zone = decode(message_code)["zone"]
            self.reported_evidence.update(
                k for k in self.new_evidence if host_zone(self.signatures[k]["host"]) == zone
            )

    def fresh_zones(self):
        return {
            host_zone(self.signatures[k]["host"])
            for k in self.new_evidence
            if k not in self.reported_evidence
        }

    def history_view(self):
        """Borrow the current history for a synchronous, read-only policy call."""
        state = dict(vars(self))
        state["reported_evidence"] = sorted(self.reported_evidence)
        return {"schema": LEDGER_SCHEMA, "state": state}

    def export_state(self):
        """Return a detached copy safe to retain across later ticks."""
        return copy.deepcopy(self.history_view())
