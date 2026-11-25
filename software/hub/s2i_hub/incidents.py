"""Each time the Hub asked after someone or raised the alarm, as one row: when they stopped, what it was, how long until
it asked and until it raised the alarm, how it ended, who said so, and how long that took (History, Alerts; SEC-03 and
the UI review of 11/21: the events were there, one line each, but nobody could see how fast anyone answered).

A concern is one rule at a time: the care watch (the floor or not moving), a call for help out loud, or one of the bed
and sofa rules. The radar can hand a person to a new track while a concern is open, so tracks do not tell concerns apart."""

KINDS = ("care.check", "care.alert", "care.cleared", "care.unknown", "care.said_fine", "care.waved", "care.called_again",
         "alert.told_again")


def _key(detail):
    if detail.get("raised") and detail.get("alert") is not None:
        # a call for help told again as a real alarm of its own: its own row, by its alert, which another call's rule
        # switched off does not end (review of P3AH)
        return f"voice:{detail['alert']}"
    if not detail.get("rule") and detail.get("track") is not None and detail.get("lineage") is not None:
        # a care watch's concern, by which concern it is: two people down at once are two rows, each with its own
        # reminders and end (review of P3AJ). Kept before concerns said which, they are one, as they were
        return f"care:{detail['lineage']}"
    return detail.get("rule") or ("voice" if detail.get("track") is None else "care")


def _row(entry, key, detail, t_ms):
    voice = key.startswith("voice")
    rule = "voice" if voice else "care" if key.startswith("care:") else key
    return {"id": entry["id"], "rule": rule, "place": detail.get("place"), "name": detail.get("name"),
            "floor": False, "voice": voice, "since_ms": t_ms - detail.get("still_s", 0) * 1000,
            "asked_ms": None, "alarm_ms": None, "told": 0, "said_fine": False, "waved": False, "called_again": 0,
            "end_ms": None, "reason": None, "by": None, "alert": None}


def incidents(entries, restarts=()):
    """entries: timeline entries of KINDS, oldest first; restarts: when the Hub started (hub.started), which ends what was
    open then, as nothing carries a concern across a restart. Returns the concerns, newest first; one still open has no
    end. A question ended by a gap in frames (care.unknown) ends its row: it stayed "Still open", and the next concern of
    the same kind was told in it, with the old one's times (review of 11/23, B-020)."""
    open_, done = {}, []
    restarts = sorted(restarts)
    for entry in entries:
        kind, detail, t_ms = entry["kind"], entry["detail"], entry["t_ms"]
        while restarts and restarts[0] <= t_ms:
            when = restarts.pop(0)
            for concern in open_.values():
                concern.update(end_ms=when, reason="hub_restarted", by=None)
                done.append(concern)
            open_.clear()
        if kind == "care.unknown":
            concern = open_.pop(_key(detail), None)
            if concern is not None:
                concern.update(end_ms=t_ms, reason="unknown", by=None)
                done.append(concern)
            continue
        if kind == "alert.told_again":
            alert = detail.get("alert")
            for concern in open_.values():
                if concern["alarm_ms"] is None:
                    continue
                if alert is None:   # kept before reminders said whose they were: the room's count, as it was
                    concern["told"] = max(concern["told"], detail.get("times", concern["told"] + 1))
                elif concern.get("alert") == alert:
                    # the reminder is that alarm's alone: it was counted to every alarm open (review of P3AI)
                    concern["told"] += 1
            continue
        if kind == "care.called_again" and detail.get("alert") is not None and not detail.get("raised"):
            # told again under a real alarm open: counted to that alarm's row (review of P3AI)
            mine = next((concern for concern in open_.values() if concern.get("alert") == detail["alert"]), None)
            if mine is not None:
                mine["called_again"] += 1
                continue
        key = _key(detail)
        concern = open_.get(key)
        if kind == "care.called_again" and concern is None and detail.get("raised"):
            # told again with no real alarm open, it was the room's real alarm of its own (Hub._send_spoken): a row of its
            # own, which its answer ends. It was nowhere in Alerts (review of P3AG)
            concern = open_[key] = _row(entry, key, detail, t_ms)
            concern["alarm_ms"], concern["told"], concern["alert"] = t_ms, 1, detail.get("alert")
            continue
        if kind in ("care.check", "care.alert"):
            if concern is None:
                concern = open_[key] = _row(entry, key, detail, t_ms)
            concern["floor"] = concern["floor"] or bool(detail.get("floor"))
            if kind == "care.check" and concern["asked_ms"] is None:
                concern["asked_ms"] = t_ms
            if kind == "care.alert" and concern["alarm_ms"] is None:
                concern["alarm_ms"], concern["told"] = t_ms, max(concern["told"], 1)
            elif kind == "care.alert" and detail.get("again"):
                concern["told"] += 1   # told again, as real, nobody known any more (Hub._whose_lost)
            if kind == "care.alert" and detail.get("alert") is not None:
                # its latest alert: told again as real under a new one, its reminders, calls and end were that one's,
                # and the row kept the rehearsal's (review of P3AK)
                concern["alert"] = detail["alert"]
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
    if restarts and open_:   # a restart after the last entry ends what was open then too (review of aea101d)
        for concern in open_.values():
            concern.update(end_ms=restarts[0], reason="hub_restarted", by=None)
            done.append(concern)
        open_.clear()
    done.extend(open_.values())
    return sorted(done, key=lambda concern: concern["id"], reverse=True)
