"""Hosted games: upload, settings, start/stop, slots and the files players download."""
from __future__ import annotations

import asyncio
import os
import sqlite3
import tempfile
import time
import zipfile
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from ..games import activity, backups, gamepaths, gamestore, ggimport, history, holding, recap, reminders, schedule, spectate, tls, visits, textclient, waiting
from ..accounts import friends
from ..archipelago import apbridge, versions
from ..core import audit, db, ics, settings as app_settings
from ..generation import limits
from .. import notify
from ..notify import push
from ..core.config import CONFIG
from ..games.rooms import ROOMS, STATUS_GOAL, RoomError, mask_secrets, sleep_minutes, slot_rules, valid_password
from ..core.security import admin_user, current_user, is_admin, manages, normal_username, organizer_user
from ..games.textclient import TEXT_CLIENTS

router = APIRouter(prefix="/api")

# ClientStatus values from NetUtils (besides STATUS_GOAL)
STATUS_ONLINE = (5, 10, 20)
# Server options that cannot be changed on a running server (everything else is applied with /option)
RESTART_OPTIONS = {"loglevel", "use_embedded_options"}


# ----------------------------------------------------------------------------------------------------------------------
# access rules
# ----------------------------------------------------------------------------------------------------------------------
def is_participant(game_id: int, user_id: int) -> bool:
    return db.query_one("SELECT 1 FROM game_slots WHERE game_id = ? AND user_id = ?", (game_id, user_id)) is not None


def is_offered_to(game_id: int, user_id: int) -> bool:
    """Whether a player of the game offers their slot to this user (set_handover): they see the game to take it."""
    return db.query_one("SELECT 1 FROM game_slots WHERE game_id = ? AND handover_at IS NOT NULL AND handover_to = ?",
                        (game_id, user_id)) is not None


def can_see(row: sqlite3.Row, user: sqlite3.Row) -> bool:
    """Whether a user sees a game: whoever runs it, its players and those offered a slot, or everyone if it is open."""
    return (manages(row, user) or row["visibility"] == "all" or is_participant(row["id"], user["id"])
            or is_offered_to(row["id"], user["id"]))


def get_game(game_id: int, user: sqlite3.Row) -> sqlite3.Row:
    row = db.query_one("SELECT * FROM games WHERE id = ?", (game_id,))
    if not row or not can_see(row, user):
        raise HTTPException(404, "No such game")
    return row


def managed_game(game_id: int, user: sqlite3.Row) -> sqlite3.Row:
    """A game this user runs: an administrator, or the organizer who added or generated it."""
    row = get_game(game_id, user)
    if not manages(row, user):
        raise HTTPException(403, "Only the organizer of this game and administrators can do this")
    return row


def can_control(game: sqlite3.Row, user: sqlite3.Row, participant: bool | None = None) -> bool:
    """Who starts and stops a game. `participant`: whether the user has a slot in it, when the caller knows."""
    if manages(game, user):
        return True
    if not app_settings.get_setting("users_can_start_rooms"):
        return False
    return participant if participant is not None else is_participant(game["id"], user["id"])


def can_archive(game: sqlite3.Row, user: sqlite3.Row) -> bool:
    """Who moves a game to the archive and back: whoever runs it, and the player who generated it (limits.py)."""
    return manages(game, user) or game["created_by"] == user["id"]


def return_blocked(game: sqlite3.Row, players: list[sqlite3.Row]) -> str | None:
    """Why a game in the archive cannot come back out of it, if it cannot: "finished" (every player is done, so there is
    nothing left to play) or "version" (the Archipelago version it runs on is not installed)."""
    if game["finished_at"] is None:
        return None
    if outcome(game, players) == "finished":
        return "finished"
    if game["ap_version"] and not versions.available(game["ap_version"]):
        return "version"
    return None


def outcome(game: sqlite3.Row, players: list[sqlite3.Row]) -> str | None:
    """How a game in the archive ended: "finished" when every player was done (reached their goal, or released their
    items: history.py), else "aborted"."""
    if game["finished_at"] is None:
        return None
    return "finished" if players and all(slot_done(s) for s in players) else "aborted"


def slot_done(slot: sqlite3.Row) -> bool:
    return slot["goal_at"] is not None or slot["released_at"] is not None


def file_visible(f: sqlite3.Row, game: sqlite3.Row, user: sqlite3.Row) -> bool:
    if manages(game, user):
        return True
    if f["public"]:
        return True
    if f["kind"] == "patch" and f["slot"] is not None:
        slot = db.query_one("SELECT user_id FROM game_slots WHERE game_id = ? AND slot = ?", (game["id"], f["slot"]))
        return bool(slot and slot["user_id"] == user["id"])
    return False


# ----------------------------------------------------------------------------------------------------------------------
# serialization
# ----------------------------------------------------------------------------------------------------------------------
def public_host(request: Request) -> str:
    return app_settings.get_setting("public_host") or request.url.hostname or "localhost"


def _slots_for(game_ids: list[int]) -> dict[int, list[sqlite3.Row]]:
    if not game_ids:
        return {}
    marks = ",".join("?" * len(game_ids))
    rows = db.query(f"SELECT s.*, u.username AS owner, u.disabled AS owner_disabled, o.username AS handover_to_name "
                    f"FROM game_slots s "
                    f"LEFT JOIN users u ON u.id = s.user_id LEFT JOIN users o ON o.id = s.handover_to "
                    f"WHERE s.game_id IN ({marks}) ORDER BY s.game_id, s.slot", game_ids)
    grouped: dict[int, list[sqlite3.Row]] = {}
    for r in rows:
        grouped.setdefault(r["game_id"], []).append(r)
    return grouped


def handover_json(s: sqlite3.Row, game: sqlite3.Row, user: sqlite3.Row, my_slots: list) -> dict | None:
    """A slot its player hands over: to whom (None: whoever takes it), and whether this user can take it."""
    if s["handover_at"] is None or s["type"] != 1 or s["user_id"] is None:
        return None
    for_me = s["handover_to"] is None or s["handover_to"] == user["id"]
    return {"at": s["handover_at"], "from": s["owner"], "to": s["handover_to_name"],
            "to_me": s["handover_to"] == user["id"], "note": s["handover_note"],
            # with "one slot each", someone who already has a slot cannot take another one
            "can_accept": for_me and s["user_id"] != user["id"] and not (game["single_claim"] and my_slots)}


def _for_my_slots(rows: list[sqlite3.Row], slots: dict[int, list[sqlite3.Row]], user: sqlite3.Row) -> dict:
    """What game_summary tells a player about their own slots and needs the database for: for all of a list's games in
    two queries, not two for each game."""
    game_ids = [r["id"] for r in rows if any(s["user_id"] == user["id"] for s in slots.get(r["id"], []))]
    patch_counts: dict[int, int] = {}
    if game_ids:
        marks = ",".join("?" * len(game_ids))
        patch_counts = {r["game_id"]: r["n"] for r in db.query(
            f"SELECT f.game_id, COUNT(*) AS n FROM game_files f JOIN game_slots s ON s.game_id = f.game_id "
            f"AND s.slot = f.slot WHERE f.game_id IN ({marks}) AND f.kind = 'patch' AND s.user_id = ? "
            f"GROUP BY f.game_id", [*game_ids, user["id"]])}
    return {"patch_counts": patch_counts, "last_checks": reminders.last_checks(game_ids)}


def game_summary(row: sqlite3.Row, slots: list[sqlite3.Row], user: sqlite3.Row, host: str,
                 mine_info: dict | None = None) -> dict:
    if mine_info is None:
        mine_info = _for_my_slots([row], {row["id"]: slots}, user)
    runtime = ROOMS.status(row["id"])
    if runtime["state"] == "stopped" and ROOMS.is_asleep(row):
        runtime["state"] = "sleeping"
    mine = [s for s in slots if s["user_id"] == user["id"]]
    games = db.jloads(row["games"], [])
    players = [s for s in slots if s["type"] == 1]
    return {
        "id": row["id"], "name": row["name"], "seed_name": row["seed_name"], "source": row["source"],
        "created_at": row["created_at"], "race_mode": bool(row["race_mode"]),
        "state": runtime["state"], "error": runtime["error"], "started_at": runtime["started_at"],
        "connected": textclient.players_connected(row["id"]),  # stopping and restarting wait for none
        "desired_state": row["desired_state"],
        "sleep_minutes": sleep_minutes(row),  # 0: never falls asleep
        "port": row["port"], "address": f"{host}:{row['port']}" if row["port"] else None,
        # encrypted connections (wss): as the server runs, or as it will start
        "tls": runtime["tls"] if runtime["tls"] is not None else tls.wanted(row),
        "has_password": bool(row["password"]),
        # the password for joining, for the game's players and whoever runs it (the links that open Archipelago need it)
        "password": row["password"] if (mine or manages(row, user)) else None,
        "games": games, "missing_games": apbridge.missing_games(games, row["ap_version"]),
        # the Archipelago version the server runs (players need a client that goes with it); own: not the image's
        "ap_version": apbridge.ap_version(row["ap_version"]), "ap_version_own": row["ap_version"],
        "ap_version_missing": bool(row["ap_version"] and not versions.available(row["ap_version"])),
        "player_count": len(players), "claimed_count": sum(1 for s in players if s["user_id"] is not None),
        "visibility": row["visibility"], "claimable": bool(row["claimable"]),
        "single_claim": bool(row["single_claim"]),
        "play_started_at": row["play_started_at"], "finished_at": row["finished_at"], "outcome": outcome(row, players),
        # a planned start: when, when the server opens, whether a countdown runs, and how far it got
        "start": {"at": row["start_at"], "opens_at": row["start_at"] - row["start_open_minutes"] * 60,
                  "open_minutes": row["start_open_minutes"], "countdown": bool(row["start_countdown"]),
                  "stage": row["start_stage"] or "planned"} if row["start_at"] else None,
        "goal_count": sum(1 for s in players if s["goal_at"] is not None),
        # players who released their items without reaching their goal: done all the same
        "released_count": sum(1 for s in players if s["goal_at"] is None and s["released_at"] is not None),
        # the link for spectators (spectate.py), if the game has one: it shows less than the game page does, so whoever
        # sees the game may pass it on (to viewers, or as the overlay in their stream)
        "spectate_token": row["spectate_token"],
        # with, for a slot whose player was reminded that the others wait (reminders.py), since when they did not play
        "my_slots": [{"slot": s["slot"], "name": s["name"], "game": s["game"],
                      "idle_since": reminders.idle_since(row, s, mine_info["last_checks"].get(row["id"], {}))
                      if s["reminders"] else None} for s in mine],
        # slots offered to this user, or to whoever takes them
        "offered_slots": [{"slot": s["slot"], "name": s["name"], "game": s["game"], **handover}
                          for s in slots if (handover := handover_json(s, row, user, mine)) and handover["can_accept"]],
        "my_file_count": mine_info["patch_counts"].get(row["id"], 0),
        "can_control": can_control(row, user, participant=bool(mine)),
        "can_manage": manages(row, user),
        "can_archive": can_archive(row, user),
        "return_blocked": return_blocked(row, players),
    }


