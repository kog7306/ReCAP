"""Owner-local evidence for file reports observed after a successful Restore.

An acknowledged Restore consumes the eligible evidence for its host. Only a
confirmed successful completion starts a new epoch for that host. A report
seen again in the same epoch refreshes its age while preserving consumption.
"""

from math import isfinite
from typing import NamedTuple

from .defense.common import canonical, require, sha
from .defense.config import FRESHNESS_TICKS as FRESHNESS

MAX_STATE_BYTES = 8 * 1024 * 1024


class _Report(NamedTuple):
    tick: int
    consumed: bool


def _successful(raw):
    result = raw.get("success")
    if isinstance(result, dict):
        return result.get("enum") == "TernaryEnum" and result.get("name") == "TRUE"
    return result is True


def _target_payload(raw, target, owned):
    """Resolve one current target by its owned key or explicit hostname."""
    found = None
    for key, payload in raw.items():
        if not isinstance(payload, dict) or key in ("action", "success", "observation_sources"):
            continue
        info = payload.get("System info")
        name = info.get("Hostname") if isinstance(info, dict) else None
        if key in owned and name not in (None, key):
            if target in (key, name):
                return None
            continue
        if (key if key in owned else name) == target:
            if found is not None:
                return None
            found = payload
    return found


def _reported_files(payload):
    """Return known, qualifying file identities from a well-formed scan."""
    if payload is None or not isinstance(payload.get("Files"), list):
        return []
    reported = []
    for record in payload["Files"]:
        if not isinstance(record, dict):
            return []
        density = record.get("Density")
        if "Density" in record and (type(density) not in (int, float) or not isfinite(density)):
            return []
        signed = record.get("Signed")
        if "Signed" in record and type(signed) is not bool:
            return []
        name, path = record.get("File Name"), record.get("Path")
        if not (isinstance(name, str) and name and isinstance(path, str) and path):
            continue
        dense = density is not None and density >= 0.9
        unsigned_trace = signed is False and name.startswith(("cmd.", "escalate."))
        if dense or unsigned_trace:
            reported.append(record)
    return reported


class _EvidenceView:
    """Overlay fresh report times for one response choice, leaving memory intact."""

    def __init__(self, memory, reports):
        self._memory = memory
        self._reports = reports
        self.hosts = memory.hosts.copy()
        for host, reported_at in reports.items():
            if host in self.hosts:
                item = self.hosts[host].copy()
                old = item.get("tierA_last_tick")
                item["tierA_last_tick"] = max(old if type(old) is int else -1, reported_at)
                self.hosts[host] = item

    def __getattr__(self, name):
        return getattr(self._memory, name)

    def fresh_host_evidence(self, host, max_age=FRESHNESS):
        require(max_age == FRESHNESS, "Inconsistent evidence lifetime")
        flags = self._memory.fresh_host_evidence(host, max_age=max_age).copy()
        if host in self._reports:
            flags["tier_a"] = True
        return flags


class ResponseLedger:
    """Per-host restoration epochs and evidence held by one owner."""

    def __init__(self):
        self.restored_at = {}
        self.reports = {}

    def observe_completion(self, family, host, tick, packet, history):
        """Apply an owner-matched completion after the controller checks its clock."""
        raw = history["state"]["last_raw"]
        if not _successful(raw):
            return
        owned = packet["ownstate"]["permissions"]["owned_target_hosts"]
        require(host in owned, "Completion outside the owner's assigned hosts")
        if family == "Restore":
            self.restored_at[host] = tick
            self.reports[host] = {}
        elif family == "Analyse" and host in self.restored_at and tick > self.restored_at[host]:
            payload = _target_payload(raw, host, owned)
            signatures = history["state"].get("signatures", {})
            for record in _reported_files(payload):
                fingerprint = sha({"host": host, "container": "Files", "record": record})
                signature = signatures.get(fingerprint)
                if not isinstance(signature, dict):
                    continue
                first = signature.get("first_seen")
                if (
                    type(first) is not int
                    or not 0 <= first <= tick
                    or signature.get("host") != host
                    or signature.get("container") != "Files"
                ):
                    continue
                identity = sha([record["File Name"], record["Path"]])
                previous = self.reports[host].get(identity)
                consumed = previous is not None and previous.consumed
                self.reports[host][identity] = _Report(tick, consumed)
        else:
            return
        size = len(canonical([self.restored_at, self.reports]).encode("utf-8"))
        require(size <= MAX_STATE_BYTES, "Response history exceeds the safe state bound")

    def _eligible(self, host, tick):
        for identity, report in self.reports.get(host, {}).items():
            if not report.consumed and 0 <= tick - report.tick <= FRESHNESS:
                yield identity, report

    def consume(self, host, tick):
        """Consume all fresh reports once the host's Restore actually starts."""
        for identity, report in self._eligible(host, tick):
            self.reports[host][identity] = _Report(report.tick, True)

    def choose(self, bridge):
        """Let fresh reports support Restore under the standard priority rules."""
        reference = bridge.reference_choice()
        rule = (reference.get("decision_reason") or {}).get("rule_id")
        if bridge.packet["busy"] or rule in (
            "R1_RELEASE_CURRENT_ALLOWED",
            "R1P_RELEASE_NEXT_PHASE",
        ):
            return reference

        # The most recent report time participates in the normal host ordering.
        # The base selector still reserves time for required phase transitions.
        latest = {}
        for host in self.reports:
            for _, report in self._eligible(host, bridge.tick):
                latest[host] = max(latest.get(host, -1), report.tick)
        if not latest:
            return reference

        view = _EvidenceView(bridge.memory, latest)
        row, reason = bridge.selector._choose(bridge.packet, bridge.rows, view)
        descriptor = row["descriptor"]
        if descriptor["family"] != "Restore" or descriptor["mode"] != "START":
            return reference
        if row == reference["row"]:
            return reference
        return {"row": row, "decision_reason": reason, "message_byte": bridge.message_for(row)}
