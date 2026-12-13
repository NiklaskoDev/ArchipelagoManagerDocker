"""Browser notifications (notify/push.py): the browsers a player turned them on in, and what they want to hear about.

Under /api/auth/, so API tokens cannot change them (main._token_refusal): which devices get a player's messages is up
to the player, in their browser.
"""
from __future__ import annotations

import sqlite3
import time

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from ..core import db
from ..core.security import current_user
from ..notify import push, tr

router = APIRouter(prefix="/api/auth/push")

MAX_DEVICES = 20


def _state(user_id: int) -> dict:
    devices = db.query("SELECT id, endpoint, device, created_at, last_sent_at, last_error FROM push_subscriptions "
                       "WHERE user_id = ? ORDER BY created_at, id", (user_id,))
    on = push.wanted(user_id)
    return {"key": push.public_key(), "kinds": list(push.KINDS), "on": [kind for kind in push.KINDS if kind in on],
            "devices": [dict(row) for row in devices]}


@router.get("")
def push_state(user: sqlite3.Row = Depends(current_user)) -> dict:
    """The server's key for subscribing, what the user wants to hear about, and the devices that get it."""
    return _state(user["id"])


class Keys(BaseModel):
    p256dh: str = Field(max_length=200)
    auth: str = Field(max_length=100)


class Subscription(BaseModel):
    endpoint: str = Field(max_length=2048)
    keys: Keys
    language: str = Field(default="", max_length=10)  # empty: as before
    replaces: str = Field(default="", max_length=2048)  # the subscription the browser renewed by itself (sw.js)


@router.put("/devices")
def subscribe(body: Subscription, request: Request, user: sqlite3.Row = Depends(current_user)) -> dict:
    """Notifications for this browser: its push subscription, and the language of its web UI for the messages. A
    browser has one subscription; another user signing in there and turning them on takes it over."""
    if not push.allowed_endpoint(body.endpoint):
        raise HTTPException(400, "This push service is not one the server sends to")
    try:
        push.check_keys(body.keys.p256dh, body.keys.auth)
    except ValueError:
        raise HTTPException(400, "The subscription's keys are not valid") from None
    known = db.query_one("SELECT user_id, language FROM push_subscriptions WHERE endpoint = ?", (body.endpoint,))
    known = known if known and known["user_id"] == user["id"] else None
    old = db.query_one("SELECT language FROM push_subscriptions WHERE endpoint = ? AND user_id = ?",
                       (body.replaces, user["id"])) if body.replaces and body.replaces != body.endpoint else None
    if not (known or old) and db.query_one(
            "SELECT COUNT(*) AS n FROM push_subscriptions WHERE user_id = ?", (user["id"],))["n"] >= MAX_DEVICES:
        raise HTTPException(409, f"Notifications are on in {MAX_DEVICES} browsers already. Turn them off in one first.")
    language = body.language if body.language in push.LANGUAGES else (known or old or {"language": "en"})["language"]
    db.execute("INSERT INTO push_subscriptions(user_id, endpoint, p256dh, auth, language, device, created_at) "
               "VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(endpoint) DO UPDATE SET "
               "created_at = CASE WHEN user_id = excluded.user_id THEN created_at ELSE excluded.created_at END, "
               "user_id = excluded.user_id, p256dh = excluded.p256dh, auth = excluded.auth, "
               "language = excluded.language, device = excluded.device, last_error = NULL",
               (user["id"], body.endpoint, body.keys.p256dh, body.keys.auth, language,
                push.device_name(request.headers.get("user-agent", "")), time.time()))
    if old:
        db.execute("DELETE FROM push_subscriptions WHERE endpoint = ? AND user_id = ?", (body.replaces, user["id"]))
    return _state(user["id"])


class Endpoint(BaseModel):
    endpoint: str = Field(max_length=2048)


@router.post("/forget")
def forget_browser(body: Endpoint, user: sqlite3.Row = Depends(current_user)) -> dict:
    """No more notifications for this browser (turned off, or signing out). Nothing happens for an unknown one."""
    db.execute("DELETE FROM push_subscriptions WHERE endpoint = ? AND user_id = ?", (body.endpoint, user["id"]))
    return _state(user["id"])


@router.delete("/devices/{device_id}")
def forget_device(device_id: int, user: sqlite3.Row = Depends(current_user)) -> dict:
    """No more notifications for one of the user's devices, from another one."""
    if not db.query_one("SELECT 1 FROM push_subscriptions WHERE id = ? AND user_id = ?", (device_id, user["id"])):
        raise HTTPException(404, "No such device")
    db.execute("DELETE FROM push_subscriptions WHERE id = ? AND user_id = ?", (device_id, user["id"]))
    return _state(user["id"])


class Kinds(BaseModel):
    on: list[str] = Field(max_length=len(push.KINDS))


@router.put("/kinds")
def choose_kinds(body: Kinds, user: sqlite3.Row = Depends(current_user)) -> dict:
    """What the user wants to hear about, on all their devices."""
    if any(kind not in push.KINDS for kind in body.on):
        raise HTTPException(400, "Unknown kind of notification")
    off = [kind for kind in push.KINDS if kind not in body.on]
    db.execute("UPDATE users SET push_off = ? WHERE id = ?", (db.jdumps(off), user["id"]))
    return _state(user["id"])


@router.post("/test")
async def send_test(user: sqlite3.Row = Depends(current_user)) -> dict:
    """A notification on each of the user's devices right away, and how each one went."""
    results = []
    for row in push.subscriptions({user["id"]}, None):
        language = row["language"] if row["language"] in push.LANGUAGES else "en"
        data = push.payload(tr("Notifications work", language=language),
                            tr("This is how news about your games will reach this device.", language=language), "/", "test")
        results.append({"id": row["id"], "error": await push.deliver(push.message(row, data, "test"))})
    if not results:
        raise HTTPException(409, "Turn notifications on in a browser first")
    return {**_state(user["id"]), "results": results}
