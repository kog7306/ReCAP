"""Conditional own-receipt evidence, never an infection or action-effect label.

Raw observations stay in the external lawful ledger. Event ages are unknown:
first-receipt ages are reported separately and never refreshed by replayed content.
"""

from .common import canonical, require, sha
from .lawful import host_zone, validate_history

SCHEMA = "recap.defender-signals.v1"
MAX_TAGS = 16384


def success_value(value):
    if type(value) is bool:
        return value
    if type(value) is dict and value.get("enum") == "TernaryEnum":
        return {"TRUE": True, "FALSE": False}.get(value.get("name"))
    return None


def extract_signals(packet, history):
    """Validate the entire lawful boundary, then classify current receipt only."""
    require(type(packet) is dict, "lawful packet required")
    state = validate_history(packet, history)
    raw, tick, own = state["last_raw"], packet["tick"], packet["ownstate"]
    aliases = state["address_aliases"]
    require(type(aliases) is dict, "public address alias mapping")
    tags, presence = [], {}
    scheduled = own.get("scheduled_completion")
    previous = own.get("previous_actual_control")
    receipt = raw.get("action")
    completion = None
    if scheduled is not None:
        require(
            type(scheduled) is dict
            and scheduled == previous
            and scheduled.get("remaining_after") == 0,
            "scheduled completion follows own actual control",
        )
        matched = type(receipt) is dict and receipt.get("action_class") == scheduled.get("family")
        completion = {
            "descriptor": scheduled,
            "tick": tick,
            "matched": matched,
            "success": success_value(raw.get("success")) if matched else None,
            "effect_known": False,
        }
    # First-receipt content that coincided with a verified own Decoy completion
    # keeps that link on repetition. A new fingerprint is not covered by it.
    decoy_completions = set()
    for row in state.get("completions") or []:
        if type(row) is not dict or type(row.get("descriptor")) is not dict:
            continue
        d, receipt_tick = row["descriptor"], row.get("tick")
        if (
            d.get("family") == "DeployDecoy"
            and row.get("public_success") is True
            and type(receipt_tick) is int
            and 0 <= receipt_tick <= tick
        ):
            old_raw = state["raw_receipts"][receipt_tick]["raw"]
            action = old_raw.get("action")
            if (
                type(action) is dict
                and action.get("action_class") == "DeployDecoy"
                and success_value(old_raw.get("success")) is True
            ):
                decoy_completions.add(((d.get("target") or {}).get("host_id"), receipt_tick))
    if (
        completion
        and completion["matched"]
        and completion["success"] is True
        and completion["descriptor"]["family"] == "DeployDecoy"
    ):
        decoy_completions.add(((completion["descriptor"].get("target") or {}).get("host_id"), tick))

    def resolve(value):
        if type(value) is str and host_zone(value) is not None:
            return value
        alias = aliases.get(str(value))
        return alias if type(alias) is str and host_zone(alias) is not None else None

    def add(kind, host, container, record, pointer, **extra):
        fingerprint = sha({"host": host, "container": container, "record": record})
        signature = state["signatures"].get(fingerprint)
        require(
            type(signature) is dict
            and signature["host"] == host
            and signature["container"] == container,
            "receipt event bound to lawful content signature",
        )
        first = signature["first_seen"]
        tag = {
            "kind": kind,
            "host": host,
            "fingerprint": fingerprint,
            "first_seen": first,
            "receipt_tick": tick,
            "age": tick - first,
            "event_tick": None,
            "event_age_known": False,
            "known": True,
            "provenance": "OWN_RECEIPT_CONDITIONAL_EVIDENCE",
            "source_pointer": pointer,
            "raw_receipt_sha256": packet["raw_receipt_ref"]["sha256"],
            "new_fingerprint": first == tick and tick > 0,
            "truth_label": False,
            **extra,
        }
        tags.append(tag)
        require(
            len(tags) <= MAX_TAGS,
            "signal cap exceeded; raw retained, collection must stop explicitly",
        )

    for raw_key, data in raw.items():
        if type(data) is not dict or raw_key in ("success", "action", "message"):
            continue
        host = resolve(data.get("System info", {}).get("Hostname", raw_key))
        if host is None:
            continue
        presence[host] = {
            kind: (
                "PRESENT"
                if type(data.get(kind)) is list
                else "MALFORMED"
                if kind in data
                else "MISSING_UNKNOWN"
            )
            for kind in ("Processes", "Connections", "Files")
        }
        connections = []
        processes = data.get("Processes", [])
        if type(processes) is list:
            for idx, process in enumerate(processes):
                if type(process) is not dict:
                    continue
                record = {k: v for k, v in process.items() if k != "Connections"}
                pointer = f"/state/last_raw/{raw_key}/Processes/{idx}"
                conns = process.get("Connections", [])
                record_fp = sha({"host": host, "container": "Processes", "record": record})
                first_receipt = state["signatures"].get(record_fp, {}).get("first_seen")
                self_decoy_record = (
                    (host, first_receipt) in decoy_completions
                    and "PPID" in process
                    and "Properties" in process
                )
                # Preserve new network evidence even when the process identity
                # is linked to an old own Decoy installation.
                if type(conns) is list:
                    connections.extend(
                        (c, pointer + f"/Connections/{i}", process.get("PID"))
                        for i, c in enumerate(conns)
                        if type(c) is dict
                    )
                if first_receipt == 0:
                    add("BOOT_LIST", host, "Processes", record, pointer)
                elif self_decoy_record:
                    add(
                        "SELF_DECOY",
                        host,
                        "Processes",
                        record,
                        pointer,
                        self_completion_link=True,
                        attribution_is_causal=False,
                    )
                elif "PID" in record:
                    # 8800 and self-loop events are not attack evidence even with a PID.
                    non_attack_only = bool(conns) and all(
                        type(c) is dict
                        and (
                            c.get("remote_port") == 8800
                            or resolve(c.get("remote_address")) == host
                            or (
                                c.get("remote_address") is not None
                                and c.get("remote_address") == c.get("local_address")
                            )
                        )
                        for c in conns
                    )
                    if not non_attack_only:
                        add(
                            "SUS_PID_EVIDENCE",
                            host,
                            "Processes",
                            record,
                            pointer,
                            pid_only=set(record) == {"PID"},
                            process_identity_known=True,
                        )
                else:
                    add(
                        "GREEN_FP",
                        host,
                        "Processes",
                        record,
                        pointer,
                        interpretation="NO_PID_PROCESS_NOT_ATTACK_TRIGGER",
                    )
        if type(data.get("Connections")) is list:
            connections.extend(
                (c, f"/state/last_raw/{raw_key}/Connections/{i}", c.get("PID"))
                for i, c in enumerate(data["Connections"])
                if type(c) is dict
            )
        for connection, pointer, pid in connections:
            connection_fp = sha({"host": host, "container": "Connections", "record": connection})
            connection_first = state["signatures"].get(connection_fp, {}).get("first_seen")
            remote = resolve(connection.get("remote_address"))
            same = remote == host or (
                connection.get("remote_address") is not None
                and connection.get("remote_address") == connection.get("local_address")
            )
            if connection.get("remote_port") == 8800:
                src, dst = host_zone(remote), host_zone(host)
                report = own["own_block_reports"].get(
                    canonical({"from_zone": src, "to_owned_zone": dst}), {}
                )
                add(
                    "GREEN_BLOCKED_ECHO",
                    host,
                    "Connections",
                    connection,
                    pointer,
                    remote_host=remote,
                    from_zone=src,
                    to_owned_zone=dst,
                    attr="UNKNOWN",
                    own_block_match=report.get("blocked") is True,
                    peer_reverse_unknown=True,
                    attribution_is_causal=False,
                )
            elif same:
                add(
                    "GREEN_FP",
                    host,
                    "Connections",
                    connection,
                    pointer,
                    interpretation="SELF_LOOP_NOT_ATTACK_TRIGGER",
                )
            elif (
                connection_first is not None
                and connection_first > 0
                and connection.get("remote_address") is not None
            ):
                add(
                    "SCANNED",
                    host,
                    "Connections",
                    connection,
                    pointer,
                    remote_host=remote,
                    remote_host_known=remote is not None,
                    remote_address=connection["remote_address"],
                )
                if remote is not None:
                    add(
                        "ATTACKER_HOST",
                        host,
                        "Connections",
                        connection,
                        pointer,
                        target_host=remote,
                        from_zone=host_zone(remote),
                        to_owned_zone=host_zone(host),
                        interpretation="CONDITIONAL_REMOTE_ASSOCIATION_NOT_CURRENT_RED",
                    )
                if pid is not None or "PID" in connection:
                    add(
                        "SUS_PID_EVIDENCE",
                        host,
                        "Connections",
                        connection,
                        pointer,
                        pid_only=False,
                        process_identity_known=True,
                    )
        files = data.get("Files", [])
        if type(files) is list:
            for idx, record in enumerate(files):
                if type(record) is not dict:
                    continue
                density = record.get("Density")
                signed = record.get("Signed")
                name = record.get("File Name", "")
                suspicious = (type(density) in (float, int) and density >= 0.9) or (
                    signed is False and type(name) is str and name.startswith(("cmd.", "escalate."))
                )
                if suspicious and tick > 0:
                    add(
                        "ROOT_TRACE",
                        host,
                        "Files",
                        record,
                        f"/state/last_raw/{raw_key}/Files/{idx}",
                        signed_known=type(signed) is bool,
                        signed=signed if type(signed) is bool else None,
                        interpretation="CONDITIONAL_FILE_TRACE_NOT_ROOT_TRUTH",
                    )
    return {
        "schema": SCHEMA,
        "agent": packet["agent"],
        "tick": tick,
        "tags": tags,
        "completion": completion,
        "presence": presence,
        "receipt_sha256": packet["raw_receipt_ref"]["sha256"],
        "missing_event_implies_safe": False,
    }
