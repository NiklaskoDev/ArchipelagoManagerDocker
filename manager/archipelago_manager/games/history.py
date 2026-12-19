"""How far each player got over time, and the archive of finished games.

Every look at a game's save (rooms.py, about once a minute while it runs) is recorded here: a point whenever a slot's
number of checked locations changed, the time a slot was first seen at its goal, the time the first location of the
game was checked, and the time everyone was done, which makes the game finished. An administrator can also finish a
game by hand, for one that will not be played to the end.

A slot is done once it reached its goal, or once its player released the rest of their items without reaching it
(!release, or /release from the console): the server checks all their locations then, but keeps no mark of it in the
save, so the moment comes from the server's log (note_release).

The save only says how things stand, not when they happened, so times are when the manager saw them (at most a minute
late), except for checks: the save records when each slot last checked a location. Progress made before the manager
kept a history (an older version, or a seed uploaded half played) is noted as it stood at the first look.
"""
from __future__ import annotations

import time
from typing import Any

from ..core import db
from . import activity

STATUS_GOAL = 30  # ClientStatus.CLIENT_GOAL
MAX_POINTS = 400  # per slot in the chart; more are thinned out evenly
# A save written this long after a release has its checks: the server checks the locations as it announces the release
RELEASE_SAVED_WITHIN = 5
# A slot that is done, or in a game that is over, has nothing more to say about how its player is doing
NO_STATUS = "player_status = NULL, status_note = NULL, status_at = NULL"


def record(game_id: int, state: dict, now: float | None = None) -> bool:
    """Notes what changed since the last look at the save. Returns True when this look finished the game."""
    now = now or time.time()
    players = db.query("SELECT slot, locations, goal_at, released_at FROM game_slots WHERE game_id = ? AND type = 1 "
                       "ORDER BY slot", (game_id,))
    game = db.query_one("SELECT play_started_at, finished_at FROM games WHERE id = ?", (game_id,))
    if not players or not game:
        return False
    # SQLite takes the other columns of a MAX() row from that row: the latest point of each slot
    last = {r["slot"]: r for r in db.query("SELECT slot, MAX(at) AS at, checked FROM game_progress WHERE game_id = ? "
                                           "GROUP BY slot", (game_id,))}
    first_look = not last
    checked_before = sum(r["checked"] for r in last.values())
    started = game["play_started_at"]
    new_goal = False
    released = set()
    with db.connection() as conn:
        for player in players:
            slot = player["slot"]
            info = state["slots"].get(slot, {})
            checked = int(info.get("checked") or 0)
            previous = last.get(slot)
            if previous is None or previous["checked"] != checked:
                at = now
                activity = info.get("last_activity")
                if previous is not None and activity and previous["at"] < activity <= now:
                    at = activity  # the save knows when the latest check happened
                conn.execute("INSERT INTO game_progress(game_id, slot, at, checked) VALUES (?,?,?,?)",
                             (game_id, slot, at, checked))
                # The game began with its first check, if the manager saw it go from none to some
                if not first_look and checked_before == 0 and checked > 0 and (started is None or at < started):
                    started = at
            at_goal = info.get("status") == STATUS_GOAL
            if at_goal and player["goal_at"] is None:
                conn.execute(f"UPDATE game_slots SET goal_at = ?, {NO_STATUS} WHERE game_id = ? AND slot = ?",
                             (now, game_id, slot))
                new_goal = True
            elif not at_goal and player["goal_at"] is not None:  # a restored backup from before the goal
                conn.execute("UPDATE game_slots SET goal_at = NULL, goal_logged_at = NULL WHERE game_id = ? AND slot = ?",
                             (game_id, slot))
            if player["released_at"] is not None:
                # A save written after the release that lacks its checks: a restored backup from before it, or the
                # server stopped before it saved
                saved_at = state.get("saved_at")
                if checked < player["locations"] and saved_at and saved_at > player["released_at"] + RELEASE_SAVED_WITHIN:
                    conn.execute("UPDATE game_slots SET released_at = NULL WHERE game_id = ? AND slot = ?",
                                 (game_id, slot))
                else:
                    released.add(slot)
        if started != game["play_started_at"]:
            conn.execute("UPDATE games SET play_started_at = ? WHERE id = ?", (started, game_id))
        everyone = all(p["slot"] in released or state["slots"].get(p["slot"], {}).get("status") == STATUS_GOAL
                       for p in players)
        # Only a new goal finishes a game (or a release, note_release), so one an administrator took back out of the
        # archive stays out
        finished = everyone and game["finished_at"] is None and (new_goal or first_look)
        if finished:
            _finish(conn, game_id, now)
    return finished


