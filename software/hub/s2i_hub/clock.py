"""The Hub's clock: ms since 1970, steady.

It is the computer's clock as the Hub started, run on by a clock that never goes back or jumps (time.monotonic, which
on Windows goes on through sleep). Every timer in the Hub (a floor question at 40 s, an alert at 120 s, a bed rule at
30 min) is a difference of two of these: with the computer's own clock, setting it back an hour stalled them all for an
hour, and setting it forward asked and alerted at once (review of 11/23, B-054). A change of the computer's clock shows
in the Hub's times from its next start; drift() says how far apart the two are now.
"""
import time

_START_WALL_MS = int(time.time() * 1000)
_START_MONO = time.monotonic()


def wall_ms():
    return _START_WALL_MS + int((time.monotonic() - _START_MONO) * 1000)


def drift_ms():
    """How far the computer's clock is from the Hub's now: positive when it was set forward since the Hub started."""
    return int(time.time() * 1000) - wall_ms()
