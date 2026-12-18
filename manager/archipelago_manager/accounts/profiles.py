"""A user's profile (routes/profiles.py): who they are and how they play, for everyone who is signed in.

The numbers count every game the person has a slot in, read from the database: their slots, the history of each
slot's checks (games/history.py) and the archive. Games are only named to a viewer who sees them themselves
(routes/games.py can_see), so a private game adds to the numbers without showing up in the list or as the fastest goal.
Only player slots count; a game counts once however many slots the person has in it.
"""
from __future__ import annotations

import sqlite3
from collections import Counter
from collections.abc import Callable

from ..core import db
from ..games import history
from . import discord_auth, friends

RECENT_GAMES = 10  # the games listed, the latest first
TOP_WORLDS = 6     # the Archipelago games they play most


def find(username: str) -> sqlite3.Row | None:
    return db.query_one("SELECT * FROM users WHERE username = ?", (username.strip(),))


def _start(slot: sqlite3.Row) -> float | None:
    """Where a slot's time to its goal counts from: a race's planned start, else the game's first check."""
    if slot["start_at"] and slot["start_stage"] == "started":
        return slot["start_at"]
    return slot["play_started_at"]


def _slots(user_id: int) -> list[sqlite3.Row]:
    """The person's player slots with their game, how far each got (the latest point of its history) and when it last
    checked a location, and per game how many players it has and how many are not done (history.py)."""
    return db.query(
        "SELECT s.game_id, s.slot, s.name, s.game, s.locations, s.goal_at, s.goal_logged_at, s.released_at, "
        "s.player_status, s.status_note, g.name AS game_name, g.created_at, g.created_by, g.visibility, g.play_started_at, "
        "g.finished_at, g.start_at, g.start_stage, "
        "(SELECT p.checked FROM game_progress p WHERE p.game_id = s.game_id AND p.slot = s.slot "
        " ORDER BY p.at DESC LIMIT 1) AS checked, "
        "(SELECT MAX(p.at) FROM game_progress p WHERE p.game_id = s.game_id AND p.slot = s.slot) AS last_check, "
        "(SELECT COUNT(*) FROM game_slots o WHERE o.game_id = s.game_id AND o.type = 1) AS players, "
        "(SELECT COUNT(*) FROM game_slots o WHERE o.game_id = s.game_id AND o.type = 1 AND o.goal_at IS NULL "
        " AND o.released_at IS NULL) AS not_done "
        "FROM game_slots s JOIN games g ON g.id = s.game_id WHERE s.user_id = ? AND s.type = 1 "
        "ORDER BY s.game_id, s.slot", (user_id,))


def _outcome(slot: sqlite3.Row) -> str:
    """How the game of a slot stands: "playing", or in the archive "finished" (everyone reached their goal or released
    their items) or "aborted" (as routes/games.py outcome)."""
    if slot["finished_at"] is None:
        return "playing"
    return "finished" if slot["not_done"] == 0 else "aborted"