def finish(game_id: int, finished: bool) -> None:
    """Moves a game to the archive by hand, or back out of it."""
    with db.connection() as conn:
        if finished:
            if conn.execute("SELECT finished_at FROM games WHERE id = ?", (game_id,)).fetchone()[0] is None:
                _finish(conn, game_id, time.time())
        else:
            conn.execute("UPDATE games SET finished_at = NULL WHERE id = ?", (game_id,))


def _finish(conn: Any, game_id: int, now: float) -> None:
    conn.execute("UPDATE games SET finished_at = ? WHERE id = ?", (now, game_id))
    conn.execute(f"UPDATE game_slots SET {NO_STATUS} WHERE game_id = ? AND player_status IS NOT NULL", (game_id,))
    if conn.execute("SELECT share_spoiler_when_done FROM games WHERE id = ?", (game_id,)).fetchone()[0]:
        conn.execute("UPDATE game_files SET public = 1 WHERE game_id = ? AND kind = 'spoiler'", (game_id,))


def forget(game_id: int) -> None:
    """After the progress was reset: the game starts over."""
    with db.connection() as conn:
        conn.execute("DELETE FROM game_progress WHERE game_id = ?", (game_id,))
        conn.execute("UPDATE game_slots SET goal_at = NULL, goal_logged_at = NULL, released_at = NULL WHERE game_id = ?",
                     (game_id,))
        conn.execute("UPDATE games SET play_started_at = NULL, finished_at = NULL WHERE id = ?", (game_id,))


def _slot_named(game_id: int, name: str) -> int | None:
    """The player slot of a name in the server's log: the slot's name, or "Alias (Name)" for a player who set an alias.
    A chat line reads "Name: text" and could imitate the server's own lines, so an alias may not hold ": " (nor be
    longer than the server allows); such a player is not recognised."""
    slots = {r["name"]: r["slot"] for r in db.query("SELECT slot, name FROM game_slots WHERE game_id = ? AND type = 1",
                                                     (game_id,))}
    slot = slots.get(name)
    if slot is None and ": " not in name:
        slot = next((s for n, s in slots.items() if name.endswith(f" ({n})") and len(name) - len(n) - 3 <= 16), None)
    return slot


def note_goal(game_id: int, name: str, at: float) -> None:
    """The server announced in its log that a player reached their goal: the moment, to the second, where the save is
    up to a minute late. A player the name does not tell (see _slot_named) has their goal timed from the save."""
    slot = _slot_named(game_id, name)
    if slot is not None:
        db.execute("UPDATE game_slots SET goal_logged_at = ? WHERE game_id = ? AND slot = ? AND goal_logged_at IS NULL",
                   (at, game_id, slot))


def note_release(game_id: int, name: str, at: float) -> bool:
    """The server announced in its log that a player released the rest of their items: that slot is done. Returns True
    when this finished the game, everyone else being done already. A release that comes with the goal (release "auto",
    which the server announces right after the goal, or !release after it) is not noted: the goal says it all, once the
    save has it."""
    slot = _slot_named(game_id, name)
    if slot is None:
        return False
    with db.connection() as conn:
        if not conn.execute(f"UPDATE game_slots SET released_at = ?, {NO_STATUS} WHERE game_id = ? AND slot = ? "
                            "AND type = 1 AND released_at IS NULL AND goal_at IS NULL AND goal_logged_at IS NULL",
                            (at, game_id, slot)).rowcount:
            return False
        return _finish_if_done(conn, game_id, at)


def _finish_if_done(conn: Any, game_id: int, now: float) -> bool:
    if conn.execute("SELECT finished_at FROM games WHERE id = ?", (game_id,)).fetchone()[0] is not None:
        return False
    if conn.execute("SELECT 1 FROM game_slots WHERE game_id = ? AND type = 1 AND goal_at IS NULL AND released_at IS NULL "
                    "LIMIT 1", (game_id,)).fetchone():
        return False
    _finish(conn, game_id, now)
    return True