def status_label(status: int, running: bool, released: bool = False) -> str:
    if status == STATUS_GOAL:
        return "goal"
    if released:
        return "released"
    return "online" if running and status in STATUS_ONLINE else "offline"


# ----------------------------------------------------------------------------------------------------------------------
# list / create
# ----------------------------------------------------------------------------------------------------------------------
@router.get("/games")
def list_games(request: Request, user: sqlite3.Row = Depends(current_user)) -> list[dict]:
    if is_admin(user):
        rows = db.query("SELECT * FROM games ORDER BY id DESC")
    else:  # organizers also see the games they run
        rows = db.query("SELECT g.* FROM games g WHERE g.visibility = 'all' OR (? AND g.created_by = ?) OR EXISTS "
                        "(SELECT 1 FROM game_slots s WHERE s.game_id = g.id AND (s.user_id = ? OR "
                        "(s.handover_at IS NOT NULL AND s.handover_to = ?))) ORDER BY g.id DESC",
                        (user["role"] == "organizer", user["id"], user["id"], user["id"]))
    slots = _slots_for([r["id"] for r in rows])
    host = public_host(request)
    mine_info = _for_my_slots(rows, slots, user)
    return [game_summary(r, slots.get(r["id"], []), user, host, mine_info) for r in rows]


@router.post("/games")
async def upload_game(request: Request, file: UploadFile = File(...), name: str = Form(""),
                      start: bool = Form(False), ap_version: str = Form(""),
                      user: sqlite3.Row = Depends(organizer_user)) -> dict:
    try:
        version = versions.check_choice(ap_version)
    except versions.VersionError as e:
        raise HTTPException(e.status, e.message) from None
    tmp = CONFIG.tmp_dir / f"upload-{db.now():.6f}-{user['id']}.bin"
    size = 0
    try:
        with open(tmp, "wb") as out:
            while chunk := await file.read(1 << 20):
                size += len(chunk)
                if size > CONFIG.max_upload_bytes:
                    raise HTTPException(413, "File is too large")
                out.write(chunk)
        try:
            game_id = await gamestore.import_game(tmp, file.filename or "", name=name, created_by=user["id"],
                                                  ap_version=version)
        except gamestore.GameImportError as e:
            raise HTTPException(400, str(e)) from None
    finally:
        tmp.unlink(missing_ok=True)
    audit.note(request, target=("game", game_id, db.query_one("SELECT name FROM games WHERE id = ?", (game_id,))[0]))
    start_error = None
    if start:
        try:
            await ROOMS.start(game_id, announce=True)
        except RoomError as e:
            start_error = str(e)
    return {**await _detail(game_id, user, request), "start_error": start_error}


# ----------------------------------------------------------------------------------------------------------------------
# detail
# ----------------------------------------------------------------------------------------------------------------------
async def _detail(game_id: int, user: sqlite3.Row, request: Request) -> dict:
    row = get_game(game_id, user)
    manager = manages(row, user)
    slots = _slots_for([game_id]).get(game_id, [])
    summary = game_summary(row, slots, user, public_host(request))
    running = summary["state"] in ("starting", "running")
    progress = await ROOMS.progress(game_id)
    state = await ROOMS.save_state(game_id)
    # what the players at their goal still hold for the others, until they release it (holding.py)
    holds = await holding.held(row, state)
    mine = {s["slot"] for s in slots if s["user_id"] == user["id"]}

    files = db.query("SELECT * FROM game_files WHERE game_id = ? ORDER BY filename COLLATE NOCASE", (game_id,))
    visible_files = [f for f in files if file_visible(f, row, user)]
    files_by_slot: dict[int, list[dict]] = {}
    for f in visible_files:
        if f["slot"] is not None and f["kind"] == "patch":
            files_by_slot.setdefault(f["slot"], []).append(_file_json(f))

    # With "one slot each", someone who already has a slot cannot claim another one.
    may_claim = bool(row["claimable"]) and not (row["single_claim"] and summary["my_slots"])
    standing = friends.standings(user["id"])
    slot_items = []
    for s in slots:
        p = progress.get(s["slot"], {})
        slot_items.append({
            "slot": s["slot"], "name": s["name"], "game": s["game"], "type": s["type"],
            "locations": s["locations"], "user_id": s["user_id"], "owner": s["owner"],
            "mine": s["user_id"] == user["id"],
            "claimable": may_claim and s["user_id"] is None and s["type"] == 1,
            "checked": p.get("checked", 0), "hints_used": p.get("hints_used", 0), "goal_at": history.goal_time(s),
            "last_activity": p.get("last_activity"),
            "released_at": s["released_at"],
            # items for other players still in the world of a player at their goal, and how many of them are the viewer's
            "held": sum(holds.get(s["slot"], {}).values()),
            "held_for_me": sum(n for receiver, n in holds.get(s["slot"], {}).items() if receiver in mine),
            "status": status_label(p.get("status", 0), running, s["released_at"] is not None) if s["type"] == 1 else None,
            # what the player says about how they are doing (set_slot_status)
            "player_status": s["player_status"], "status_note": s["status_note"], "status_at": s["status_at"],
            "handover": handover_json(s, row, user, summary["my_slots"]),
            "files": files_by_slot.get(s["slot"], []),
            # the viewer and the slot's owner (accounts/friends.py): "friends", "asked", "asked_you" or "none", for a
            # button to add them; None for the viewer's own slots, those without an owner and disabled accounts
            "friend": None if s["user_id"] in (None, user["id"]) or s["owner_disabled"]
            else standing.get(s["user_id"], "none"),
        })
    shared = [_file_json(f) for f in visible_files if not (f["slot"] is not None and f["kind"] == "patch")]
    total = sum(s["locations"] for s in slots if s["type"] == 1)
    checked = sum(i["checked"] for i in slot_items if i["type"] == 1)
    # The generation job knows the configs and options of the game, to generate it again (jobs are pruned eventually)
    job = db.query_one("SELECT created_by FROM jobs WHERE id = ?", (row["job_id"],)) if row["job_id"] else None

    detail = {
        **summary,
        "slots": slot_items, "shared_files": shared,
        "progress": {"checked": checked, "total": total},
        "options": db.jloads(row["options"], {}),
        "generator_version": row["generator_version"], "min_server_version": row["min_server_version"],
        "job_id": row["job_id"],
        "job_available": bool(job and (manager or job["created_by"] == user["id"])),
        "share_spoiler_when_done": bool(row["share_spoiler_when_done"]),
        # whether players at their goal can send out what they hold themselves (holding.py)
        "players_can_release": holding.player_can_release(holding.release_mode(row, state)),
    }
    if manager:
        detail["notes"] = row["notes"]  # for whoever runs the game only
        detail["server_password"] = row["server_password"]
        detail["has_save"] = gamepaths.save_path(game_id).is_file()
        # like a password: whoever has it can post to the channel
        detail["discord_webhook_url"] = row["discord_webhook_url"] or ""
        detail["notify_status"] = notify.game_status(game_id)
        # the link for spectators (spectate.py), and when players are reminded that the others wait for them
        detail["spectate"] = {"token": row["spectate_token"], "activity": bool(row["spectate_activity"])} \
            if row["spectate_token"] else None
        detail["remind_days"] = row["remind_days"]  # None: the server's default
        detail["remind_days_default"] = app_settings.get_setting("remind_days")
    return detail


def _file_json(f: sqlite3.Row) -> dict:
    return {"id": f["id"], "filename": f["filename"], "size": f["size"], "kind": f["kind"], "slot": f["slot"],
            "public": bool(f["public"])}


