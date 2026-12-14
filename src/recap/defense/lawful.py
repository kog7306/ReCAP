"""Check public permissions, observations and action ownership at the policy boundary."""

from .common import (
    DURATIONS,
    FAMILIES,
    LEDGER_SCHEMA,
    PACKET_SCHEMA,
    OWNED_ZONES,
    OWNERS,
    ZONES,
    canonical,
    host_zone,
    integer,
    phase_at_observation,
    require,
    sha,
)

PACKET_KEYS = {"schema", "agent", "tick", "busy", "candidates", "ownstate", "raw_receipt_ref"}
STATE_KEYS = {
    "agent",
    "tick",
    "horizon",
    "phase",
    "next_transition_phase",
    "terminal",
    "busy",
    "pending",
    "owned_zones",
    "permissions",
    "known_hosts",
    "own_block_reports",
    "firewall_unknown_pairs",
    "peer_reports",
    "current_peer_receipt",
    "previous_actual_control",
    "scheduled_completion",
    "actual_effect",
}
DESCRIPTOR_KEYS = {"family", "mode", "duration", "remaining_before", "remaining_after", "target"}
LEDGER_KEYS = {
    "agent",
    "max_receipt_bytes",
    "tick",
    "raw_receipts",
    "raw_bytes",
    "hosts",
    "address_aliases",
    "unresolved_host_receipts",
    "signatures",
    "new_evidence",
    "reported_evidence",
    "peer_last",
    "peer_receipts",
    "commits",
    "completions",
    "last_raw",
}
FORBIDDEN = {
    "True",
    "true_state",
    "truth",
    "red_truth",
    "green_truth",
    "private_targets",
    "evaluation",
    "evaluation_only",
    "future",
    "future_events",
    "reward",
    "rewards",
    "labels",
    "Y",
    "privileged_state",
    "injection_spec",
    "injection_event",
    "red_state",
    "green_state",
}
KINDS = ("Processes", "Connections", "Files")


def reject_private(value):
    if isinstance(value, dict):
        require(not (set(value) & FORBIDDEN), "evaluation/private/future envelope prohibited")
        for v in value.values():
            reject_private(v)
    elif isinstance(value, (tuple, list)):
        for v in value:
            reject_private(v)


def mission_pair_allowed(src, dst, phase):
    hq = ("public_access_zone_subnet", "admin_network_subnet", "office_network_subnet")
    c, ra, oa, rb, ob = (
        "contractor_network_subnet",
        "restricted_zone_a_subnet",
        "operational_zone_a_subnet",
        "restricted_zone_b_subnet",
        "operational_zone_b_subnet",
    )
    pairs = {(h, z) for h in hq for z in (c, ra, rb)}
    pairs.update(
        ((ra, c), (oa, ra), (rb, c), (rb, ra), (ob, rb))
        if phase == 0
        else ((rb, c), (ob, rb))
        if phase == 1
        else ((ra, c), (oa, ra))
    )
    return src == dst or (src, dst) in pairs or (dst, src) in pairs


