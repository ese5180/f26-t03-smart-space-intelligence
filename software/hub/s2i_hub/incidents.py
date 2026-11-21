"""Each time the Hub asked after someone or raised the alarm, as one row: when they stopped, what it was, how long until
it asked and until it raised the alarm, how it ended, who said so, and how long that took (History, Alerts; SEC-03 and
the UI review of 11/21: the events were there, one line each, but nobody could see how fast anyone answered).

A concern is one rule at a time: the care watch (the floor or not moving), a call for help out loud, or one of the bed
and sofa rules. The radar can hand a person to a new track while a concern is open, so tracks do not tell concerns apart."""

KINDS = ("care.check", "care.alert", "care.cleared", "care.said_fine", "care.waved", "care.called_again", "alert.told_again")


def _key(detail):
    return detail.get("rule") or ("voice" if detail.get("track") is None else "care")


def incidents(entries):
    """entries: timeline entries of KINDS, oldest first. Returns the concerns, newest first; one still open has no end."""
    open_, done = {}, []
    for entry in entries:
        kind, detail, t_ms = entry["kind"], entry["detail"], entry["t_ms"]
        if kind == "alert.told_again":
            for concern in open_.values():
                if concern["alarm_ms"] is not None:
                    concern["told"] = max(concern["told"], detail.get("times", concern["told"] + 1))
            continue
        key = _key(detail)
        concern = open_.get(key)
        if kind in ("care.check", "care.alert"):
            if concern is None:
                concern = open_[key] = {
                    "id": entry["id"], "rule": key, "place": detail.get("place"), "name": detail.get("name"),
                    "floor": False, "voice": key == "voice", "since_ms": t_ms - detail.get("still_s", 0) * 1000,
                    "asked_ms": None, "alarm_ms": None, "told": 0, "said_fine": False, "waved": False, "called_again": 0,
                    "end_ms": None, "reason": None, "by": None}
            concern["floor"] = concern["floor"] or bool(detail.get("floor"))
            if kind == "care.check" and concern["asked_ms"] is None:
                concern["asked_ms"] = t_ms
            if kind == "care.alert" and concern["alarm_ms"] is None:
                concern["alarm_ms"], concern["told"] = t_ms, max(concern["told"], 1)
        elif concern is None:
            continue
        elif kind == "care.said_fine":
            concern["said_fine"] = True
        elif kind == "care.waved":
            concern["waved"] = True
        elif kind == "care.called_again":
            concern["called_again"] += 1
        elif kind == "care.cleared":
            del open_[key]
            concern.update(end_ms=t_ms, reason=detail.get("reason"), by=detail.get("by"))
            done.append(concern)
    done.extend(open_.values())
    return sorted(done, key=lambda concern: concern["id"], reverse=True)
