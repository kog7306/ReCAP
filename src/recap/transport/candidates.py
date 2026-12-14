"""All publicly permitted Blue candidates. Evidence never masks native actions."""

import copy

from ..defense.common import DURATIONS as DURATION
from ..defense.common import FAMILIES, canonical, host_zone
from .message_codec import AGENTS, OWNED_ZONES, ZONES

ROLES = {
    "Sleep": "wait",
    "Monitor": "investigate",
    "Analyse": "investigate",
    "DeployDecoy": "delay",
    "Remove": "suppress",
    "BlockTrafficZone": "suppress",
    "Restore": "recover",
    "AllowTrafficZone": "recover",
}


def name(value):
    return value if isinstance(value, str) else getattr(value, "__name__", str(value))


def permissions(agent, action_space):
    if agent not in AGENTS or not isinstance(action_space, dict):
        raise ValueError("own public action space required")
    allowed = action_space.get("allowed_subnets")
    if allowed is None:
        raise ValueError("public allowed_subnets missing")
    zones = [getattr(z, "value", z) for z in allowed]
    if len(zones) != len(set(zones)) or any(z not in OWNED_ZONES[agent] for z in zones):
        raise ValueError("public subnet permission exceeds canonical ownership")
    families = sorted(
        name(k)
        for k, valid in action_space.get("action", {}).items()
        if valid is True and name(k) in FAMILIES
    )
    hosts = sorted(
        str(h)
        for h, valid in action_space.get("hostname", {}).items()
        if valid is True and host_zone(h) in zones and not str(h).endswith("_router")
    )
    return {
        "agent": agent,
        "agent_valid": action_space.get("agent", {}).get(agent) is True,
        "session_zero_valid": action_space.get("session", {}).get(0) is True,
        "allowed_families": families,
        "allowed_owned_subnets": zones,
        "owned_target_hosts": hosts,
    }


def descriptor(family, target=None, *, mode="START", remaining=None):
    duration = DURATION[family]
    if remaining is None:
        remaining = duration
    if (
        mode not in ("START", "CONTINUE")
        or type(remaining) is not int
        or not 1 <= remaining <= duration
    ):
        raise ValueError("Invalid action duration or mode")
    return {
        "family": family,
        "mode": mode,
        "duration": duration,
        "remaining_before": remaining,
        "remaining_after": remaining - 1,
        "target": copy.deepcopy(target),
    }


def task_for(action):
    target = action["target"] or {}
    scope = target.get("to_owned_zone") or host_zone(target.get("host_id", "")) or "OWN_ALL"
    return canonical({"role": ROLES[action["family"]], "scope": scope})


def _traffic_targets(family, destinations, block_reports):
    """Only change a rule when the owner's current filter state is known."""
    for destination in destinations:
        for source in ZONES:
            if source == destination:
                continue
            target = {"from_zone": source, "to_owned_zone": destination}
            # Enterprise starts with all directions open. A missing later
            # report leaves this direction unknown until a confirmed change.
            blocked = False
            if block_reports is not None:
                report = block_reports.get(canonical(target))
                blocked = (report or {}).get("blocked")
            if type(blocked) is bool and blocked == (family == "AllowTrafficZone"):
                yield target


def _available_starts(allowed, tick, horizon, block_reports):
    for family in allowed["allowed_families"]:
        if tick + DURATION[family] > horizon - 1:
            continue
        if family == "Sleep":
            yield descriptor(family)
            continue
        if not allowed["agent_valid"] or not allowed["session_zero_valid"]:
            continue
        if family == "Monitor":
            yield descriptor(family)
        elif family in ("BlockTrafficZone", "AllowTrafficZone"):
            for target in _traffic_targets(family, allowed["allowed_owned_subnets"], block_reports):
                yield descriptor(family, target)
        else:
            for host in allowed["owned_target_hosts"]:
                yield descriptor(family, {"host_id": host})


def enumerate_candidates(
    agent, action_space, pending=None, *, tick=0, horizon=500, block_reports=None
):
    """Return the allowed, canonically ordered menu and the owner's permissions."""
    allowed = permissions(agent, action_space)
    if tick == horizon - 1:
        if pending is not None:
            raise ValueError("Terminal observation has an unfinished native commitment")
        return [], allowed
    if pending is None:
        actions = _available_starts(allowed, tick, horizon, block_reports)
    else:
        if pending["family"] not in FAMILIES:
            raise ValueError("Unknown action family in pending commitment")
        actions = [
            descriptor(
                pending["family"],
                pending["target"],
                mode="CONTINUE",
                remaining=pending["remaining_before"],
            )
        ]
    rows = [
        {"key": canonical(action), "descriptor": action, "task": task_for(action)}
        for action in actions
    ]
    rows.sort(key=lambda row: row["key"])
    if not rows or len({row["key"] for row in rows}) != len(rows):
        raise ValueError("Empty or duplicated action menu")
    return rows, allowed


def native_action(agent, action):
    """Translate a local commitment into an accepted CAGE4 submission.

    CybORG already holds the initial action during busy ticks. Sending Sleep
    lets it continue without starting or paying for that action a second time.
    """
    from CybORG.Simulator import Actions

    family = action["family"] if action["mode"] == "START" else "Sleep"
    if family in ("BlockTrafficZone", "AllowTrafficZone"):
        # These classes are not re-exported by vendor Actions.__init__.
        from CybORG.Simulator.Actions.ConcreteActions.ControlTraffic import (
            AllowTrafficZone,
            BlockTrafficZone,
        )

        cls = {"BlockTrafficZone": BlockTrafficZone, "AllowTrafficZone": AllowTrafficZone}[family]
    else:
        cls = getattr(Actions, family)
    if family == "Sleep":
        return cls()
    args = {"session": 0, "agent": agent}
    target = action["target"] or {}
    if "host_id" in target:
        args["hostname"] = target["host_id"]
    elif "to_owned_zone" in target:
        args.update(from_subnet=target["from_zone"], to_subnet=target["to_owned_zone"])
    return cls(**args)