@router.get("/games/{game_id}")
async def game_detail(game_id: int, request: Request, user: sqlite3.Row = Depends(current_user)) -> dict:
    return await _detail(game_id, user, request)


# ----------------------------------------------------------------------------------------------------------------------
# settings
# ----------------------------------------------------------------------------------------------------------------------
class GamePatch(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    port: int | None = None
    password: str | None = Field(default=None, max_length=64)
    server_password: str | None = Field(default=None, max_length=64)
    options: dict | None = None
    visibility: str | None = None
    claimable: bool | None = None
    single_claim: bool | None = None
    notes: str | None = Field(default=None, max_length=2000)
    share_spoiler_when_done: bool | None = None
    finished: bool | None = None
    discord_webhook_url: str | None = Field(default=None, max_length=512)
    start_at: float | None = None  # null takes a planned start back
    start_open_minutes: int | None = None
    start_countdown: bool | None = None
    ap_version: str | None = Field(default=None, max_length=20)  # "": the image's
    spectate_activity: bool | None = None
    remind_days: int | None = None  # None (sent as null): the server's default; 0: never


def _check_webhook(url: str, user: sqlite3.Row) -> None:
    if not app_settings.valid_url(url):
        raise HTTPException(400, "The webhook address must start with http:// or https://")
    # The manager posts to the address it is given: an organizer's game gets Discord's webhooks, not any address
    if not is_admin(user) and not app_settings.discord_webhook(url):
        raise HTTPException(400, "Enter the address of a Discord webhook (https://discord.com/api/webhooks/…)")


@router.patch("/games/{game_id}")
async def patch_game(game_id: int, body: GamePatch, request: Request, user: sqlite3.Row = Depends(current_user)) -> dict:
    row = managed_game(game_id, user)
    changes: dict[str, object] = {}
    given = body.model_fields_set
    restart_required = False

    if "name" in given and body.name is not None:
        if not body.name.strip():
            raise HTTPException(400, "The name cannot be empty")
        changes["name"] = body.name.strip()
    if "port" in given and body.port is not None:
        if not (1024 <= body.port <= 65535):
            raise HTTPException(400, "Port must be between 1024 and 65535")
        # the ports published for games; an administrator may know of others
        if not is_admin(user) and not (CONFIG.port_start <= body.port <= CONFIG.port_end):
            raise HTTPException(400, f"Pick a port between {CONFIG.port_start} and {CONFIG.port_end}")
        if db.query_one("SELECT 1 FROM games WHERE port = ? AND id != ?", (body.port, game_id)):
            raise HTTPException(409, f"Port {body.port} is already used by another game")
        if body.port != row["port"]:
            changes["port"] = body.port
            restart_required = ROOMS.is_active(game_id)
    for field in ("password", "server_password"):
        if field in given and getattr(body, field) is not None:
            value = getattr(body, field)
            if value and not valid_password(value):
                raise HTTPException(400, "Passwords cannot contain spaces or control characters, "
                                         "and 'null' and 'none' are reserved by the server")
            changes[field] = value or None
    if "options" in given and body.options is not None:
        current = app_settings.clean_server_options(db.jloads(row["options"], {}))
        try:
            merged = app_settings.clean_server_options(body.options, base=current)
        except app_settings.SettingsError as e:
            raise HTTPException(400, str(e)) from None
        changes["options"] = db.jdumps(merged)
        if any(merged[key] != current[key] for key in RESTART_OPTIONS):
            restart_required = restart_required or ROOMS.is_active(game_id)
    if "visibility" in given and body.visibility is not None:
        if body.visibility not in ("participants", "all"):
            raise HTTPException(400, "Visibility must be 'participants' or 'all'")
        changes["visibility"] = body.visibility
    if "claimable" in given and body.claimable is not None:
        changes["claimable"] = int(body.claimable)
    if "single_claim" in given and body.single_claim is not None:
        changes["single_claim"] = int(body.single_claim)
    if "notes" in given:
        changes["notes"] = (body.notes or "").strip() or None
    if "share_spoiler_when_done" in given and body.share_spoiler_when_done is not None:
        changes["share_spoiler_when_done"] = int(body.share_spoiler_when_done)
    announce_start = False
    if "start_at" in given:
        if body.start_at is None:
            changes["start_at"] = changes["start_stage"] = None
        elif body.start_at != row["start_at"]:
            if not (time.time() + 60 <= body.start_at <= time.time() + 366 * 86400):
                raise HTTPException(400, "Pick a start at least a minute from now and within a year")
            changes["start_at"], changes["start_stage"] = body.start_at, None
            announce_start = True
    if "start_open_minutes" in given and body.start_open_minutes is not None:
        if not 0 <= body.start_open_minutes <= schedule.MAX_OPEN_MINUTES:
            raise HTTPException(400, f"The server can open at most {schedule.MAX_OPEN_MINUTES} minutes before the start")
        changes["start_open_minutes"] = body.start_open_minutes
    if "start_countdown" in given and body.start_countdown is not None:
        changes["start_countdown"] = int(body.start_countdown)
    if "ap_version" in given and body.ap_version is not None:
        try:
            version = versions.check_choice(body.ap_version)
        except versions.VersionError as e:
            raise HTTPException(e.status, e.message) from None
        needed = apbridge.parse_version(row["min_server_version"] or "")
        if needed and (apbridge.version_tuple(version) or needed) < needed:
            raise HTTPException(400, f"This multiworld needs Archipelago {row['min_server_version']} or newer")
        if version != row["ap_version"]:
            changes["ap_version"] = version
            restart_required = restart_required or ROOMS.is_active(game_id)
    if "discord_webhook_url" in given and body.discord_webhook_url is not None:
        webhook = body.discord_webhook_url.strip()
        if webhook and webhook != row["discord_webhook_url"]:
            _check_webhook(webhook, user)
        if (webhook or None) != row["discord_webhook_url"]:
            changes["discord_webhook_url"] = webhook or None
            notify.forget_game(game_id)
    if "spectate_activity" in given and body.spectate_activity is not None:
        changes["spectate_activity"] = int(body.spectate_activity)
    if "remind_days" in given:
        if body.remind_days is not None and not 0 <= body.remind_days <= reminders.MAX_DAYS:
            raise HTTPException(400, f"Remind players after at most {reminders.MAX_DAYS} days")
        changes["remind_days"] = body.remind_days

    if changes:
        assignments = ", ".join(f"{k} = ?" for k in changes)
        db.execute(f"UPDATE games SET {assignments} WHERE id = ?", [*changes.values(), game_id])
        await ROOMS.apply_options(game_id)
    if "finished" in given and body.finished is not None:  # after the spoiler setting, which finishing applies
        if body.finished and row["finished_at"] is None:
            await ROOMS.stop(game_id)  # as when it is moved to the archive (archive_game)
        history.finish(game_id, body.finished)
    if announce_start:
        schedule.announce(game_id)
    # the log names what really changed: the settings form sends every field
    differs = {key for key, value in changes.items() if key != "start_stage" and (
        db.jloads(row[key], {}) != db.jloads(value, {}) if key == "options" else row[key] != value)}
    if "finished" in given and body.finished is not None and body.finished != (row["finished_at"] is not None):
        differs.add("finished")
    audit.note(request, changed=sorted(differs))
    return {**await _detail(game_id, user, request), "restart_required": restart_required}


class Archive(BaseModel):
    archived: bool


@router.post("/games/{game_id}/archive")
async def archive_game(game_id: int, body: Archive, request: Request, user: sqlite3.Row = Depends(current_user)) -> dict:
    """Moves a game to the archive (finished, or aborted before everyone reached their goal), stopping its server, or an
    aborted one back out of it."""
    row = get_game(game_id, user)
    if not can_archive(row, user):
        raise HTTPException(403, "Only whoever runs this game, or the player who generated it, can move it to the archive")
    if not body.archived and row["finished_at"] is not None:
        players = [s for s in _slots_for([game_id]).get(game_id, []) if s["type"] == 1]
        blocked = return_blocked(row, players)
        if blocked == "finished":
            raise HTTPException(409, "Every player in this game reached their goal or released their items, so it stays "
                                     "in the archive")
        if blocked == "version":
            raise HTTPException(409, f"Archipelago {row['ap_version']} is not installed on this server")
        try:
            limits.check_unarchive(row, user)
        except limits.LimitError as e:
            raise HTTPException(409, e.message) from None
    if body.archived and row["finished_at"] is None:
        await ROOMS.stop(game_id)  # a game in the archive is over: nobody plays on it any more
    history.finish(game_id, body.archived)
    audit.note(request, archived=body.archived)
    return await _detail(game_id, user, request)


@router.delete("/games/{game_id}")
async def remove_game(game_id: int, user: sqlite3.Row = Depends(current_user)) -> dict:
    managed_game(game_id, user)
    await gamestore.delete_game(game_id)
    notify.forget_game(game_id)
    return {"ok": True}


class NotificationTest(BaseModel):
    # The address from the form, so it can be tried before saving. Without one, the saved address is used.
    discord_webhook_url: str | None = Field(default=None, max_length=512)


@router.post("/games/{game_id}/test-notification")
async def test_game_notification(game_id: int, body: NotificationTest, user: sqlite3.Row = Depends(current_user)) -> dict:
    row = managed_game(game_id, user)
    url = (body.discord_webhook_url or "").strip() or row["discord_webhook_url"]
    if not url:
        raise HTTPException(400, "Enter a Discord webhook address first")
    if url != row["discord_webhook_url"]:
        _check_webhook(url, user)
    try:
        await notify.send_test(url, game_id=game_id, game_name=row["name"])
    except notify.DeliveryError as e:
        raise HTTPException(400, str(e)) from None
    return {"ok": True, "notify_status": notify.game_status(game_id)}


@router.post("/games/{game_id}/spectate")
async def new_spectate_link(game_id: int, request: Request, user: sqlite3.Row = Depends(current_user)) -> dict:
    """A link for spectators (spectate.py): a new one, which ends the old one if there was one."""
    managed_game(game_id, user)
    spectate.new_link(game_id)
    return await _detail(game_id, user, request)


@router.delete("/games/{game_id}/spectate")
async def end_spectate_link(game_id: int, request: Request, user: sqlite3.Row = Depends(current_user)) -> dict:
    managed_game(game_id, user)
    spectate.end_link(game_id)
    return await _detail(game_id, user, request)


# ----------------------------------------------------------------------------------------------------------------------
# running
# ----------------------------------------------------------------------------------------------------------------------
def _controllable(game_id: int, user: sqlite3.Row) -> sqlite3.Row:
    row = get_game(game_id, user)
    if not can_control(row, user):
        raise HTTPException(403, "You are not allowed to control this game")
    return row


@router.post("/games/{game_id}/start")
async def start_game(game_id: int, request: Request, user: sqlite3.Row = Depends(current_user)) -> dict:
    row = _controllable(game_id, user)
    if row["start_at"] and row["start_stage"] is None and not manages(row, user):
        raise HTTPException(409, "This game opens at its planned time. An administrator can open it earlier.")
    try:
        async with limits.starting(row, user):
            await ROOMS.start(game_id, announce=True)
    except limits.LimitError as e:
        raise HTTPException(409, e.message) from None
    except RoomError as e:
        raise HTTPException(409, str(e)) from None
    return await _detail(game_id, user, request)


@router.post("/games/{game_id}/wake")
async def wake_game(game_id: int, request: Request, user: sqlite3.Row = Depends(current_user)) -> dict:
    """A player opened the game page: wakes the game up if it is asleep, and keeps it awake a while longer if not."""
    row = get_game(game_id, user)
    if not (manages(row, user) or is_participant(game_id, user["id"])):
        raise HTTPException(403, "Only the players of this game can wake it up")
    try:
        woken = await ROOMS.wake(game_id)
    except RoomError as e:
        raise HTTPException(409, str(e)) from None
    if woken:  # the log has every start, but not every look at a game that is awake anyway
        audit.record(user, "game.wake", ("game", game_id, row["name"]))
    return await _detail(game_id, user, request)


def _nobody_connected(game_id: int) -> None:
    """A server is stopped or restarted only when that throws nobody out of the game."""
    connected = textclient.players_connected(game_id)
    if connected == 1:
        raise HTTPException(409, "A player is connected to this game. Its server can be stopped or restarted once "
                                 "nobody is connected.")
    if connected:
        raise HTTPException(409, f"{connected} players are connected to this game. Its server can be stopped or "
                                 "restarted once nobody is connected.")


@router.post("/games/{game_id}/stop")
async def stop_game(game_id: int, request: Request, user: sqlite3.Row = Depends(current_user)) -> dict:
    _controllable(game_id, user)
    _nobody_connected(game_id)
    await ROOMS.stop(game_id)
    return await _detail(game_id, user, request)


@router.post("/games/{game_id}/restart")
async def restart_game(game_id: int, request: Request, user: sqlite3.Row = Depends(current_user)) -> dict:
    row = _controllable(game_id, user)
    _nobody_connected(game_id)
    try:
        async with limits.starting(row, user):  # restarting a stopped game starts it
            await ROOMS.restart(game_id)
    except limits.LimitError as e:
        raise HTTPException(409, e.message) from None
    except RoomError as e:
        raise HTTPException(409, str(e)) from None
    return await _detail(game_id, user, request)


@router.post("/games/{game_id}/reset-save")
async def reset_save(game_id: int, request: Request, user: sqlite3.Row = Depends(current_user)) -> dict:
    managed_game(game_id, user)
    if ROOMS.is_active(game_id):
        raise HTTPException(409, "Stop the server before resetting its progress")
    backups.create(game_id, "before-reset")  # so a reset can be undone
    gamepaths.save_path(game_id).unlink(missing_ok=True)
    ROOMS.forget_progress(game_id)
    history.forget(game_id)
    return await _detail(game_id, user, request)


class GGImport(BaseModel):
    room: str = Field(max_length=300)


@router.post("/games/{game_id}/import-gg")
async def import_from_archipelago_gg(game_id: int, body: GGImport, request: Request,
                                     user: sqlite3.Row = Depends(current_user)) -> dict:
    """Takes over how far everyone got in a room on archipelago.gg that hosts this multiworld (ggimport.py)."""
    managed_game(game_id, user)
    try:
        result = await ggimport.take_over(game_id, body.room)
    except ggimport.GGImportError as e:
        raise HTTPException(e.status, e.message) from None
    audit.note(request, room=result["room"], checked=result["checked"], patches=result["patches"])
    return {**await _detail(game_id, user, request), "imported": result}


# ----------------------------------------------------------------------------------------------------------------------
# backups of the save
# ----------------------------------------------------------------------------------------------------------------------
@router.get("/games/{game_id}/backups")
def list_backups(game_id: int, user: sqlite3.Row = Depends(current_user)) -> dict:
    managed_game(game_id, user)
    return {"backups": backups.listing(game_id), "has_save": gamepaths.save_path(game_id).is_file(),
            "interval_minutes": backups.AUTO_INTERVAL // 60, "keep_auto": backups.KEEP_AUTO}


@router.post("/games/{game_id}/backups")
def create_backup(game_id: int, user: sqlite3.Row = Depends(current_user)) -> dict:
    managed_game(game_id, user)
    entry = backups.create(game_id, "manual")
    if entry is None:
        raise HTTPException(409, "This game has no saved progress yet")
    return list_backups(game_id, user)


@router.post("/games/{game_id}/backups/{name}/restore")
async def restore_backup(game_id: int, name: str, request: Request, user: sqlite3.Row = Depends(current_user)) -> dict:
    managed_game(game_id, user)
    if ROOMS.is_active(game_id):
        raise HTTPException(409, "Stop the server before restoring a backup")
    try:
        backups.restore(game_id, name)
    except backups.BackupError as e:
        raise HTTPException(404, str(e)) from None
    ROOMS.forget_progress(game_id)
    return await _detail(game_id, user, request)


@router.get("/games/{game_id}/backups/{name}")
def download_backup(game_id: int, name: str, user: sqlite3.Row = Depends(current_user)) -> FileResponse:
    managed_game(game_id, user)
    try:
        path = backups.path_of(game_id, name)
    except backups.BackupError as e:
        raise HTTPException(404, str(e)) from None
    return FileResponse(path, media_type="application/octet-stream", filename=name)


@router.delete("/games/{game_id}/backups/{name}")
def delete_backup(game_id: int, name: str, user: sqlite3.Row = Depends(current_user)) -> dict:
    managed_game(game_id, user)
    try:
        backups.delete(game_id, name)
    except backups.BackupError as e:
        raise HTTPException(404, str(e)) from None
    return list_backups(game_id, user)


class Command(BaseModel):
    command: str = Field(max_length=500)


@router.post("/games/{game_id}/command")
async def send_command(game_id: int, body: Command, request: Request,
                       user: sqlite3.Row = Depends(current_user)) -> dict:
    managed_game(game_id, user)
    try:
        await ROOMS.send_command(game_id, body.command)
    except RoomError as e:
        raise HTTPException(409, str(e)) from None
    audit.note(request, command=mask_secrets(body.command.strip()))
    return {"ok": True}


@router.get("/games/{game_id}/log")
def game_log(game_id: int, after: int = 0, user: sqlite3.Row = Depends(current_user)) -> dict:
    managed_game(game_id, user)
    return ROOMS.log_since(game_id, after)


# ----------------------------------------------------------------------------------------------------------------------
# slots
# ----------------------------------------------------------------------------------------------------------------------
class SlotAssign(BaseModel):
    user_id: int | None


# What a slot forgets when it gets a new player: what the last one said about it, their offer to hand it over and the
# reminders they got; since when the new one has it (the first parameter)
NEW_PLAYER = ("player_since = ?, player_status = NULL, status_note = NULL, status_at = NULL, "
              "handover_at = NULL, handover_to = NULL, handover_note = NULL, reminded_at = NULL, reminders = 0, "
              "release_reminded_at = NULL, release_reminders = 0")


def _get_slot(game_id: int, slot: int) -> sqlite3.Row:
    row = db.query_one("SELECT * FROM game_slots WHERE game_id = ? AND slot = ?", (game_id, slot))
    if not row:
        raise HTTPException(404, "No such slot")
    return row


@router.get("/games/{game_id}/history")
def progress_history(game_id: int, user: sqlite3.Row = Depends(current_user)) -> dict:
    """Every player's checked locations over time, when they reached their goal, and when the game was played."""
    get_game(game_id, user)
    return history.series(game_id)


@router.get("/games/{game_id}/activity")
async def game_activity(game_id: int, after: int = 0, user: sqlite3.Row = Depends(current_user)) -> dict:
    """What happens in the multiworld (activity.py): for everyone who sees the game. On the event loop, where the feed
    grows: a thread could find it changing while it is read."""
    get_game(game_id, user)
    return await with_item_classes(game_id, activity.entries(game_id, after))


async def with_item_classes(game_id: int, found: dict) -> dict:
    """The items sent and hinted with their class (progression, useful, trap or filler), for the feed to color them as
    Archipelago's text client does. The server's log does not say it: the multidata does, by where the item lies."""
    if not any(e["kind"] in ("item", "hint") for e in found["entries"]):
        return found
    flags = await ROOMS.item_flags(game_id)
    found["entries"] = [
        {**e, "item_class": textclient.item_kind(flag)}
        if e["kind"] in ("item", "hint") and (flag := flags.get((e.get("finder"), e.get("location")))) is not None else e
        for e in found["entries"]]
    return found


class Visit(BaseModel):
    dismiss: bool = False


@router.post("/games/{game_id}/visit")
async def game_visit(game_id: int, body: Visit, user: sqlite3.Row = Depends(current_user)) -> dict:
    """The game page is open: notes the visit, and returns for a player of the game what happened while they were away
    (visits.py). `dismiss` puts that summary away."""
    get_game(game_id, user)
    slots = {r["name"] for r in db.query("SELECT name FROM game_slots WHERE game_id = ? AND user_id = ?",
                                          (game_id, user["id"]))}
    if not slots:
        return {"summary": None}
    since = visits.visit(game_id, user["id"], dismiss=body.dismiss)
    return {"summary": visits.summary(game_id, slots, since) if since else None}


SLOT_STATUSES = ("playing", "stuck", "away")
STATUS_NOTE_LENGTH = 140
STUCK_ANNOUNCE_PAUSE = 10 * 60  # one message per slot in this time, however often someone gets stuck again
_stuck_announced: dict[tuple[int, int], float] = {}


class SlotStatus(BaseModel):
    status: str | None = None  # SLOT_STATUSES, or None for no status
    note: str = Field(default="", max_length=1000)
    # a player who says they are stuck: tell the Discord channel whose worlds hold their next items (waiting.py)
    share_waiting: bool = False


@router.put("/games/{game_id}/slots/{slot}/status")
async def set_slot_status(game_id: int, slot: int, body: SlotStatus, request: Request,
                          user: sqlite3.Row = Depends(current_user)) -> dict:
    """What the player of a slot says about how they are doing: playing, stuck (waiting for items), or away, with a
    short note. Everyone who sees the game sees it, and the activity feed has it."""
    game = get_game(game_id, user)
    target = _get_slot(game_id, slot)
    if not (manages(game, user) or (target["user_id"] is not None and target["user_id"] == user["id"])):
        raise HTTPException(403, "Only the player of this slot can say how they are doing")
    if target["type"] != 1:
        raise HTTPException(400, "Only player slots have a status")
    if body.status is not None and body.status not in SLOT_STATUSES:
        raise HTTPException(400, "The status must be playing, stuck or away")
    # cleared when the slot is done or the game is over (history.NO_STATUS)
    if body.status is not None and (target["goal_at"] is not None or target["released_at"] is not None
                                    or game["finished_at"] is not None):
        raise HTTPException(400, "A slot that is done, or in a game that is over, has no status")
    note = "".join(ch for ch in " ".join(body.note.split()) if ch.isprintable()) if body.status else ""
    if len(note) > STATUS_NOTE_LENGTH:
        raise HTTPException(400, f"Keep the note to {STATUS_NOTE_LENGTH} characters")
    if (body.status, note or None) != (target["player_status"], target["status_note"]):
        db.execute("UPDATE game_slots SET player_status = ?, status_note = ?, status_at = ? WHERE game_id = ? AND slot = ?",
                   (body.status, note or None, time.time(), game_id, slot))
        activity.add(game_id, {"kind": "status", "player": target["name"], "status": body.status,
                               **({"note": note} if note else {})})
        if body.status == "stuck" and target["player_status"] != "stuck":
            # only the player chooses to tell whose worlds hold their next items, and not in a race
            share = body.share_waiting and target["user_id"] == user["id"] and not game["race_mode"]
            await _announce_stuck(game, target, note, share)
    return await _detail(game_id, user, request)


@router.get("/games/{game_id}/slots/{slot}/waiting-on")
async def slot_waiting_on(game_id: int, slot: int, user: sqlite3.Row = Depends(current_user)) -> dict:
    """Whose worlds hold the next progression items of a slot, worlds and counts only (waiting.py): for its player, and
    the administrators, who see the whole spoiler anyway. Not in a race."""
    game = get_game(game_id, user)
    target = _get_slot(game_id, slot)
    if target["type"] != 1 or not (target["user_id"] == user["id"] or is_admin(user)):
        raise HTTPException(404, "No such slot")
    if game["race_mode"]:
        raise HTTPException(403, "Not in a race: it would tell where items are")
    return await waiting.waiting_on(game, target)


async def _announce_stuck(game: sqlite3.Row, slot: sqlite3.Row, note: str, share_waiting: bool = False) -> None:
    """Tells Discord that a player is stuck, with where the items hinted for them are, so whoever has one knows, and
    whose worlds hold their next items if they said so; and those players in their browser."""
    key = (game["id"], slot["slot"])
    if not (notify.wanted("player_stuck", game["id"]) or push.anyone()) \
            or time.time() - _stuck_announced.get(key, 0) < STUCK_ANNOUNCE_PAUSE:
        return
    _stuck_announced[key] = time.time()
    fields = []
    try:
        hints = [h for h in (await ROOMS.tracker(game["id"], slot["slot"]))["hints"] if h["for_me"] and not h["found"]]
    except apbridge.APBridgeError:
        hints = []
    if hints:
        lines = [notify.tr("**{item}** at {location} in {finder}'s world", item=notify.md(h["item"]),
                           location=notify.md(h["location"]), finder=notify.md(h["finder"])) for h in hints[:8]]
        if len(hints) > 8:
            lines.append(notify.tr("…and {n} more", n=len(hints) - 8))
        fields.append((notify.tr("Hinted items they wait for"), "\n".join(lines)))
    if share_waiting:
        try:
            worlds = (await waiting.waiting_on(game, slot))["worlds"]
        except apbridge.APBridgeError:
            worlds = []
        if worlds:
            lines = [notify.tr("their own world: {n}", n=w["count"]) if w["own"]
                     else notify.tr("{player}: {n}", player=notify.md(w["name"]), n=w["count"]) for w in worlds[:8]]
            if len(worlds) > 8:
                lines.append(notify.tr("…and {n} more", n=len(worlds) - 8))
            fields.append((notify.tr("Worlds with their next items"), "\n".join(lines)))
    owners = {r["user_id"] for r in db.query("SELECT user_id FROM game_slots WHERE game_id = ? AND user_id IS NOT NULL",
                                             (game["id"],))} - {slot["user_id"]}
    notify.emit("player_stuck", notify.tr("{player} is stuck", player=slot["name"]),
                notify.tr("In {game}: {note}", game=notify.md(game["name"]), note=notify.md(note)) if note
                else notify.tr("In {game}, waiting for items.", game=notify.md(game["name"])),
                url=notify.link(f"/games/{game['id']}"), fields=fields, color="warning",
                ping="player_stuck", ping_users=owners, game_id=game["id"])
    _push_stuck(game, slot, note, hints, owners)


def _push_stuck(game: sqlite3.Row, slot: sqlite3.Row, note: str, hints: list[dict], owners: set[int]) -> None:
    """In the browser: the players whose worlds hold what a stuck player waits for (their hinted items), each with
    their part of it. When nobody's world is known to, everyone else in the game."""
    players = {r["slot"]: r["user_id"] for r in db.query(
        "SELECT slot, user_id FROM game_slots WHERE game_id = ? AND user_id IS NOT NULL", (game["id"],))}
    held: dict[int, list[dict]] = {}
    for hint in hints:
        holder = players.get(hint["finder_slot"])
        if holder is not None and holder != slot["user_id"]:
            held.setdefault(holder, []).append(hint)
    for holder, hinted in held.items():
        _push_waiting(game, slot, holder, hinted)
    if not held:
        push.send("player_stuck", owners,
                  lambda language: notify.tr("{player} is stuck", language=language, player=slot["name"]),
                  lambda language: notify.tr("In {game}: {note}", language=language, game=game["name"], note=note)
                  if note else notify.tr("In {game}, waiting for items.", language=language, game=game["name"]),
                  path=f"/games/{game['id']}", urgency="high")


def _push_waiting(game: sqlite3.Row, slot: sqlite3.Row, holder: int, waiting: list[dict]) -> None:
    push.send("player_stuck", {holder},
              lambda language: notify.tr("{player} waits for an item from your world" if len(waiting) == 1
                                         else "{player} waits for {n} items from your world", language=language,
                                         player=slot["name"], n=len(waiting)),
              lambda language: notify.tr("In {game}: {items}", language=language, game=game["name"], items=", ".join(
                  notify.tr("{item} at {location}", language=language, item=h["item"], location=h["location"])
                  for h in waiting)),
              path=f"/games/{game['id']}", urgency="high")


@router.get("/games/{game_id}/start.ics")
def start_calendar(game_id: int, request: Request, lang: str = "en", user: sqlite3.Row = Depends(current_user)):
    """The planned start as a calendar file, reminding when the server opens (or ten minutes before the start)."""
    game = get_game(game_id, user)
    if not game["start_at"]:
        raise HTTPException(404, "This game has no planned start")
    language = lang if lang in ics.LANGUAGES else "en"
    base, host = ics.site(request)
    opens = game["start_open_minutes"]
    return ics.response(ics.event(
        uid=f"game-{game_id}-start@{host}", at=game["start_at"],
        summary=notify.tr("Planned start: {game}", language=language, game=game["name"]),
        description=notify.tr("The server opens before the start, so everyone can connect and get ready.", language=language)
        if opens else "", url=f"{base}/#/games/{game_id}", remind_minutes=opens or 10), game["name"])


@router.get("/games/{game_id}/slots/{slot}/tracker")
async def slot_tracker(game_id: int, slot: int, user: sqlite3.Row = Depends(current_user)) -> dict:
    """What a slot has received (and when, as far as the game's activity feed knows), which of its locations are
    checked, and its hints. For its owner and admins."""
    game = get_game(game_id, user)
    row = db.query_one("SELECT user_id, type FROM game_slots WHERE game_id = ? AND slot = ?", (game_id, slot))
    if not row or row["type"] != 1 or (row["user_id"] != user["id"] and not manages(game, user)):
        raise HTTPException(404, "No such slot")
    data = dict(await ROOMS.tracker(game_id, slot))
    # when each item came, from the game's activity feed; and for the player, since when an item is new to them
    sent = activity.received_times(game_id, data["name"])
    data["items"] = [{**item, "at": None if item["start"] else sent.get((item["from"], item["location"]))}
                     for item in data["items"]]
    data["new_since"] = visits.away_since(game_id, user["id"]) if row["user_id"] == user["id"] else None
    # the rules the server ran with as of its save; before the first save, the ones it will be started with
    rules = data.pop("server_rules", None) or app_settings.clean_server_options(db.jloads(game["options"], {}))
    return {**data, **slot_rules(data, rules)}


@router.get("/games/{game_id}/spheres")
async def game_spheres(game_id: int, known: str = "", user: sqlite3.Row = Depends(current_user)) -> dict:
    """Every location found so far by its logical sphere (ap_helper.cmd_spheres): for everyone who sees the game, like
    its activity feed, which tells the same finds. `known` is the version the browser already has: while the save is
    the same, only that comes back."""
    get_game(game_id, user)
    version, data = await ROOMS.spheres(game_id)
    if known == version:
        return {"version": version, "unchanged": True}
    return {"version": version, **data}


@router.get("/games/{game_id}/recap")
async def game_recap(game_id: int, user: sqlite3.Row = Depends(current_user)) -> dict:
    """How a game that is over went (recap.py), for everyone who sees it, like its results."""
    get_game(game_id, user)
    result = await recap.recap(game_id)
    if result is None:
        raise HTTPException(404, "No recap: the game is not over, or its server never ran here")
    return result


SPOILER_SHOWN = 200  # items per search; more are narrowed down by searching more precisely


@router.get("/games/{game_id}/spoiler")
async def game_spoiler(game_id: int, q: str = "", player: str = "", user: sqlite3.Row = Depends(admin_user)) -> dict:
    """Where the items lie (ap_helper.cmd_spoiler), for the administrators alone, even of games they play in: the items
    whose name holds every word of `q`, received by `player` if given. Starting inventories and the early spheres
    first, at most SPOILER_SHOWN of them; `total` counts them all. Nothing without a word or a player."""
    get_game(game_id, user)
    _version, data = await ROOMS.spoiler(game_id)
    placements = data["placements"]
    words = q.lower().split()
    matches = [p for p in placements if (not player or p["receiver"] == player)
               and all(word in p["item"].lower() for word in words)] if words or player else []
    matches.sort(key=lambda p: (p["sphere"] is None, p["sphere"] or 0, p["receiver"].lower(), p["item"].lower()))
    return {"players": sorted({p["receiver"] for p in placements}, key=str.lower), "count": len(placements),
            "total": len(matches), "items": matches[:SPOILER_SHOWN]}


# ----------------------------------------------------------------------------------------------------------------------
# text client: the manager connects to the server as the player (textclient.py)
# ----------------------------------------------------------------------------------------------------------------------
def _own_slot(game_id: int, slot: int, user: sqlite3.Row) -> None:
    """Only the player of a slot talks in its name; admins have the console."""
    get_game(game_id, user)
    row = db.query_one("SELECT user_id, type FROM game_slots WHERE game_id = ? AND slot = ?", (game_id, slot))
    if not row or row["type"] != 1 or row["user_id"] != user["id"]:
        raise HTTPException(404, "No such slot")


class ClientPoll(BaseModel):
    after: int = 0


@router.post("/games/{game_id}/slots/{slot}/client")
async def text_client(game_id: int, slot: int, body: ClientPoll, user: sqlite3.Row = Depends(current_user)) -> dict:
    """Keeps the connection open (opening it if needed) and returns the messages after `after`."""
    _own_slot(game_id, slot, user)
    session = TEXT_CLIENTS.session(game_id, slot, user["id"])
    after = body.after if body.after <= session.seq else 0  # a new connection numbers its messages from 1 again
    connected = session.state == "connected"
    return {"state": session.state, "error": session.error, "last": session.seq,
            "messages": [m for m in session.messages if m["seq"] > after],
            "hint_points": session.hint_points if connected else None,
            "hint_cost": session.hint_cost if connected else None}


class ClientSay(BaseModel):
    text: str = Field(max_length=textclient.MAX_MESSAGE_LENGTH * 2)


@router.post("/games/{game_id}/slots/{slot}/client/say")
async def text_client_say(game_id: int, slot: int, body: ClientSay, user: sqlite3.Row = Depends(current_user)) -> dict:
    _own_slot(game_id, slot, user)
    try:
        await TEXT_CLIENTS.say(TEXT_CLIENTS.session(game_id, slot, user["id"]), body.text)
    except textclient.TextClientError as e:
        raise HTTPException(e.status, e.message) from None
    return {"ok": True}


class SlotAction(BaseModel):
    action: str = Field(max_length=20)


# what the player's command is, and the type of the server's message that says it was done
_ACTIONS = {"release": ("!release", "Release"), "collect": ("!collect", "Collect")}


@router.post("/games/{game_id}/slots/{slot}/action")
async def slot_action(game_id: int, slot: int, body: SlotAction, request: Request,
                      user: sqlite3.Row = Depends(current_user)) -> dict:
    """!release or !collect for the player, through their text client connection. The server decides whether its
    rules allow it; its answer comes back."""
    _own_slot(game_id, slot, user)
    if body.action not in _ACTIONS:
        raise HTTPException(400, "Unknown action")
    command, done_type = _ACTIONS[body.action]
    try:
        answer = await TEXT_CLIENTS.command(game_id, slot, user["id"], command, (done_type,))
    except textclient.TextClientError as e:
        raise HTTPException(e.status, e.message) from None
    if answer is None:
        raise HTTPException(504, "The server did not answer in time. The tracker shows in a minute whether it happened.")
    done = answer["type"] == done_type
    audit.note(request, action=body.action, done=done)
    if done:
        await ROOMS.save_soon(game_id)
    return {"done": done, "message": "".join(part["text"] for part in answer["parts"])}


@router.post("/games/{game_id}/slots/{slot}/release-items")
async def release_items(game_id: int, slot: int, request: Request, user: sqlite3.Row = Depends(current_user)) -> dict:
    """Sends out what a player still holds for the others (/release on the server's console), for whoever runs the game:
    for a player at their goal who does not release their items themselves, or may not (release "disabled")."""
    managed_game(game_id, user)
    target = db.query_one("SELECT name FROM game_slots WHERE game_id = ? AND slot = ? AND type = 1", (game_id, slot))
    if target is None:
        raise HTTPException(404, "No such slot")
    try:
        await ROOMS.send_command(game_id, f"/release {target['name']}")
    except RoomError as e:
        raise HTTPException(409, str(e)) from None
    audit.note(request, slot=slot, name=target["name"])
    await ROOMS.save_soon(game_id)
    return {"ok": True}


# what the receiver of a hint can mark it as (NetUtils.HintStatus), as Archipelago's own client offers it
HINT_STATUSES = (10, 20, 30)  # no priority, avoid, priority
HINT_FOUND = 40


class HintStatusChange(BaseModel):
    status: int


@router.put("/games/{game_id}/slots/{slot}/hints/{finder}/{location}")
async def hint_status(game_id: int, slot: int, finder: int, location: int, body: HintStatusChange,
                      user: sqlite3.Row = Depends(current_user)) -> dict:
    """The player marks a hint for one of their items: priority (they need it), no priority, or avoid. The hint is
    the one at `location` in the world of slot `finder` (the tracker's finder_slot and location_id)."""
    _own_slot(game_id, slot, user)
    if body.status not in HINT_STATUSES:
        raise HTTPException(400, "A hint can be marked priority, no priority or avoid")
    try:
        status = await TEXT_CLIENTS.update_hint(game_id, slot, user["id"], finder, location, body.status)
    except textclient.TextClientError as e:
        raise HTTPException(e.status, e.message) from None
    if status == HINT_FOUND:
        raise HTTPException(409, "This item was found already")
    if status != body.status:
        raise HTTPException(409, "The server did not change the hint")
    await ROOMS.save_soon(game_id)  # the tracker reads the save
    return {"status": status}


@router.get("/games/{game_id}/slots/{slot}/client/names")
async def text_client_names(game_id: int, slot: int, user: sqlite3.Row = Depends(current_user)) -> dict:
    """The slot's items and locations, to suggest them after !hint and !hint_location."""
    _own_slot(game_id, slot, user)
    session = TEXT_CLIENTS.sessions.get((game_id, slot, user["id"]))
    return textclient.suggestions(session) if session else {"items": [], "locations": []}


@router.delete("/games/{game_id}/slots/{slot}/client")
async def text_client_close(game_id: int, slot: int, user: sqlite3.Row = Depends(current_user)) -> dict:
    _own_slot(game_id, slot, user)
    await TEXT_CLIENTS.close((game_id, slot, user["id"]))
    return {"ok": True}


@router.post("/games/{game_id}/slots/{slot}/assign")
async def assign_slot(game_id: int, slot: int, body: SlotAssign, request: Request,
                      user: sqlite3.Row = Depends(current_user)) -> dict:
    managed_game(game_id, user)
    target = _get_slot(game_id, slot)
    if target["type"] != 1:
        raise HTTPException(400, "Only player slots can be assigned")
    if body.user_id is not None and not db.query_one("SELECT 1 FROM users WHERE id = ?", (body.user_id,)):
        raise HTTPException(404, "No such user")
    if body.user_id != target["user_id"]:  # what the last player said about the slot is not the new one's
        db.execute(f"UPDATE game_slots SET user_id = ?, {NEW_PLAYER} WHERE game_id = ? AND slot = ?",
                   (body.user_id, time.time(), game_id, slot))
    added = 0
    if body.user_id is not None:
        added = await asyncio.to_thread(gamestore.sync_game_yamls, game_id, slot)
    return {**await _detail(game_id, user, request), "configs_added": added}


@router.post("/games/{game_id}/slots/{slot}/claim")
async def claim_slot(game_id: int, slot: int, request: Request, user: sqlite3.Row = Depends(current_user)) -> dict:
    row = get_game(game_id, user)
    target = _get_slot(game_id, slot)
    if not row["claimable"] or target["type"] != 1:
        raise HTTPException(403, "Slots of this game cannot be claimed")
    with db.connection() as conn:  # one locked transaction: two quick clicks cannot both pass the check
        if row["single_claim"] and conn.execute("SELECT 1 FROM game_slots WHERE game_id = ? AND user_id = ?",
                                                (game_id, user["id"])).fetchone():
            raise HTTPException(409, "You already have a slot in this game. Each player may claim only one.")
        claimed = conn.execute(f"UPDATE game_slots SET user_id = ?, {NEW_PLAYER} "
                               "WHERE game_id = ? AND slot = ? AND user_id IS NULL",
                               (user["id"], time.time(), game_id, slot)).rowcount
    if not claimed:
        raise HTTPException(409, "Somebody else already claimed that slot")
    added = await asyncio.to_thread(gamestore.sync_game_yamls, game_id, slot)
    return {**await _detail(game_id, user, request), "configs_added": added}


@router.post("/games/{game_id}/slots/{slot}/unclaim")
async def unclaim_slot(game_id: int, slot: int, request: Request, user: sqlite3.Row = Depends(current_user)) -> dict:
    """The player leaves their slot: it stays in the game with its progress, for someone else to take. A game for its
    players only is left with the last slot there, so then only {"left": true} comes back."""
    game = get_game(game_id, user)
    target = _get_slot(game_id, slot)
    if target["user_id"] != user["id"]:
        raise HTTPException(403, "That slot is not yours")
    db.execute(f"UPDATE game_slots SET user_id = NULL, {NEW_PLAYER} WHERE game_id = ? AND slot = ?",
               (None, game_id, slot))
    if not can_see(game, user):
        return {"left": True}
    return await _detail(game_id, user, request)


# ----------------------------------------------------------------------------------------------------------------------
# handing a slot over: its player offers it to someone (or to whoever takes it), who takes it over with its progress
# ----------------------------------------------------------------------------------------------------------------------
class SlotHandover(BaseModel):
    to: str | None = Field(default=None, max_length=100)  # a username; None: whoever takes it
    note: str = Field(default="", max_length=1000)


@router.put("/games/{game_id}/slots/{slot}/handover")
async def set_handover(game_id: int, slot: int, body: SlotHandover, request: Request,
                       user: sqlite3.Row = Depends(current_user)) -> dict:
    """The player of a slot (or an admin) offers it to another user, or to whoever takes it. The slot stays theirs
    until someone takes it over (accept_handover)."""
    game = get_game(game_id, user)
    target = _get_slot(game_id, slot)
    if target["type"] != 1:
        raise HTTPException(400, "Only player slots can be handed over")
    if target["user_id"] is None:
        raise HTTPException(400, "Nobody plays this slot yet")
    if not (manages(game, user) or target["user_id"] == user["id"]):
        raise HTTPException(403, "Only the player of this slot can hand it over")
    note = "".join(ch for ch in " ".join(body.note.split()) if ch.isprintable())
    if len(note) > STATUS_NOTE_LENGTH:
        raise HTTPException(400, f"Keep the note to {STATUS_NOTE_LENGTH} characters")
    to = None
    if body.to and body.to.strip():
        to = db.query_one("SELECT id, username FROM users WHERE username = ? AND disabled = 0",
                          (normal_username(body.to),))
        if not to:
            raise HTTPException(404, "There is no user of that name")
        if to["id"] == target["user_id"]:
            raise HTTPException(400, "That user already plays this slot")
        if game["single_claim"] and is_participant(game_id, to["id"]):
            raise HTTPException(409, "That user already has a slot in this game, and each player may have only one")
    db.execute("UPDATE game_slots SET handover_at = ?, handover_to = ?, handover_note = ? WHERE game_id = ? AND slot = ?",
               (time.time(), to["id"] if to else None, note or None, game_id, slot))
    owner = db.query_one("SELECT username FROM users WHERE id = ?", (target["user_id"],))["username"]
    activity.add(game_id, {"kind": "handover", "player": target["name"], "from": owner,
                           **({"to": to["username"]} if to else {}), **({"note": note} if note else {})})
    if to:
        audit.note(request, to=to["username"])
    _announce_handover(game, target, owner, to, note)
    return await _detail(game_id, user, request)


def _announce_handover(game: sqlite3.Row, slot: sqlite3.Row, owner: str, to: sqlite3.Row | None, note: str) -> None:
    fields = [(notify.tr("Note"), notify.md(note))] if note else []
    if to:
        title = notify.tr("{owner} hands {player} over to {user}", owner=owner, player=slot["name"], user=to["username"])
        text = notify.tr("In {game}: {user} can take over the slot ({world}) on its page, with everything found so far.",
                         game=notify.md(game["name"]), user=notify.md(to["username"]), world=notify.md(slot["game"]))
        ping_users: set[int] | None = {to["id"]}
    else:
        title = notify.tr("{player} needs a new player", player=slot["name"])
        text = notify.tr("In {game}, {owner} hands over their slot ({world}). Whoever takes it continues where they "
                         "left off.", game=notify.md(game["name"]), owner=notify.md(owner), world=notify.md(slot["game"]))
        # everyone who can see the game can take it
        ping_users = None if game["visibility"] == "all" else {
            r["user_id"] for r in db.query("SELECT user_id FROM game_slots WHERE game_id = ? AND user_id IS NOT NULL",
                                           (game["id"],))} - {slot["user_id"]}
    notify.emit("slot_handover", title, text, url=notify.link(f"/games/{game['id']}"), fields=fields, color="info",
                ping="slot_handover", ping_users=ping_users, game_id=game["id"])
    if to:
        push.send("slot_handover", {to["id"]},
                  lambda language: notify.tr("{owner} hands {player} over to you", language=language, owner=owner,
                                             player=slot["name"]),
                  lambda language: notify.tr("In {game}: take over the slot ({world}) on its page, with everything "
                                             "found so far.", language=language, game=game["name"], world=slot["game"]),
                  path=f"/games/{game['id']}")
    else:
        users = ping_users if ping_users is not None else {r["id"] for r in db.query("SELECT id FROM users")}
        push.send("slot_handover", users - {slot["user_id"]},
                  lambda language: notify.tr("{player} needs a new player", language=language, player=slot["name"]),
                  lambda language: notify.tr("In {game}, {owner} hands over their slot ({world}). Whoever takes it "
                                             "continues where they left off.", language=language, game=game["name"],
                                             owner=owner, world=slot["game"]),
                  path=f"/games/{game['id']}")


@router.delete("/games/{game_id}/slots/{slot}/handover")
async def cancel_handover(game_id: int, slot: int, request: Request, user: sqlite3.Row = Depends(current_user)) -> dict:
    """The player takes their offer back, or the user it was offered to says no."""
    game = get_game(game_id, user)
    target = _get_slot(game_id, slot)
    if not (manages(game, user) or user["id"] in (target["user_id"], target["handover_to"])):
        raise HTTPException(403, "That slot is not yours")
    db.execute("UPDATE game_slots SET handover_at = NULL, handover_to = NULL, handover_note = NULL "
               "WHERE game_id = ? AND slot = ?", (game_id, slot))
    if target["handover_to"] == user["id"] and not manages(game, user) and not is_participant(game_id, user["id"]):
        # whoever said no may no longer see the game
        return {"declined": True}
    return await _detail(game_id, user, request)


@router.post("/games/{game_id}/slots/{slot}/handover/accept")
async def accept_handover(game_id: int, slot: int, request: Request, user: sqlite3.Row = Depends(current_user)) -> dict:
    """Takes over a slot offered to this user (or to whoever takes it): its files, its YAML and its progress."""
    game = get_game(game_id, user)
    with db.connection() as conn:  # one locked transaction: two people cannot both take the same offer
        target = conn.execute("SELECT * FROM game_slots WHERE game_id = ? AND slot = ?", (game_id, slot)).fetchone()
        if not target:
            raise HTTPException(404, "No such slot")
        if target["handover_at"] is None or target["user_id"] is None:
            raise HTTPException(409, "This slot is no longer being handed over")
        if target["handover_to"] is not None and target["handover_to"] != user["id"]:
            raise HTTPException(403, "This slot is offered to somebody else")
        if target["user_id"] == user["id"]:
            raise HTTPException(400, "This slot is already yours")
        if game["single_claim"] and conn.execute("SELECT 1 FROM game_slots WHERE game_id = ? AND user_id = ?",
                                                 (game_id, user["id"])).fetchone():
            raise HTTPException(409, "You already have a slot in this game. Each player may have only one.")
        conn.execute(f"UPDATE game_slots SET user_id = ?, {NEW_PLAYER} WHERE game_id = ? AND slot = ?",
                     (user["id"], time.time(), game_id, slot))
        previous = conn.execute("SELECT username FROM users WHERE id = ?", (target["user_id"],)).fetchone()
    previous_name = previous["username"] if previous else None
    # the text client spoke in the last player's name
    await TEXT_CLIENTS.close((game_id, slot, target["user_id"]))
    added = await asyncio.to_thread(gamestore.sync_game_yamls, game_id, slot)
    activity.add(game_id, {"kind": "handover_done", "player": target["name"], "to": user["username"],
                           **({"from": previous_name} if previous_name else {})})
    if previous_name:
        audit.note(request, previous=previous_name)
    notify.emit("slot_handover", notify.tr("{user} takes over {player}", user=user["username"], player=target["name"]),
                notify.tr("In {game}, from {owner}.", game=notify.md(game["name"]), owner=notify.md(previous_name or "?")),
                url=notify.link(f"/games/{game_id}"), color="success", game_id=game_id)
    return {**await _detail(game_id, user, request), "configs_added": added}


# ----------------------------------------------------------------------------------------------------------------------
# files
# ----------------------------------------------------------------------------------------------------------------------
def _get_file(game_id: int, file_id: int) -> sqlite3.Row:
    row = db.query_one("SELECT * FROM game_files WHERE id = ? AND game_id = ?", (file_id, game_id))
    if not row:
        raise HTTPException(404, "No such file")
    return row


@router.get("/games/{game_id}/files/{file_id}")
def download_file(game_id: int, file_id: int, user: sqlite3.Row = Depends(current_user)) -> FileResponse:
    game = get_game(game_id, user)
    f = _get_file(game_id, file_id)
    if not file_visible(f, game, user):
        raise HTTPException(404, "No such file")
    path = gamepaths.files_dir(game_id) / f["filename"]
    if not path.is_file():
        raise HTTPException(410, "The file is missing from disk")
    return FileResponse(path, filename=f["filename"], media_type="application/octet-stream")


@router.get("/games/{game_id}/my-files.zip")
def download_my_files(game_id: int, background: BackgroundTasks,
                      user: sqlite3.Row = Depends(current_user)) -> FileResponse:
    game = get_game(game_id, user)
    rows = db.query("SELECT f.* FROM game_files f JOIN game_slots s ON s.game_id = f.game_id AND s.slot = f.slot "
                    "WHERE f.game_id = ? AND f.kind = 'patch' AND s.user_id = ?", (game_id, user["id"]))
    rows = [r for r in rows if (gamepaths.files_dir(game_id) / r["filename"]).is_file()]
    if not rows:
        raise HTTPException(404, "You have no files in this game")
    fd, name = tempfile.mkstemp(suffix=".zip", dir=CONFIG.tmp_dir)
    os.close(fd)  # ZipFile opens it again by name; an open descriptor would keep the file's space until restart
    tmp = Path(name)
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_STORED) as zf:
        for r in rows:
            zf.write(gamepaths.files_dir(game_id) / r["filename"], arcname=r["filename"])
    background.add_task(tmp.unlink, missing_ok=True)
    return FileResponse(tmp, media_type="application/zip", filename=f"{game['name']} - my files.zip".replace("/", "_"))


@router.get("/games/{game_id}/multidata")
def download_multidata(game_id: int, user: sqlite3.Row = Depends(current_user)) -> FileResponse:
    game = managed_game(game_id, user)
    path = gamepaths.multidata_path(game_id)
    if not path.is_file():
        raise HTTPException(410, "The file is missing from disk")
    return FileResponse(path, filename=f"AP_{game['seed_name'] or game_id}.archipelago",
                        media_type="application/octet-stream")


@router.post("/games/{game_id}/files")
async def upload_file(game_id: int, request: Request, file: UploadFile = File(...), slot: int | None = Form(None),
                      public: bool = Form(False), user: sqlite3.Row = Depends(current_user)) -> dict:
    managed_game(game_id, user)
    if slot is not None:
        _get_slot(game_id, slot)
    tmp = CONFIG.tmp_dir / f"upload-{db.now():.6f}-{user['id']}.bin"
    size = 0
    try:
        with open(tmp, "wb") as out:
            while chunk := await file.read(1 << 20):
                size += len(chunk)
                if size > CONFIG.max_upload_bytes:
                    raise HTTPException(413, "File is too large")
                out.write(chunk)
        try:
            gamestore.add_file(game_id, file.filename or "file", tmp, slot=slot, public=public)
        except sqlite3.IntegrityError:
            raise HTTPException(409, "A file with that name already exists") from None
    finally:
        tmp.unlink(missing_ok=True)
    return await _detail(game_id, user, request)


class FilePatch(BaseModel):
    slot: int | None = None
    public: bool | None = None


@router.patch("/games/{game_id}/files/{file_id}")
async def patch_file(game_id: int, file_id: int, body: FilePatch, request: Request,
                     user: sqlite3.Row = Depends(current_user)) -> dict:
    managed_game(game_id, user)
    _get_file(game_id, file_id)
    if "slot" in body.model_fields_set:
        if body.slot is not None:
            _get_slot(game_id, body.slot)
        db.execute("UPDATE game_files SET slot = ? WHERE id = ?", (body.slot, file_id))
    if body.public is not None:
        db.execute("UPDATE game_files SET public = ? WHERE id = ?", (int(body.public), file_id))
    return await _detail(game_id, user, request)


@router.delete("/games/{game_id}/files/{file_id}")
async def delete_file(game_id: int, file_id: int, request: Request, user: sqlite3.Row = Depends(current_user)) -> dict:
    managed_game(game_id, user)
    f = _get_file(game_id, file_id)
    db.execute("DELETE FROM game_files WHERE id = ?", (file_id,))
    (gamepaths.files_dir(game_id) / f["filename"]).unlink(missing_ok=True)
    return await _detail(game_id, user, request)


# ----------------------------------------------------------------------------------------------------------------------
# spectators: a game's link shows it without signing in (spectate.py, watch.html)
# ----------------------------------------------------------------------------------------------------------------------
def _watched(token: str) -> sqlite3.Row:
    game = spectate.game_for(token)
    if game is None:
        raise HTTPException(404, "This link does not show a game (any more)")
    return game


@router.get("/watch/{token}")
async def watch_game(token: str) -> dict:
    """How far every player got, for spectators: no address, password, user names or files."""
    game = _watched(token)
    state = ROOMS.status(game["id"])["state"]
    if state == "stopped" and ROOMS.is_asleep(game):
        state = "sleeping"
    running = state in ("starting", "running")
    progress = await ROOMS.progress(game["id"])
    players = []
    for s in db.query("SELECT * FROM game_slots WHERE game_id = ? AND type = 1 ORDER BY slot", (game["id"],)):
        p = progress.get(s["slot"], {})
        players.append({"slot": s["slot"], "name": s["name"], "game": s["game"], "checked": p.get("checked", 0),
                        "total": s["locations"], "goal_at": history.goal_time(s),
                        "released_at": s["released_at"] if s["goal_at"] is None else None,
                        "status": status_label(p.get("status", 0), running, s["released_at"] is not None),
                        # what the player says (stuck, on a break, ...), without their note
                        "player_status": s["player_status"] if not slot_done(s) else None})
    series = history.series(game["id"])
    for slot in series["slots"]:
        slot.pop("owner", None)
    return {"name": game["name"], "state": state, "race_mode": bool(game["race_mode"]),
            "start": {"at": game["start_at"], "stage": game["start_stage"] or "planned",
                      "countdown": bool(game["start_countdown"])} if game["start_at"] else None,
            "finished_at": game["finished_at"], "activity": bool(game["spectate_activity"]),
            "players": players, "history": series, "now": time.time()}


@router.get("/watch/{token}/activity")
async def watch_activity(token: str, after: int = 0) -> dict:
    """What happens in the multiworld, if the game shows it to spectators: items, hints, joins and goals."""
    game = _watched(token)
    if not game["spectate_activity"]:
        raise HTTPException(404, "This game does not show its activity to spectators")
    return await with_item_classes(game["id"], spectate.feed(game["id"], after))