def validate_packet(packet, owner, limits):
    require(type(packet) is dict and set(packet) == PACKET_KEYS, "exact lawful packet namespace")
    reject_private(packet)
    require(
        packet["schema"] == PACKET_SCHEMA and packet["agent"] == owner,
        "lawful packet/owner",
    )
    t = integer(packet["tick"], "tick", 0, 10**6)
    st = packet["ownstate"]
    require(
        type(st) is dict
        and set(st) <= STATE_KEYS
        and st.get("agent") == owner
        and st.get("tick") == t,
        "ownstate namespace/clock",
    )
    require(st.get("actual_effect") is None, "ownstate actual effect is unavailable")
    h = integer(st.get("horizon"), "horizon", 3, 10**6)
    require(t < h, "inside horizon")
    require(
        type(st.get("phase")) is int and st["phase"] == phase_at_observation(t, h),
        "public phase clock",
    )
    require(
        st.get("next_transition_phase") == phase_at_observation(t + 1, h), "public next phase clock"
    )
    require(type(packet["busy"]) is bool and st.get("busy") is packet["busy"], "busy bool")
    require(type(st.get("terminal")) is bool and st["terminal"] == (t == h - 1), "terminal clock")
    perm = st.get("permissions")
    require(
        type(perm) is dict
        and set(perm)
        == {
            "agent",
            "agent_valid",
            "session_zero_valid",
            "allowed_families",
            "allowed_owned_subnets",
            "owned_target_hosts",
        },
        "public permission namespace",
    )
    require(
        perm["agent"] == owner
        and type(perm["agent_valid"]) is bool
        and type(perm["session_zero_valid"]) is bool,
        "permission owner/bools",
    )
    zones = st.get("owned_zones")
    require(
        type(zones) is list
        and len(set(zones)) == len(zones)
        and set(zones) <= set(OWNED_ZONES[owner])
        and zones == perm["allowed_owned_subnets"],
        "own zones",
    )
    hosts = perm["owned_target_hosts"]
    require(
        type(hosts) is list
        and len(set(hosts)) == len(hosts)
        and all(host_zone(x) in zones and not x.endswith("_router") for x in hosts),
        "public host roster",
    )
    require(
        type(perm["allowed_families"]) is list
        and len(set(perm["allowed_families"])) == len(perm["allowed_families"])
        and set(perm["allowed_families"]) <= set(FAMILIES),
        "family permission",
    )
    require(type(st.get("current_peer_receipt")) is dict, "current peer receipt producer")
    reports = st.get("own_block_reports")
    require(type(reports) is dict, "own block reports")
    for key, report in reports.items():
        import json

        target = json.loads(key)
        require(
            canonical(target) == key
            and set(target) == {"from_zone", "to_owned_zone"}
            and target["from_zone"] in ZONES
            and target["to_owned_zone"] in zones
            and target["from_zone"] != target["to_owned_zone"],
            "own block direction",
        )
        require(
            type(report) is dict
            and report.get("source")
            in (
                "PUBLIC_FIXED_SCENARIO_INITIAL_EMPTY_BLOCKS",
                "OWN_MATCHED_COMPLETION",
                "UNKNOWN_COMPLETION_HOLD",
            ),
            "block lawful source",
        )
        integer(report.get("receipt_tick"), "block receipt", 0, t)
        v = report.get("blocked")
        require(v is None or type(v) is bool, "known block bool")
        if report["source"] == "PUBLIC_FIXED_SCENARIO_INITIAL_EMPTY_BLOCKS":
            require(report["receipt_tick"] == 0 and v is False, "public initial block")
        elif report["source"] == "UNKNOWN_COMPLETION_HOLD":
            require(v is None, "unknown completion")
        else:
            require(type(v) is bool and report["receipt_tick"] > 0, "matched block completion")
    peers = st.get("peer_reports")
    require(type(peers) is list and len(peers) <= 4, "received peer reports")
    for p in peers:
        require(
            type(p) is dict and p.get("sender_claim") in OWNERS and p["sender_claim"] != owner,
            "peer claim identity",
        )
        integer(p.get("last_receipt_tick"), "peer receipt", 0, t)
        require(p.get("report_age") == t - p["last_receipt_tick"], "peer age")
        require(
            p.get("zone") in OWNED_ZONES[p["sender_claim"]]
            and type(p.get("status")) is int
            and 1 <= p["status"] <= 7,
            "peer claim meaning",
        )
        require(
            all(
                p.get(k) is None
                for k in (
                    "authenticated_sender",
                    "effect",
                    "peer_execution_current",
                    "source_event_tick",
                )
            ),
            "claim not peer private truth",
        )
    rows = packet["candidates"]
    require(type(rows) is list and len(rows) <= limits["max_candidates"], "candidate cap")
    if st["terminal"]:
        require(
            not rows and not packet["busy"] and st.get("pending") is None,
            "terminal no unfinished commitment",
        )
        return []
    require(rows, "NO_LAWFUL_CANDIDATE")
    keys = set()
    pairs = 0
    for row in rows:
        require(
            type(row) is dict
            and set(row) <= {"key", "descriptor", "task", "context", "message_codes"},
            "candidate namespace",
        )
        d = row.get("descriptor")
        require(type(d) is dict and set(d) == DESCRIPTOR_KEYS, "descriptor fields")
        f = d["family"]
        require(
            f in FAMILIES and type(d["duration"]) is int and d["duration"] == DURATIONS[f],
            "family duration",
        )
        integer(d["remaining_before"], "remaining", 1, d["duration"])
        require(
            type(d["remaining_after"]) is int and d["remaining_after"] == d["remaining_before"] - 1,
            "remaining decrement",
        )
        require(d["mode"] == ("CONTINUE" if packet["busy"] else "START"), "FREE/BUSY mode")
        if not packet["busy"]:
            require(
                f in perm["allowed_families"]
                and (f == "Sleep" or (perm["agent_valid"] and perm["session_zero_valid"])),
                "native family/session permission",
            )
            require(
                d["remaining_before"] == d["duration"] and t + d["duration"] <= h - 1,
                "START duration/horizon",
            )
        key = row.get("key")
        require(key == canonical(d) and key not in keys, "canonical unique descriptor")
        keys.add(key)
        target = d["target"]
        if f in ("Sleep", "Monitor"):
            require(target is None, "untargeted family")
        elif f in ("BlockTrafficZone", "AllowTrafficZone"):
            require(
                type(target) is dict
                and set(target) == {"from_zone", "to_owned_zone"}
                and target["from_zone"] in ZONES
                and target["to_owned_zone"] in zones
                and target["from_zone"] != target["to_owned_zone"],
                "directed own target",
            )
            if not packet["busy"]:
                require(
                    reports.get(canonical(target), {}).get("blocked") is (f == "AllowTrafficZone"),
                    "known own firewall prerequisite",
                )
        else:
            require(
                type(target) is dict
                and set(target) == {"host_id"}
                and host_zone(target["host_id"]) in zones
                and not target["host_id"].endswith("_router"),
                "owned host target",
            )
            if not packet["busy"]:
                require(target["host_id"] in hosts, "public permitted host")
        codes = row.get("message_codes")
        require(
            type(codes) is list and 0 < len(codes) <= 256 and len(set(codes)) == len(codes),
            "exact conditional message support",
        )
        for byte in codes:
            integer(byte, "byte", 0, 255)
            require(
                byte == 0
                or (
                    byte >> 5 == int(owner[-1])
                    and ((byte >> 3) & 3) < len(OWNED_ZONES[owner])
                    and byte & 7 != 0
                ),
                "own sender/zone claim or NOP",
            )
        pairs += len(codes)
    require(pairs <= limits["max_pairs"], "joint pair cap")
    if packet["busy"]:
        require(
            len(rows) == 1
            and type(st.get("pending")) is dict
            and all(st["pending"].get(k) == rows[0]["descriptor"][k] for k in DESCRIPTOR_KEYS),
            "exact busy commitment",
        )
    else:
        require(st.get("pending") is None, "FREE no pending")
    return sorted(rows, key=lambda x: x["key"])


