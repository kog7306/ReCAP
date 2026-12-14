"""Policy-only 8 bit reports; native observations do not authenticate senders."""

import copy

from ..defense.common import OWNED_ZONES
from ..defense.common import OWNERS as AGENTS
from ..defense.common import ZONES as ZONES

STATUS = {
    0: "NOP",
    1: "NEW_PUBLIC_EVIDENCE",
    2: "INVESTIGATE",
    3: "SUPPRESS",
    4: "RECOVER",
    5: "RECHECK",
    6: "BOUNDARY_ATTENTION",
    7: "DECOY",
}


def bits(byte):
    if type(byte) is not int or not 0 <= byte <= 255:
        raise ValueError("wire byte must be an integer in 0..255")
    return [(byte >> i) & 1 for i in range(7, -1, -1)]


def to_byte(value):
    if type(value) is int:
        bits(value)
        return value
    if hasattr(value, "tolist"):
        value = value.tolist()
    if not isinstance(value, (list, tuple)) or len(value) != 8:
        raise ValueError("exact eight wire bits required")
    if any(type(v) not in (int, bool) or v not in (0, 1) for v in value):
        raise ValueError("non-binary wire value")
    out = 0
    for v in value:
        out = (out << 1) | int(v)
    return out


def encode(sender, slot=0, status=0):
    if sender not in AGENTS or type(slot) is not int or type(status) is not int:
        raise ValueError("sender/slot/status identity")
    if not 0 <= slot < len(OWNED_ZONES[sender]) or status not in STATUS:
        raise ValueError("illegal own zone slot or status")
    return 0 if status == 0 else (AGENTS.index(sender) << 5) | (slot << 3) | status


def decode(value):
    byte = to_byte(value)
    # Global NOP has no sender, including when many peers send all-zero bytes.
    if byte == 0:
        return {"byte": 0, "status": 0, "kind": "NOP", "sender_claim": None, "zone": None}
    sender, slot, status = byte >> 5, (byte >> 3) & 3, byte & 7
    if sender >= len(AGENTS) or status == 0:
        raise ValueError("reserved sender or noncanonical NOP")
    owner = AGENTS[sender]
    if slot >= len(OWNED_ZONES[owner]):
        raise ValueError("zone slot outside sender public ownership")
    return {
        "byte": byte,
        "sender_claim": owner,
        "authenticated_sender": None,
        "slot": slot,
        "zone": OWNED_ZONES[owner][slot],
        "status": status,
        "kind": STATUS[status],
        "source_event_tick": None,
        "peer_execution_current": None,
        "effect": None,
    }


def receive(messages, *, owner, tick):
    if owner not in AGENTS or type(tick) is not int or tick < 0:
        raise ValueError("receipt owner/tick")
    if hasattr(messages, "tolist"):
        messages = messages.tolist()
    if not isinstance(messages, (list, tuple)) or len(messages) > 4:
        raise ValueError("actual own receipt has 0..4 peer messages")
    grouped, invalid, nops = {}, [], 0
    for position, raw in enumerate(messages):
        try:
            item = decode(raw)
            if item["status"] == 0:
                nops += 1
                continue
            if item["sender_claim"] == owner:
                raise ValueError("self claim in peer receipt")
            grouped.setdefault(item["sender_claim"], []).append((position, item))
        except (ValueError, TypeError) as error:
            invalid.append({"position": position, "reason": str(error)})
    reports = []
    for sender, items in grouped.items():
        if len(items) != 1:
            invalid.append(
                {
                    "sender_claim": sender,
                    "reason": "DUPLICATE_SENDER_CLAIM",
                    "positions": [p for p, _ in items],
                }
            )
            continue
        item = copy.deepcopy(items[0][1])
        item.update(received_this_tick=True, last_receipt_tick=tick, report_age=0)
        reports.append(item)
    return {
        "reports": reports,
        "invalid": invalid,
        "nop_count": nops,
        "receipt_count": len(messages),
        "duplicate_senders": [k for k, v in grouped.items() if len(v) > 1],
    }
