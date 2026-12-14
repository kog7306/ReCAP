"""Response priority and message selection for one CAGE4 Blue owner."""

from copy import deepcopy

from .common import OWNERS, canonical, require
from .config import DEFAULT_LIMITS, FRESHNESS_TICKS
from .lawful import OWNED_ZONES, host_zone, mission_pair_allowed


class DefenderPolicy:
    """Choose a response based on acknowledged actions and the current legal menu."""

    def __init__(self, owner):
        require(owner in OWNERS, "Unknown Blue owner")
        self.owner = owner
        self.limits = DEFAULT_LIMITS

    def _host_order(self, row, memory):
        h = row["descriptor"]["target"]["host_id"]
        data = memory.hosts.get(h, {})
        latest = max(
            (data.get(k) if type(data.get(k)) is int else -1)
            for k in ("tierA_last_tick", "suspid_last_tick", "scanned_tick")
        )
        zone = host_zone(h) or ""
        return (
            not zone.startswith("operational_zone_"),
            "_server_" not in h,
            -latest,
            h,
            row["key"],
        )

    @staticmethod
    def _direction_order(row, memory):
        d = row["descriptor"]["target"]
        info = memory.directions.get(canonical(d), {})
        last = info.get("attacker_from_zone_tick")
        return (
            -(last if type(last) is int else -1),
            d["from_zone"],
            d["to_owned_zone"],
            row["key"],
        )

    def _response_order(self, row, memory):
        host = row["descriptor"]["target"]["host_id"]
        batch = memory.response_batch(host, max_age=FRESHNESS_TICKS)
        require(batch is not None, "response ordering requires a fresh analysed PID batch")
        return (batch["analysis_completed_tick"], *self._host_order(row, memory))

    def _choose(self, packet, rows, memory):
        """Return a lawful row plus compact, descriptive rule evidence."""
        clock = memory.clock
        now = {canonical(t) for t in clock["to_allow"]}
        upcoming = {canonical(t) for t in clock["to_allow_next"]}
        slots = clock.get("ticks_to_boundary")
        reason = {
            "rule_id": None,
            "to_allow_size": len(now),
            "to_allow_next_size": len(upcoming),
            "boundary_action_tick": clock.get("boundary_action_tick"),
            "release_slots_remaining": slots,
            "reservation_filtered_count": 0,
            "conditional_evidence_not_truth": True,
            "support_not_utility": True,
        }

        def pick(group, rule):
            if not group:
                return None
            d = group[0]["descriptor"]
            order = (
                (lambda r: self._direction_order(r, memory))
                if d["family"] in ("AllowTrafficZone", "BlockTrafficZone")
                else (lambda r: self._response_order(r, memory))
                if d["family"] == "Remove" and d["mode"] == "START"
                else (lambda r: self._host_order(r, memory))
                if d["target"]
                else (lambda r: r["key"])
            )
            row = min(group, key=order)
            reason["rule_id"] = rule
            reason["eligible_rule_candidates"] = len(group)
            target = row["descriptor"]["target"] or {}
            if "host_id" in target:
                reason["evidence"] = deepcopy(
                    memory.fresh_host_evidence(target["host_id"], max_age=FRESHNESS_TICKS)
                )
                reason["target_order"] = "OPERATIONAL_SERVER_RECENCY_HOST"
                if d["family"] == "Remove":
                    batch = (
                        memory.response_batch(target["host_id"], max_age=FRESHNESS_TICKS)
                        if d["mode"] == "START"
                        else (memory.pending or {}).get("response_batch")
                    )
                    if batch is not None:
                        reason.update(
                            analysis_batch_id=batch["batch_id"],
                            analysis_start_tick=batch["analysis_start_tick"],
                            analysis_completed_tick=batch["analysis_completed_tick"],
                            response_batch_size=len(batch["items"]),
                            procedural_response_not_effect=True,
                            target_order=(
                                "OLDEST_ANALYSED_BATCH_THEN_HOST_PRIORITY"
                                if d["mode"] == "START"
                                else "EXISTING_OWN_COMMITMENT"
                            ),
                        )
            elif "from_zone" in target:
                reason["target_order"] = "DIRECTION_EVIDENCE_RECENCY_NAME"
            else:
                reason["target_order"] = "CANONICAL"
            return row, reason

        if packet["busy"]:
            return pick(rows, "R0_CONTINUE_OBSERVATION_UPDATED")
        allow_rows = [r for r in rows if r["descriptor"]["family"] == "AllowTrafficZone"]
        match = pick(
            [r for r in allow_rows if canonical(r["descriptor"]["target"]) in now],
            "R1_RELEASE_CURRENT_ALLOWED",
        )
        if match:
            return match
        # N one-tick releases need N free action slots before the boundary.
        # Start earlier than boundary-1 when several directions remain blocked.
        if upcoming and slots is not None and slots <= len(upcoming):
            match = pick(
                [r for r in allow_rows if canonical(r["descriptor"]["target"]) in upcoming],
                "R1P_RELEASE_NEXT_PHASE",
            )
            if match:
                return match

        safe = []
        for row in rows:
            d = row["descriptor"]
            if d["family"] == "BlockTrafficZone":
                target = d["target"]
                if mission_pair_allowed(
                    target["from_zone"], target["to_owned_zone"], packet["ownstate"]["phase"]
                ):
                    continue
                # A new block may itself create an extra release obligation.
                next_phase = clock.get("next_phase")
                additional = int(
                    next_phase is not None
                    and mission_pair_allowed(
                        target["from_zone"], target["to_owned_zone"], next_phase
                    )
                )
            else:
                additional = 0
            reserved = len(upcoming) + additional
            if reserved and slots is not None and d["duration"] > slots - reserved:
                reason["reservation_filtered_count"] += 1
                continue
            safe.append(row)

        def host_rows(family, predicate):
            return [
                r
                for r in safe
                if r["descriptor"]["family"] == family
                and predicate(
                    memory.fresh_host_evidence(
                        r["descriptor"]["target"]["host_id"], max_age=FRESHNESS_TICKS
                    )
                )
            ]

        for family, rule, predicate in (
            ("Restore", "R2_CONDITIONAL_STRONG_RESTORE", lambda e: e["tier_a"]),
            ("Remove", "R4_ANALYSED_PID_PROCEDURAL_REMOVE", lambda e: e["response_ready"]),
            (
                "Analyse",
                "R3_WEAK_EVIDENCE_ANALYSE",
                lambda e: (
                    (e["pid"] or e["scanned"]) and e["needs_analyse"] and not e["response_ready"]
                ),
            ),
        ):
            match = pick(host_rows(family, predicate), rule)
            if match:
                return match

        block = []
        for row in safe:
            if row["descriptor"]["family"] != "BlockTrafficZone":
                continue
            data = memory.directions.get(canonical(row["descriptor"]["target"]), {})
            when = data.get("attacker_from_zone_tick")
            fresh = type(when) is int and 0 <= packet["tick"] - when <= FRESHNESS_TICKS
            # Status bytes describe a peer's own activity, not attacker origin.
            # Keep them in memory but do not turn them into a Block trigger.
            if data.get("known") is True and data.get("blocked") is False and fresh:
                block.append(row)
        match = pick(block, "R5_FRESH_OWN_DIRECTION_BLOCK")
        if match:
            return match

        decoy = []
        for row in safe:
            if row["descriptor"]["family"] != "DeployDecoy":
                continue
            host = row["descriptor"]["target"]["host_id"]
            data = memory.hosts.get(host, {})
            e = memory.fresh_host_evidence(host, max_age=FRESHNESS_TICKS)
            if (
                "_server_" in host
                and not data.get("decoy_present")
                and not data.get("decoy_ever_succeeded", data.get("self_decoy_tick") is not None)
                and not (e["tier_a"] or e["pid"] or e["scanned"])
            ):
                decoy.append(row)
        match = pick(decoy, "R7_INITIAL_SERVER_DECOY")
        if match:
            return match
        # Sleep may be needed while reserving release slots. No covert fallback
        # to Monitor, a random action, or a forbidden mission-pair Block.
        match = pick([r for r in rows if r["descriptor"]["family"] == "Sleep"], "R8_SLEEP")
        require(match is not None, "NO_SAFE_DEFAULT_SLEEP")
        return match

    def _message(self, row, packet):
        d = row["descriptor"]
        statuses = {
            "Analyse": 2,
            "Remove": 3,
            "BlockTrafficZone": 3,
            "Restore": 4,
            "AllowTrafficZone": 4,
            "DeployDecoy": 7,
        }
        status = 0 if packet["busy"] else statuses.get(d["family"], 0)
        target = d["target"] or {}
        zone = target.get("to_owned_zone") or host_zone(target.get("host_id"))
        if status and zone in OWNED_ZONES[self.owner]:
            byte = (int(self.owner[-1]) << 5) | (OWNED_ZONES[self.owner].index(zone) << 3) | status
            if byte in row["message_codes"]:
                return byte
        require(0 in row["message_codes"], "lawful NOP required when no supported message")
        return 0
