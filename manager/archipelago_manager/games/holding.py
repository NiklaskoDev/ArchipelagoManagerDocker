"""What players who reached their goal still hold for the others: the items for other players in the locations of their
world that nobody checked yet.

With release "auto" the server sends them out at the goal. Otherwise they stay until the player releases them
(!release, or "Release my items" on the game page) or someone who runs the game does (/release), and their players may
wait for them meanwhile. The game page says so, to the player and to those whose items they hold, and reminders.py
reminds the player. With release "disabled" only whoever runs the game can send them out.
"""
from __future__ import annotations

import sqlite3

from ..core import db, settings as app_settings
from .rooms import ROOMS


def release_mode(game: sqlite3.Row, state: dict | None) -> str:
    """The release mode the server runs with: as of its save, else the one it is started with."""
    mode = ((state or {}).get("rules") or {}).get("release_mode")
    if mode:
        return str(mode)
    return str(app_settings.clean_server_options(db.jloads(game["options"], {}))["release_mode"])


def player_can_release(mode: str) -> bool:
    """Whether a player at their goal can release their items themselves (MultiServer's _cmd_release)."""
    return "disabled" not in mode


async def held(game: sqlite3.Row, state: dict | None) -> dict[int, dict[int, int]]:
    """Per player slot at its goal, how many items for each other slot still lie in its world, as of the server's save
    (rooms.save_state): for the players who are not done yet, as those who are wait for nothing. Only while the game is
    not finished. Empty when Archipelago cannot read the game."""
    if game["finished_at"] is not None or not state:
        return {}
    checks: dict[int, set[int]] = state.get("checks") or {}
    slots = db.query("SELECT slot, type, locations, goal_at, released_at FROM game_slots WHERE game_id = ?",
                     (game["id"],))
    done = {s["slot"] for s in slots if s["type"] == 1 and (s["goal_at"] is not None or s["released_at"] is not None)}
    # a world with every location checked holds nothing any more (released, or played to the end)
    goals = [s for s in slots if s["type"] == 1 and s["goal_at"] is not None
             and len(checks.get(s["slot"], ())) < s["locations"]]
    if not goals or len(done) == len([s for s in slots if s["type"] == 1]):
        return {}
    placements = await ROOMS.placements(game["id"])
    result: dict[int, dict[int, int]] = {}
    for g in goals:
        checked = checks.get(g["slot"], set())
        counts: dict[int, int] = {}
        for location, receiver, _flags, _sphere in placements.get(g["slot"], ()):
            if receiver != g["slot"] and receiver not in done and location not in checked:
                counts[receiver] = counts.get(receiver, 0) + 1
        if counts:
            result[g["slot"]] = counts
    return result
