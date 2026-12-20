"""Owner-local evidence, pending actions and mission-phase reservations."""

import json
from copy import deepcopy

from .common import canonical, require, sha
from .config import FRESHNESS_TICKS
from .lawful import host_zone, mission_pair_allowed
from .signals import extract_signals
from .source_zones import SourceZones

SCHEMA = "recap.defender-memory.v2"
MAX_HOSTS, MAX_DIRECTIONS, MAX_RECENT, MAX_BYTES = 256, 81, 32, 1024 * 1024
EVIDENCE_KINDS = ("ATTACKER_HOST", "ROOT_TRACE", "SUS_PID_EVIDENCE", "SCANNED")
WEAK_KINDS = ("SUS_PID_EVIDENCE", "SCANNED")
MAX_WEAK_MARKERS_PER_HOST = 16
EVIDENCE_FIELDS = (
    "kind",
    "fingerprint",
    "first_seen",
    "receipt_tick",
    "known",
    "provenance",
    "raw_receipt_sha256",
    "event_age_known",
)


def _weak_key(evidence):
    return evidence["kind"] + ":" + evidence["fingerprint"]


def _batch(host, tick, items):
    body = {
        "host_id": host,
        "analysis_start_tick": tick,
        "items": sorted((deepcopy(row) for row in items), key=_weak_key),
    }
    return {**body, "batch_id": sha(body)}


def _host(host):
    return {
        "host_id": host,
        "zone": host_zone(host),
        "is_operational_zone": host_zone(host)
        in ("operational_zone_a_subnet", "operational_zone_b_subnet"),
        "is_server": "_server_host_" in host,
        "evidence": {},
        "tierA_last_tick": None,
        "suspid_last_tick": None,
        "scanned_tick": None,
        "evidence_tick": None,
        "analyse_tick": None,
        "analysed_evidence_tick": -1,
        "analysed_since_evidence": False,
        "remove_count": 0,
        "remove_completed_tick": None,
        "reinfection_after_remove": False,
        "restore_count": 0,
        "last_restore_tick": None,
        "last_response_evidence_tick": -1,
        "decoy_present": False,
        "self_decoy_tick": None,
        "last_seen_tick": None,
        "actionable_tierA": False,
        "actionable_pid": False,
        "actionable_scan": False,
        "analysed_weak_batch": None,
        "weak_analysis_markers": {},
        "weak_response_markers": {},
    }


