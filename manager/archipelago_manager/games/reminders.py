"""Reminders for players who stopped playing while the others play on.

A game reminds a player after remind_days days without playing (the server's remind_days setting, unless the game has
its own; 0 never), once someone else in the game has played since: when everybody left a game alone, nobody holds the
others up. Playing is checking a location (history.py), saying how one is doing (the slot's status) or taking the slot
over. The reminder is a Discord message (player_inactive), which mentions the player if they asked for it, says how many
hinted items of the others wait in their world and suggests handing the slot over; the dashboard and the game page show
it too. It comes again after as many days, at most MAX_REMINDERS times; playing again starts it over.

Players who reached their goal, said they are on a break or offer their slot to someone are not reminded, nor are the
players of a finished game or of one nobody began to play.

Players who reached their goal while items of players who play on are still in their world (holding.py: the server's
release mode leaves them there until the player releases them) are reminded of that instead: an hour (a 24th of
reminder_day_seconds) after their goal, then again after remind_days days, at most MAX_REMINDERS times. Not when only
whoever runs the game may release them (release "disabled"); the game page tells them.
"""
from __future__ import annotations

import asyncio
import logging
import sqlite3
import time

from ..archipelago import apbridge
from ..core import db, settings as app_settings
from .. import notify
from ..notify import push
from ..core.config import CONFIG
from . import history, holding
from .rooms import ROOMS

log = logging.getLogger(__name__)

MAX_DAYS = app_settings.REMIND_MAX_DAYS
MAX_REMINDERS = 3
LISTED = 5  # players named who wait for hinted items; the rest are counted


def days_for(game: sqlite3.Row) -> int:
    return game["remind_days"] if game["remind_days"] is not None else app_settings.get_setting("remind_days")


def last_checks(game_ids: list[int]) -> dict[int, dict[int, float]]:
    """When each slot of these games last checked a location, by game and slot. The history notes where a slot stands
    when it first looks at the save, checks or not: a point without checks is no sign of playing."""
    if not game_ids:
        return {}
    marks = ",".join("?" * len(game_ids))
    result: dict[int, dict[int, float]] = {}
    for r in db.query(f"SELECT game_id, slot, MAX(at) AS at FROM game_progress WHERE game_id IN ({marks}) "
                      f"AND checked > 0 GROUP BY game_id, slot", game_ids):
        result.setdefault(r["game_id"], {})[r["slot"]] = r["at"]
    return result


def _last_checks(game_id: int) -> dict[int, float]:
    return last_checks([game_id]).get(game_id, {})


def idle_since(game: sqlite3.Row, slot: sqlite3.Row, last_checks: dict[int, float] | None = None) -> float | None:
    """When the player of a slot last played: their latest check, their status, or when they took the slot."""
    if last_checks is None:
        last_checks = _last_checks(game["id"])
    times = (last_checks.get(slot["slot"]), slot["status_at"], slot["player_since"], game["play_started_at"])
    return max((at for at in times if at), default=None)


async def _waiting(game_id: int, slot: int) -> dict[int, int]:
    """Per player slot, how many of their hinted items wait in this slot's world, as of the server's save."""
    try:
        state = await ROOMS.save_state(game_id)
    except apbridge.APBridgeError:
        state = None
    counts: dict[int, int] = {}
    for receiving, finding, location, *_rest in (state or {}).get("hints", []):
        if finding == slot and receiving != slot and location not in state["checks"].get(slot, ()):
            counts[receiving] = counts.get(receiving, 0) + 1
    return counts


async def _remind(game: sqlite3.Row, slot: sqlite3.Row, since: float, now: float, names: dict[int, str]) -> None:
    waiting = await _waiting(game["id"], slot["slot"])
    fields = []
    if waiting:
        shown = sorted(waiting.items(), key=lambda kv: (-kv[1], names.get(kv[0], "")))
        lines = [notify.tr("{player}: {n}", player=notify.md(names.get(receiver, "?")), n=n)
                 for receiver, n in shown[:LISTED]]
        if len(shown) > LISTED:
            lines.append(notify.tr("…and {n} more", n=len(shown) - LISTED))
        fields.append((notify.tr("Hinted items of others in their world"), "\n".join(lines)))
    text = notify.tr("{player} has not played {game} for {time}, and the others play on.",
                     player=notify.md(slot["name"]), game=notify.md(game["name"]), time=notify.duration(now - since))
    text += " " + notify.tr("If they cannot play on, they can hand their slot over on the game page.")
    notify.emit("player_inactive", notify.tr("Reminder for {player}", player=slot["name"]), text,
                url=notify.link(f"/games/{game['id']}"), fields=fields, color="warning",
                ping="player_inactive", ping_users={slot["user_id"]}, game_id=game["id"])
    held = sum(waiting.values())
    push.send("player_inactive", {slot["user_id"]},
              lambda language: notify.tr("Reminder for {player}", language=language, player=slot["name"]),
              lambda language: " ".join(filter(None, (
                  notify.tr("You have not played {player} in {game} for {time}, and the others play on.",
                            language=language, player=slot["name"], game=game["name"],
                            time=notify.duration(now - since, language)),
                  notify.tr("Others wait for {n} hinted items in your world." if held != 1
                            else "Others wait for a hinted item in your world.", language=language, n=held)
                  if held else None))),
              path=f"/games/{game['id']}", tag=f"inactive-{game['id']}-{slot['slot']}")


