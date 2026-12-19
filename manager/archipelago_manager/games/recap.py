"""A game's recap once it is over: on its results (the Players tab) and in the Discord message that everyone is done.

How long it took, how many items were found and how many of them went to other players, whose world gave the others
the most, how many hints were used, the first and the last goal, each player's longest stretch without a check, and the
sphere the game took longest to get to. From the spoiler (rooms.spoiler: where every item lay and whether it was
found), the save (hints), the history (history.py: checks over time, the goals) and the activity (activity.py: when
each location was checked, while the server ran here). A game whose server never ran here has no history and gets no
recap; what the activity does not reach back to (an older log, a game taken over from elsewhere) is left out.
"""
from __future__ import annotations

import itertools
import statistics
from typing import Any

from ..core import db
from . import activity, history
from .rooms import ROOMS

# A release checks every location left in a world at once: those finds say nothing about how the game went
RELEASE_WITHIN = 5  # seconds around a release in which the finds in that world are its own
# A sphere counts for the slowest step only with enough of its locations timed
TIMED_SHARE = 0.5

_CACHE: dict[int, tuple[Any, dict]] = {}


async def recap(game_id: int) -> dict | None:
    """The recap of a game that is over (see the module), None for one that is not or has no history. Kept until the
    game or its save changes."""
    game = db.query_one("SELECT * FROM games WHERE id = ?", (game_id,))
    if game is None or game["finished_at"] is None or not history.has_history(game_id):
        return None
    version, spoiler = await ROOMS.spoiler(game_id)
    key = (version, game["finished_at"], game["play_started_at"])
    cached = _CACHE.get(game_id)
    if cached and cached[0] == key:
        return cached[1]
    result = await _build(game, spoiler)
    _CACHE[game_id] = (key, result)
    return result


async def _build(game: Any, spoiler: dict) -> dict:
    slots = db.query("SELECT * FROM game_slots WHERE game_id = ? AND type = 1 ORDER BY slot", (game["id"],))
    race = game["start_at"] if game["start_at"] and game["start_stage"] == "started" else None
    start = race or game["play_started_at"]
    done = [t for t in (history.done_time(s) for s in slots) if t]
    end = max(done) if len(done) == len(slots) and done else game["finished_at"]

    found = [p for p in spoiler["placements"] if p["location"] and p["found"]]
    given: dict[str, int] = {}
    for p in found:
        if p["finder"] != p["receiver"]:
            given[p["finder"]] = given.get(p["finder"], 0) + 1
    progress = await ROOMS.progress(game["id"])
    hints = {s["slot"]: int(progress.get(s["slot"], {}).get("hints_used") or 0) for s in slots}

    goals = sorted(((history.goal_time(s), s["name"]) for s in slots if history.goal_time(s)), key=lambda g: g[0])
    after = lambda at: max(0.0, at - start) if start else None  # noqa: E731
    waits = _longest_waits(game["id"], slots, start, game["finished_at"])
    players = [{"slot": s["slot"], "name": s["name"], "for_others": given.get(s["name"], 0), "hints": hints[s["slot"]],
                "longest_wait": waits.get(s["slot"])} for s in slots]
    generous = min(given.items(), key=lambda kv: (-kv[1], kv[0].lower()), default=None)
    return {
        "duration": end - start if start and end and end > start else None,
        "race": race is not None,
        "found": len(found), "for_others": sum(given.values()),
        "generous": {"name": generous[0], "count": generous[1]} if generous else None,
        "hints": sum(hints.values()),
        "first_goal": {"name": goals[0][1], "after": after(goals[0][0])} if goals else None,
        "last_goal": {"name": goals[-1][1], "after": after(goals[-1][0])} if len(goals) > 1 else None,
        "slowest": _slowest_sphere(game["id"], spoiler["placements"]),
        "players": players,
    }


def _longest_waits(game_id: int, slots: list[Any], start: float | None, finished_at: float) -> dict[int, float]:
    """Per slot, its player's longest stretch without a check: from the start to their first check, between two, or
    from their last one until they were done (or the game was over). As the history saw the checks: about to the
    minute, as the server saves about once a minute."""
    points: dict[int, list[tuple[float, int]]] = {}
    for row in db.query("SELECT slot, at, checked FROM game_progress WHERE game_id = ? ORDER BY slot, at", (game_id,)):
        points.setdefault(row["slot"], []).append((row["at"], row["checked"]))
    result = {}
    for s in slots:
        times, last = [], 0
        for at, checked in points.get(s["slot"], []):
            if checked > last:
                times.append(at)
            last = max(last, checked)
        end = history.done_time(s) or finished_at
        marks = sorted(t for t in [start, *times, end] if t is not None and (start is None or t >= start) and t <= end)
        if len(marks) > 1:
            result[s["slot"]] = max(b - a for a, b in itertools.pairwise(marks))
    return result


def _slowest_sphere(game_id: int, placements: list[dict]) -> dict | None:
    """The sphere the game took longest to get to: the longest time between the moments half of the locations of a
    sphere and half of the next one's were found (half, so a few late checks do not decide it). Spheres whose finds the
    activity does not know (at least TIMED_SHARE of them) are left out. None without two such spheres."""
    times = activity.found_times(game_id)
    released = activity.releases(game_id)
    spheres: dict[int, list[float]] = {}
    sizes: dict[int, int] = {}
    for p in placements:
        if not p["location"] or not p["sphere"]:
            continue
        sizes[p["sphere"]] = sizes.get(p["sphere"], 0) + 1
        at = times.get((p["finder"], p["location"]))
        if at is None or any(player == p["finder"] and abs(at - when) <= RELEASE_WITHIN for player, when in released):
            continue
        spheres.setdefault(p["sphere"], []).append(at)
    middles = sorted((number, statistics.median(found)) for number, found in spheres.items()
                     if len(found) >= TIMED_SHARE * sizes[number])
    steps = [(b[0], b[1] - a[1]) for a, b in itertools.pairwise(middles) if b[0] == a[0] + 1]
    if not steps:
        return None
    number, took = max(steps, key=lambda step: step[1])
    return {"sphere": number, "after": max(0.0, took)}