class DefenderMemory:
    def __init__(self, owner):
        require(owner in tuple("blue_agent_" + str(i) for i in range(5)), "canonical Blue owner")
        self.owner, self.tick = owner, -1
        self.hosts, self.directions, self.peers, self.clock = {}, {}, {}, {}
        self.pending, self.recent_actions = None, []
        self.last_receipt_sha256 = None
        self._source_zones = None

    def bind_action_labels(self, labels):
        """Bind this owner's public traffic directions once before the first observation."""
        require(self.tick == -1 and self._source_zones is None, "Labels already bound or in use")
        self._source_zones = SourceZones(self.owner, labels)

    def _ensure_host(self, host):
        require(type(host) is str and host_zone(host) is not None, "lawful host key")
        if host not in self.hosts:
            require(len(self.hosts) < MAX_HOSTS, "host memory cap; explicit stop, no eviction")
            self.hosts[host] = _host(host)
        return self.hosts[host]

    def observe(self, packet, lawful_history):
        signals = extract_signals(packet, lawful_history)
        require(
            packet["agent"] == self.owner and packet["tick"] == self.tick + 1,
            "one consecutive own memory observation",
        )
        self.tick = packet["tick"]
        self.last_receipt_sha256 = signals["receipt_sha256"]
        st = packet["ownstate"]
        for host in st["permissions"]["owned_target_hosts"]:
            self._ensure_host(host)
        # Completion precedes current events. Its conservative watermark includes
        # same-receipt evidence because within-receipt timing is unknown.
        completion = signals["completion"]
        if completion is not None:
            self._complete(completion)
        for tag in signals["tags"]:
            kind = tag["kind"]
            if kind not in EVIDENCE_KINDS:
                continue
            host = tag.get("target_host", tag["host"])
            item = self._ensure_host(host)
            item["last_seen_tick"] = self.tick
            evidence = {k: deepcopy(tag[k]) for k in EVIDENCE_FIELDS}
            evidence.update(
                age=self.tick - tag["first_seen"],
                pre_restore=item["last_restore_tick"] is not None
                and tag["first_seen"] <= item["last_restore_tick"],
                handled=self._handled(item, kind, tag["first_seen"], tag["fingerprint"]),
            )
            old = item["evidence"].get(kind)
            if old is None or (evidence["first_seen"], evidence["fingerprint"]) >= (
                old["first_seen"],
                old["fingerprint"],
            ):
                item["evidence"][kind] = evidence
        for item in self.hosts.values():
            self._refresh(item)
        self._directions(st, signals)
        self._clock(st)
        self._check_size()
        return signals

    def _complete(self, completion):
        d = completion["descriptor"]
        target = d.get("target") or {}
        host = target.get("host_id")
        matches_pending = (
            self.pending is not None
            and self.pending["family"] == d.get("family")
            and self.pending["target"] == d.get("target")
        )
        require(
            matches_pending
            and self.pending["remaining_after"] == 0
            and self.tick == self.pending["start_tick"] + self.pending["duration"],
            "scheduled completion matches full own commitment and clock",
        )
        successful = completion["matched"] and completion["success"] is True and matches_pending
        if host and successful:
            item = self._ensure_host(host)
            if d["family"] == "Restore":
                item["restore_count"] += 1
                item["last_restore_tick"] = self.tick
                item["last_response_evidence_tick"] = self.tick
                item["decoy_present"] = False
                item["analysed_weak_batch"] = None
                item["weak_analysis_markers"].clear()
                item["weak_response_markers"].clear()
                for evidence in item["evidence"].values():
                    evidence.update(pre_restore=True, handled=True)
            elif d["family"] == "Remove":
                item["remove_count"] += 1
                item["remove_completed_tick"] = self.tick
                item["last_response_evidence_tick"] = self.tick
                # A TRUE receipt records this start-bound procedural attempt,
                # never a kill or resolution of evidence arriving while busy.
                batch = self.pending.get("response_batch")
                if batch is not None:
                    for evidence in batch["items"]:
                        item["weak_response_markers"][_weak_key(evidence)] = {
                            "kind": evidence["kind"],
                            "fingerprint": evidence["fingerprint"],
                            "first_seen": evidence["first_seen"],
                            "attempt_start_tick": self.pending["start_tick"],
                            "completion_tick": self.tick,
                            "public_success": True,
                            "effect_known": False,
                        }
                    if (
                        item["analysed_weak_batch"] is not None
                        and item["analysed_weak_batch"]["batch_id"] == batch["batch_id"]
                    ):
                        item["analysed_weak_batch"] = None
            elif d["family"] == "Analyse":
                item["analyse_tick"] = self.tick
                item["analysed_evidence_tick"] = max(
                    item["analysed_evidence_tick"], self.pending["evidence_tick"]
                )
                batch = self.pending.get("analysis_batch")
                if batch is not None and batch["items"]:
                    completed = {**deepcopy(batch), "analysis_completed_tick": self.tick}
                    existing_ready = self.response_batch(host)
                    retained_keys = (
                        {_weak_key(row) for row in existing_ready["items"]}
                        if existing_ready
                        else set()
                    )
                    if existing_ready is None:
                        item["analysed_weak_batch"] = completed
                    for evidence in batch["items"]:
                        if _weak_key(evidence) in retained_keys:
                            continue
                        item["weak_analysis_markers"][_weak_key(evidence)] = {
                            "kind": evidence["kind"],
                            "fingerprint": evidence["fingerprint"],
                            "first_seen": evidence["first_seen"],
                            "analysis_start_tick": batch["analysis_start_tick"],
                            "analysis_completed_tick": self.tick,
                        }
            elif d["family"] == "DeployDecoy":
                item["decoy_present"] = True
                item["self_decoy_tick"] = self.tick
        self._recent(
            {
                "tick": self.tick,
                "kind": "COMPLETION",
                "family": d.get("family"),
                "target": deepcopy(d.get("target")),
                "matched": completion["matched"],
                "success": completion["success"],
                "matched_own_pending": matches_pending,
                "effect_known": False,
            }
        )
        self.pending = None

    def _refresh(self, item):
        # Expired compact markers can be retired: immutable first_seen in the
        # external ledger prevents the same fingerprint from becoming fresh
        # again. Raw observations and the ledger are never deleted here.
        for field in ("weak_analysis_markers", "weak_response_markers"):
            item[field] = {
                key: row
                for key, row in item[field].items()
                if self.tick - row["first_seen"] <= FRESHNESS_TICKS
            }
            require(
                len(item[field]) <= MAX_WEAK_MARKERS_PER_HOST,
                "weak marker cap; no live evidence eviction",
            )
        batch = item["analysed_weak_batch"]
        if batch is not None and not any(
            self._fresh_row(item, row, FRESHNESS_TICKS) for row in batch["items"]
        ):
            item["analysed_weak_batch"] = None
        for evidence in item["evidence"].values():
            evidence["age"] = self.tick - evidence["first_seen"]
            evidence["pre_restore"] = (
                item["last_restore_tick"] is not None
                and evidence["first_seen"] <= item["last_restore_tick"]
            )
            evidence["handled"] = self._handled(
                item, evidence["kind"], evidence["first_seen"], evidence["fingerprint"]
            )
        evidence = item["evidence"]

        def latest(kinds):
            return max((evidence[k]["first_seen"] for k in kinds if k in evidence), default=None)

        item["tierA_last_tick"] = latest(("ATTACKER_HOST", "ROOT_TRACE"))
        item["suspid_last_tick"] = latest(("SUS_PID_EVIDENCE",))
        item["scanned_tick"] = latest(("SCANNED",))
        item["evidence_tick"] = latest(EVIDENCE_KINDS)
        item["reinfection_after_remove"] = (
            item["remove_completed_tick"] is not None
            and item["suspid_last_tick"] is not None
            and item["suspid_last_tick"] > item["remove_completed_tick"]
        )
        flags = self.fresh_host_evidence(item["host_id"])
        item["analysed_since_evidence"] = (flags["pid"] or flags["scanned"]) and not flags[
            "needs_analyse"
        ]
        item.update(
            actionable_tierA=flags["tier_a"],
            actionable_pid=flags["pid"],
            actionable_scan=flags["scanned"],
        )

    @staticmethod
    def _handled(item, kind, first_seen, fingerprint=None):
        if item["last_restore_tick"] is not None and first_seen <= item["last_restore_tick"]:
            return True
        # Remove cannot establish that conditional root or attacker-host traces
        # were addressed; only the weak evidence sequence is consumed.
        return kind in WEAK_KINDS and kind + ":" + str(fingerprint) in item["weak_response_markers"]

    def _fresh_row(self, item, row, max_age):
        return bool(
            row
            and row["known"]
            and 0 <= self.tick - row["first_seen"] <= max_age
            and not self._handled(item, row["kind"], row["first_seen"], row["fingerprint"])
        )

    def response_batch(self, host, max_age=FRESHNESS_TICKS):
        """Fresh analysed PID procedure, never evidence of native infection."""
        item = self.hosts.get(host)
        batch = item.get("analysed_weak_batch") if item is not None else None
        if batch is None:
            return None
        items = [
            row
            for row in batch["items"]
            if self._fresh_row(item, row, max_age)
            and _weak_key(row) in item["weak_analysis_markers"]
        ]
        if not any(row["kind"] == "SUS_PID_EVIDENCE" for row in items):
            return None
        # Keep the original immutable batch identity. Expired members do not
        # create eligibility and their markers are retired independently.
        return deepcopy(batch)

    def fresh_host_evidence(self, host, max_age=8):
        require(type(max_age) is int and max_age >= 0, "nonnegative evidence freshness")
        item = self.hosts.get(host, _host(host))

        def fresh(kind):
            return self._fresh_row(item, item["evidence"].get(kind), max_age)

        a = fresh("ATTACKER_HOST") or fresh("ROOT_TRACE")
        latest_pid, scanned = fresh("SUS_PID_EVIDENCE"), fresh("SCANNED")
        batch = self.response_batch(host, max_age)
        pid = latest_pid or batch is not None
        needs_analyse = any(
            fresh(kind) and _weak_key(item["evidence"][kind]) not in item["weak_analysis_markers"]
            for kind in WEAK_KINDS
        )
        return {
            "tier_a": a,
            "pid": pid,
            "scanned": scanned,
            "needs_analyse": needs_analyse,
            "response_ready": batch is not None,
            "recurrence": pid and item["reinfection_after_remove"],
        }

    def _directions(self, st, signals):
        require(len(st["own_block_reports"]) <= MAX_DIRECTIONS, "direction memory cap")
        previous = self.directions
        self.directions = {}
        for key, report in st["own_block_reports"].items():
            target = json.loads(key)
            old = previous.get(key, {})
            self.directions[key] = {
                "target": target,
                "blocked": report["blocked"],
                "known": type(report["blocked"]) is bool,
                "block_source": report["source"],
                "block_tick": report["receipt_tick"],
                "allowed_now": mission_pair_allowed(
                    target["from_zone"], target["to_owned_zone"], st["phase"]
                ),
                "allowed_next": mission_pair_allowed(
                    target["from_zone"], target["to_owned_zone"], min(2, st["phase"] + 1)
                ),
                "attacker_from_zone_tick": old.get("attacker_from_zone_tick"),
                "echo_8800": deepcopy(old.get("echo_8800", {"UNKNOWN": 0, "own_block_match": 0})),
                "peer_claim": None,
            }
        self.peers = {
            p["sender_claim"]: {
                "zone": p["zone"],
                "status": p["status"],
                "receipt_tick": p["last_receipt_tick"],
                "last_receipt_tick": p["last_receipt_tick"],
                "age": p["report_age"],
                "provenance": "UNAUTHENTICATED_PEER_CLAIM",
                "truth_label": False,
            }
            for p in st["peer_reports"]
        }
        for direction in self.directions.values():
            claims = [
                p for p in self.peers.values() if p["zone"] == direction["target"]["from_zone"]
            ]
            direction["peer_claim"] = claims[0] if claims else None
        for tag in signals["tags"]:
            kind = tag["kind"]
            if kind == "SCANNED":
                # An unresolved, first-seen scan can update one direction only.
                # Known hosts already contribute through ATTACKER_HOST.
                if (
                    self._source_zones is None
                    or st["terminal"]
                    or tag["remote_host_known"]
                    or not tag["new_fingerprint"]
                ):
                    continue
                key = self._source_zones.direction(tag["remote_address"], host_zone(tag["host"]))
            elif kind in ("ATTACKER_HOST", "GREEN_BLOCKED_ECHO"):
                key = canonical(
                    {"from_zone": tag.get("from_zone"), "to_owned_zone": tag.get("to_owned_zone")}
                )
            else:
                continue
            if key not in self.directions:
                continue
            row = self.directions[key]
            if kind in ("ATTACKER_HOST", "SCANNED"):
                old = row["attacker_from_zone_tick"]
                row["attacker_from_zone_tick"] = max(
                    tag["first_seen"], old if old is not None else -1
                )
            elif tag["new_fingerprint"]:
                row["echo_8800"]["UNKNOWN"] += 1
                row["echo_8800"]["own_block_match"] += int(tag["own_block_match"])

    def _clock(self, st):
        q, r = divmod(st["horizon"], 3)
        lengths = [q + int(i < r) for i in range(3)]
        boundary = sum(lengths[: st["phase"] + 1]) if st["phase"] < 2 else None
        self.clock = {
            "phase": st["phase"],
            "horizon": st["horizon"],
            "boundary_action_tick": boundary,
            "ticks_to_boundary": max(0, boundary - self.tick) if boundary is not None else None,
            "next_phase": st["phase"] + 1 if st["phase"] < 2 else None,
            "to_allow": [
                deepcopy(r["target"])
                for r in self.directions.values()
                if r["blocked"] is True and r["allowed_now"]
            ],
            "to_allow_next": [
                deepcopy(r["target"])
                for r in self.directions.values()
                if r["blocked"] is True and r["allowed_next"] and not r["allowed_now"]
            ],
        }

    def note_commit(self, actual):
        d = actual.get("descriptor", actual)
        require(
            type(d) is dict and d.get("mode") in ("START", "CONTINUE"), "actual control descriptor"
        )
        host = (d.get("target") or {}).get("host_id")
        if d["mode"] == "START":
            require(self.pending is None, "cannot start over unresolved own action")
            evidence_tick = self.hosts.get(host, {}).get("evidence_tick")
            item = self.hosts.get(host)
            weak = [
                {k: deepcopy(row[k]) for k in EVIDENCE_FIELDS}
                for kind, row in (item["evidence"].items() if item else [])
                if kind in WEAK_KINDS and self._fresh_row(item, row, FRESHNESS_TICKS)
            ]
            analysis_batch = _batch(host, self.tick, weak) if d["family"] == "Analyse" else None
            response_batch = self.response_batch(host) if d["family"] == "Remove" else None
            self.pending = {
                "family": d["family"],
                "target": deepcopy(d.get("target")),
                "start_tick": self.tick,
                "evidence_tick": evidence_tick if evidence_tick is not None else -1,
                "duration": d["duration"],
                "remaining_after": d["remaining_after"],
                "analysis_batch": analysis_batch,
                "response_batch": response_batch,
            }
        else:
            require(
                self.pending is not None
                and self.pending["family"] == d["family"]
                and self.pending["target"] == d.get("target"),
                "continue must follow actual commitment",
            )
            self.pending["remaining_after"] = d["remaining_after"]
        self._recent(
            {
                "tick": self.tick,
                "kind": "ACTUAL_CONTROL",
                "descriptor_sha256": sha(d),
                "family": d["family"],
                "mode": d["mode"],
                "target": deepcopy(d.get("target")),
            }
        )
        self._check_size()

    def _recent(self, item):
        self.recent_actions.append(item)
        self.recent_actions = self.recent_actions[-MAX_RECENT:]

    def export_state(self):
        return {
            "schema": SCHEMA,
            "owner": self.owner,
            "tick": self.tick,
            "hosts": deepcopy(self.hosts),
            "directions": deepcopy(self.directions),
            "peers": deepcopy(self.peers),
            "clock": deepcopy(self.clock),
            "pending": deepcopy(self.pending),
            "recent_actions": deepcopy(self.recent_actions),
            "last_receipt_sha256": self.last_receipt_sha256,
        }

    def _check_size(self):
        require(
            len(canonical(self.export_state()).encode()) <= MAX_BYTES,
            "bounded policy memory exceeded",
        )