async def _remind_release(game: sqlite3.Row, slot: sqlite3.Row, holds: dict[int, int], names: dict[int, str]) -> None:
    held = sum(holds.values())
    shown = sorted(holds.items(), key=lambda kv: (-kv[1], names.get(kv[0], "")))
    lines = [notify.tr("{player}: {n}", player=notify.md(names.get(receiver, "?")), n=n) for receiver, n in shown[:LISTED]]
    if len(shown) > LISTED:
        lines.append(notify.tr("…and {n} more", n=len(shown) - LISTED))
    text = notify.tr("{player} reached their goal in {game}, but {n} items of players who play on are still in their world."
                     if held != 1 else
                     "{player} reached their goal in {game}, but an item of a player who plays on is still in their world.",
                     player=notify.md(slot["name"]), game=notify.md(game["name"]), n=held)
    text += " " + notify.tr("They can send them out with “Release my items” on the game page.")
    notify.emit("player_inactive", notify.tr("Reminder for {player}", player=slot["name"]), text,
                url=notify.link(f"/games/{game['id']}"), fields=[(notify.tr("Items of others in their world"), "\n".join(lines))],
                color="warning", ping="player_inactive", ping_users={slot["user_id"]}, game_id=game["id"])
    push.send("player_inactive", {slot["user_id"]},
              lambda language: notify.tr("Reminder for {player}", language=language, player=slot["name"]),
              lambda language: notify.tr(
                  "You reached your goal with {player} in {game}, but {n} items of others are still in your world. Release them on the game page."
                  if held != 1 else
                  "You reached your goal with {player} in {game}, but an item of someone else is still in your world. Release it on the game page.",
                  language=language, player=slot["name"], game=game["name"], n=held),
              path=f"/games/{game['id']}", tag=f"release-{game['id']}-{slot['slot']}")


async def _check_releases(game: sqlite3.Row, slots: list[sqlite3.Row], names: dict[int, str], now: float,
                          period: float) -> None:
    """Reminds the players at their goal who still hold items of players who play on (see the module's docstring)."""
    first = CONFIG.reminder_day_seconds / 24
    due = [s for s in slots if s["user_id"] is not None and s["goal_at"] is not None
           and s["release_reminders"] < MAX_REMINDERS
           and now >= max(history.goal_time(s) + first, (s["release_reminded_at"] or 0) + period)]
    if not due:
        return
    try:
        state = await ROOMS.save_state(game["id"])
    except apbridge.APBridgeError:
        return
    if not holding.player_can_release(holding.release_mode(game, state)):
        return
    holds = await holding.held(game, state)
    for slot in due:
        if holds.get(slot["slot"]):
            db.execute("UPDATE game_slots SET release_reminded_at = ?, release_reminders = ? WHERE game_id = ? AND slot = ?",
                       (now, slot["release_reminders"] + 1, game["id"], slot["slot"]))
            await _remind_release(game, slot, holds[slot["slot"]], names)


async def check(now: float | None = None) -> None:
    now = now or time.time()
    day = CONFIG.reminder_day_seconds
    for game in db.query("SELECT * FROM games WHERE finished_at IS NULL AND play_started_at IS NOT NULL"):
        days = days_for(game)
        if not days:
            continue
        period = days * day
        slots = db.query("SELECT * FROM game_slots WHERE game_id = ? AND type = 1", (game["id"],))
        last = _last_checks(game["id"])
        names = {s["slot"]: s["name"] for s in slots}
        for slot in slots:
            if slot["user_id"] is None or slot["goal_at"] is not None or slot["released_at"] is not None \
                    or slot["player_status"] == "away" or slot["handover_at"] is not None:
                continue
            since = idle_since(game, slot, last)
            reminded_at, count = slot["reminded_at"], slot["reminders"]
            if reminded_at and since and since > reminded_at:  # played again since the last reminder
                db.execute("UPDATE game_slots SET reminded_at = NULL, reminders = 0 WHERE game_id = ? AND slot = ?",
                           (game["id"], slot["slot"]))
                reminded_at, count = None, 0
            if since is None or count >= MAX_REMINDERS or now < max(since, reminded_at or 0) + period:
                continue
            # someone else played after this player stopped: they are the ones holding the game up
            others = max((at for other in slots if other["slot"] != slot["slot"]
                          for at in (last.get(other["slot"]), other["goal_at"], other["released_at"]) if at), default=0)
            if others <= since:
                continue
            db.execute("UPDATE game_slots SET reminded_at = ?, reminders = ? WHERE game_id = ? AND slot = ?",
                       (now, count + 1, game["id"], slot["slot"]))
            await _remind(game, slot, since, now, names)
        await _check_releases(game, slots, names, now, period)


async def run_periodically() -> None:
    interval = max(1, min(600, CONFIG.reminder_day_seconds // 144))
    while True:
        await asyncio.sleep(interval)
        try:
            await check()
        except Exception:  # noqa: BLE001 - keep reminding
            log.exception("Reminding players failed")