def catch_up_releases() -> None:
    """Marks the slots released before the manager kept track of releases, from the releases in the games' activity
    (activity.py): those of slots with every location checked, that have not reached their goal. A game that is
    done then goes to the archive."""
    candidates = db.query(
        "SELECT s.game_id, s.slot, g.play_started_at FROM game_slots s JOIN games g ON g.id = s.game_id "
        "WHERE s.type = 1 AND s.goal_at IS NULL AND s.goal_logged_at IS NULL AND s.released_at IS NULL "
        "AND s.locations > 0 "
        "AND (SELECT p.checked FROM game_progress p WHERE p.game_id = s.game_id AND p.slot = s.slot "
        "     ORDER BY p.at DESC LIMIT 1) >= s.locations")
    by_game: dict[int, set[int]] = {}
    started: dict[int, float | None] = {}
    for row in candidates:
        by_game.setdefault(row["game_id"], set()).add(row["slot"])
        started[row["game_id"]] = row["play_started_at"]
    for game_id, slots in by_game.items():
        marked: dict[int, float] = {}
        for name, at in activity.releases(game_id):
            slot = _slot_named(game_id, name)
            # a release before the game (last) began was undone by a reset of its progress
            if slot in slots and slot not in marked and not (started[game_id] and at < started[game_id]):
                marked[slot] = at
        if not marked:
            continue
        with db.connection() as conn:
            for slot, at in marked.items():
                conn.execute(f"UPDATE game_slots SET released_at = ?, {NO_STATUS} WHERE game_id = ? AND slot = ?",
                             (at, game_id, slot))
            last = conn.execute("SELECT MAX(COALESCE(goal_logged_at, goal_at, released_at)) FROM game_slots "
                                "WHERE game_id = ? AND type = 1", (game_id,)).fetchone()[0]
            _finish_if_done(conn, game_id, last or time.time())


def goal_time(slot: Any) -> float | None:
    """When a slot reached its goal: the moment the server announced it, once the save confirms it."""
    if slot["goal_at"] is None:
        return None
    return slot["goal_logged_at"] or slot["goal_at"]


def done_time(slot: Any) -> float | None:
    """When a slot was done: reached its goal, or else released the rest of its items."""
    return goal_time(slot) or slot["released_at"]


def has_history(game_id: int) -> bool:
    return db.query_one("SELECT 1 FROM game_progress WHERE game_id = ? LIMIT 1", (game_id,)) is not None


def thin(points: list[tuple[float, int]], limit: int = MAX_POINTS) -> list[tuple[float, int]]:
    """At most `limit` points, evenly picked, always with the first and the last."""
    if len(points) <= limit:
        return points
    step = (len(points) - 1) / (limit - 1)
    return [points[round(i * step)] for i in range(limit)]


def series(game_id: int) -> dict:
    """The progress of every player slot over time, for the chart and the results."""
    game = db.query_one("SELECT play_started_at, finished_at, start_at, start_stage FROM games WHERE id = ?",
                        (game_id,))
    points: dict[int, list[tuple[float, int]]] = {}
    for row in db.query("SELECT slot, at, checked FROM game_progress WHERE game_id = ? ORDER BY slot, at", (game_id,)):
        points.setdefault(row["slot"], []).append((row["at"], row["checked"]))
    recorded_from = min((p[0][0] for p in points.values()), default=None)
    slots = []
    for s in db.query("SELECT s.slot, s.name, s.game, s.locations, s.goal_at, s.goal_logged_at, s.released_at, "
                      "u.username AS owner "
                      "FROM game_slots s "
                      "LEFT JOIN users u ON u.id = s.user_id WHERE s.game_id = ? AND s.type = 1 ORDER BY s.slot",
                      (game_id,)):
        slots.append({"slot": s["slot"], "name": s["name"], "game": s["game"], "owner": s["owner"],
                      "total": s["locations"], "goal_at": goal_time(s),
                      # released the rest of its items without reaching its goal: done all the same
                      "released_at": s["released_at"] if s["goal_at"] is None else None,
                      "points": [list(p) for p in thin(points.get(s["slot"], []))]})
    return {"play_started_at": game["play_started_at"] if game else None,
            # a race: the planned start, from which every goal is timed
            "race_start": game["start_at"] if game and game["start_at"] and game["start_stage"] == "started" else None,
            "finished_at": game["finished_at"] if game else None,
            "recorded_from": recorded_from, "now": time.time(), "slots": slots}