def profile(person: sqlite3.Row, viewer: sqlite3.Row, can_see: Callable[[sqlite3.Row], bool]) -> dict:
    """The profile of `person` as `viewer` sees it. can_see(row of a game) tells whether the viewer sees that game."""
    me = person["id"] == viewer["id"]
    slots = _slots(person["id"])
    games: dict[int, list[sqlite3.Row]] = {}
    for s in slots:
        games.setdefault(s["game_id"], []).append(s)
    seen: dict[int, bool] = {}

    def visible(game_id: int) -> bool:
        if game_id not in seen:
            row = db.query_one("SELECT * FROM games WHERE id = ?", (game_id,))
            seen[game_id] = bool(row and can_see(row))
        return seen[game_id]

    outcomes = Counter(_outcome(rows[0]) for rows in games.values())
    goals = [s for s in slots if s["goal_at"] is not None]
    # how long each goal took, from the start of its game; the fastest named only when the viewer sees its game
    times = sorted(((goal - start, s) for s in goals
                    if (goal := history.goal_time(s)) and (start := _start(s)) and goal > start), key=lambda t: t[0])
    fastest = next(((seconds, s) for seconds, s in times), None)
    worlds: dict[str, dict] = {}
    for s in slots:
        world = worlds.setdefault(s["game"], {"game": s["game"], "slots": 0, "goals": 0})
        world["slots"] += 1
        world["goals"] += s["goal_at"] is not None
    checked = sum(s["checked"] or 0 for s in slots)
    locations = sum(s["locations"] for s in slots)
    last_checks = [s["last_check"] for s in slots if s["last_check"]]

    recent = []
    # the games played last first: by their last check, else by when they were added
    order = sorted(games.values(), key=lambda rows: max(r["last_check"] or r["created_at"] for r in rows), reverse=True)
    for rows in order:
        if len(recent) == RECENT_GAMES:
            break
        if not visible(rows[0]["game_id"]):
            continue
        first = rows[0]
        said = next((r for r in rows if r["player_status"]), None) if first["finished_at"] is None else None
        recent.append({
            "id": first["game_id"], "name": first["game_name"], "outcome": _outcome(first), "players": first["players"],
            "slots": [{"name": r["name"], "game": r["game"], "goal": r["goal_at"] is not None,
                       "released": r["goal_at"] is None and r["released_at"] is not None} for r in rows],
            "checked": sum(r["checked"] or 0 for r in rows), "locations": sum(r["locations"] for r in rows),
            "last_check": max((r["last_check"] for r in rows if r["last_check"]), default=None),
            "finished_at": first["finished_at"],
            # what they say about how they are doing, while the game is on
            "status": said["player_status"] if said else None, "status_note": said["status_note"] if said else None,
        })

    standing = None if me else friends.standings(viewer["id"]).get(person["id"], "none")
    pair = None if me else db.query_one(
        "SELECT accepted_at FROM friends WHERE (user_id = ? AND friend_id = ?) OR (user_id = ? AND friend_id = ?)",
        (viewer["id"], person["id"], person["id"], viewer["id"]))
    return {
        "id": person["id"], "username": person["username"], "role": person["role"], "me": me,
        "disabled": bool(person["disabled"]),
        "avatar": discord_auth.avatar_url(person),
        "member_since": person["created_at"],
        # the viewer and this person: "friends", "asked" (the viewer asked), "asked_you" or "none"; None for oneself
        "friend": standing,
        "friends_since": pair["accepted_at"] if pair and standing == "friends" else None,
        "games_together": None if me else friends.games_together(viewer["id"], person["id"]),
        "stats": {
            "games": len(games), "playing": outcomes["playing"], "finished": outcomes["finished"],
            "aborted": outcomes["aborted"],
            "slots": len(slots), "goals": len(goals),
            "checked": checked, "locations": locations,
            "fastest_goal": {"seconds": fastest[0], "game": {"id": fastest[1]["game_id"], "name": fastest[1]["game_name"]}
                             if visible(fastest[1]["game_id"]) else None} if fastest else None,
            "average_goal": sum(seconds for seconds, _s in times) / len(times) if times else None,
            "last_played": max(last_checks, default=None),
            "friends": len(friends.friend_ids(person["id"])),
            "generated": db.query_one("SELECT COUNT(*) AS n FROM games WHERE created_by = ? AND job_id IS NOT NULL",
                                      (person["id"],))["n"],
            "yamls": db.query_one("SELECT COUNT(*) AS n FROM configs WHERE user_id = ?", (person["id"],))["n"],
            "signups": db.query_one("SELECT COUNT(DISTINCT signup_id) AS n FROM signup_entries WHERE user_id = ?",
                                    (person["id"],))["n"],
        },
        "worlds": sorted(worlds.values(), key=lambda w: (-w["slots"], w["game"].casefold()))[:TOP_WORLDS],
        "recent": recent,
    }