def validate_history(packet, history):
    require(
        type(history) is dict
        and set(history) == {"schema", "state"}
        and history["schema"] == LEDGER_SCHEMA,
        "Owner-local observation ledger required",
    )
    s = history["state"]
    require(type(s) is dict and set(s) == LEDGER_KEYS, "lawful ledger fields")
    t = packet["tick"]
    require(s["agent"] == packet["agent"] and s["tick"] == t, "ledger owner/clock")
    receipts = s["raw_receipts"]
    require(type(receipts) is list and len(receipts) == t + 1, "complete own receipt prefix")
    # The adapter appends one receipt at a time. Revalidate the current
    # receipt, without rehashing every earlier observation at every tick.
    reject_private(s["last_raw"])
    last = receipts[-1]
    require(
        set(last) == {"tick", "raw", "sha256"}
        and last["tick"] == t
        and last["sha256"] == sha(last["raw"])
        and packet["raw_receipt_ref"] == {"tick": t, "sha256": last["sha256"]},
        "current raw receipt binding",
    )
    require(
        last["raw"] == s["last_raw"]
        and not any(str(k).startswith("blue_agent_") for k in last["raw"]),
        "own receipt not joint envelope",
    )
    require(
        type(s["hosts"]) is dict
        and type(s["signatures"]) is dict
        and type(s["new_evidence"]) is list,
        "evidence producers",
    )
    for key, v in s["signatures"].items():
        require(
            type(key) is str
            and len(key) == 64
            and type(v) is dict
            and v.get("container") in KINDS
            and type(v.get("host")) is str,
            "content signature record",
        )
        integer(v.get("first_seen"), "first receipt", 0, t)
        integer(v.get("last_receipt"), "last receipt", v["first_seen"], t)
        require(v.get("origin") == "UNKNOWN_OR_MIXED", "no unsupported causal provenance")
    for k in s["new_evidence"]:
        require(
            k in s["signatures"] and s["signatures"][k]["first_seen"] == t and t > 0,
            "current new fingerprint",
        )
    return s
