"""Whose worlds hold what a player needs next: "Who am I waiting on?" on the tracker and in the status dialog.

From where every item lies (rooms.spoiler: the multidata and the save), the player's progression items that nobody
found yet, and of those the ones in the earliest logical sphere, counted per world: these are what the player most
likely waits for, and the counts say whom to ask. Only worlds and counts, never which items or where: a nudge to the
right players, not a spoiler. The player asks for it (the page shows it only on a click), and not at all in a race.
A player who is stuck can also say it in the Discord channel, with their status (routes/games.py: _announce_stuck).
"""
from __future__ import annotations

import sqlite3

from .rooms import ROOMS

PROGRESSION = 1  # the item flag (NetUtils.ItemClassification.progression)


async def waiting_on(game: sqlite3.Row, slot: sqlite3.Row) -> dict:
    """`left`: the slot's progression items still somewhere in a world; `sphere`: the earliest sphere among them (None
    when the multidata has no spheres, and then all of them count); `worlds`: per world that holds some of those, its
    player's name, how many and whether it is the slot's own world, the most first."""
    _version, data = await ROOMS.spoiler(game["id"])
    left = [p for p in data["placements"] if p["receiver"] == slot["name"] and p["location"] and not p["found"]
            and p["flags"] & PROGRESSION]
    first = min((p["sphere"] for p in left if p["sphere"] is not None), default=None)
    counts: dict[str, int] = {}
    for p in left:
        if first is None or p["sphere"] == first:
            counts[p["finder"]] = counts.get(p["finder"], 0) + 1
    worlds = [{"name": name, "count": n, "own": name == slot["name"]}
              for name, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0].lower()))]
    return {"left": len(left), "sphere": first, "worlds": worlds}
