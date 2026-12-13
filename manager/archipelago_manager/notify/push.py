"""Browser notifications (Web Push): a message on the devices where a player turned them on, also with the page closed.

A browser that allows notifications hands the web UI a push subscription: an address at its push service (Google's,
Mozilla's, Apple's or Microsoft's) and the keys to encrypt messages for it with (RFC 8291). The manager signs what it
sends with a key pair of its own (VAPID, RFC 8292), made the first time it is needed and kept in the database, so the
push service knows the messages come from the server the browser subscribed with.

Players choose what they hear about (KINDS); each message is written in the language of the web UI on that device.
Messages go through a queue and one background task, as the Discord ones do (notify/__init__.py), so an unreachable
push service never holds up the code that reported the event.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Collection
from dataclasses import dataclass, field

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .. import __version__
from ..core import db, settings as app_settings
from ..core.config import CONFIG
from . import tr

log = logging.getLogger(__name__)

# What a player can be told about, in the order the web UI lists them
KINDS = ("item_received", "hint_found", "player_stuck", "player_inactive", "slot_handover", "game_ready", "game_online",
         "signup_open", "signup_closing")
LANGUAGES = ("en", "de", "fr", "nl")
MAX_ATTEMPTS = 3
RECORD_SIZE = 4096  # one record holds the whole message: push services take at most 4096 bytes
TTL = 24 * 3600  # a device that is off for longer does not get the message any more
USER_AGENT = f"ArchipelagoManager/{__version__} (+https://github.com/NiklaskoDev/ArchipelagoManagerDocker)"
PROJECT_URL = "https://github.com/NiklaskoDev/ArchipelagoManagerDocker"

# A text of a message in the language of the device it goes to: language -> text
Text = Callable[[str], str]


# ----------------------------------------------------------------------------------------------------------------------
# the server's key (VAPID) and the encryption for one device (RFC 8291)
# ----------------------------------------------------------------------------------------------------------------------
_key_lock = threading.Lock()
_key: ec.EllipticCurvePrivateKey | None = None
_tokens: dict[str, tuple[str, int]] = {}  # push service -> (signed token, when it expires)


def b64encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def b64decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _private_key() -> ec.EllipticCurvePrivateKey:
    global _key
    with _key_lock:
        if _key is None:
            if not app_settings.get_state("push_key"):
                pem = ec.generate_private_key(ec.SECP256R1()).private_bytes(
                    serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
                # Only the first one counts: subscriptions are tied to the key they were made with
                db.execute("INSERT OR IGNORE INTO settings(key, value) VALUES ('state:push_key', ?)",
                           (db.jdumps(pem.decode()),))
            _key = serialization.load_pem_private_key(app_settings.get_state("push_key").encode(), None)
        return _key


def forget_key() -> None:
    """After a restored backup may have brought another key along."""
    global _key
    with _key_lock:
        _key = None
        _tokens.clear()


def public_key() -> str:
    """The server's public key as browsers take it (applicationServerKey)."""
    return b64encode(_private_key().public_key().public_bytes(serialization.Encoding.X962,
                                                              serialization.PublicFormat.UncompressedPoint))


def _subject() -> str:
    """Whom the push service can contact about these messages: the web UI's address, or else this project's."""
    site = (app_settings.get_setting("site_url") or "").strip()
    return site if site.startswith("https://") else PROJECT_URL


def authorization(endpoint: str) -> str:
    """The VAPID header for a message to this address: a token signed with the server's key, valid for 12 hours (a
    new one is made when less than one is left)."""
    parts = urllib.parse.urlsplit(endpoint)
    audience = f"{parts.scheme}://{parts.netloc}"
    now = int(time.time())
    cached = _tokens.get(audience)
    if not cached or cached[1] - now < 3600:
        expires = now + 12 * 3600
        header = b64encode(json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode())
        claims = b64encode(json.dumps({"aud": audience, "exp": expires, "sub": _subject()},
                                      separators=(",", ":")).encode())
        r, s = decode_dss_signature(_private_key().sign(f"{header}.{claims}".encode(), ec.ECDSA(hashes.SHA256())))
        cached = _tokens[audience] = (f"{header}.{claims}.{b64encode(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}",
                                      expires)
    return f"vapid t={cached[0]}, k={public_key()}"


def _hkdf(salt: bytes, secret: bytes, info: bytes, length: int) -> bytes:
    """HKDF with SHA-256 (RFC 5869), for one block of output."""
    prk = hmac.new(salt, secret, hashlib.sha256).digest()
    return hmac.new(prk, info + b"\x01", hashlib.sha256).digest()[:length]


def check_keys(p256dh: str, auth: str) -> None:
    """Raises ValueError unless these are a device's public key (a point on P-256) and its 16-byte secret."""
    point, secret = b64decode(p256dh), b64decode(auth)  # binascii.Error is a ValueError
    if len(secret) != 16:
        raise ValueError
    ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), point)  # ValueError for anything else


def encrypt(p256dh: str, auth: str, plaintext: bytes, *, salt: bytes | None = None,
            sender: ec.EllipticCurvePrivateKey | None = None) -> bytes:
    """A message for one device, encrypted as RFC 8291 asks (aes128gcm, one record). `salt` and `sender` are new for
    every message; tests pass their own."""
    device_key = b64decode(p256dh)
    receiver = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), device_key)
    sender = sender or ec.generate_private_key(ec.SECP256R1())
    sender_key = sender.public_key().public_bytes(serialization.Encoding.X962,
                                                  serialization.PublicFormat.UncompressedPoint)
    salt = salt or os.urandom(16)
    secret = _hkdf(b64decode(auth), sender.exchange(ec.ECDH(), receiver),
                   b"WebPush: info\x00" + device_key + sender_key, 32)
    content_key = _hkdf(salt, secret, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = _hkdf(salt, secret, b"Content-Encoding: nonce\x00", 12)
    record = plaintext + b"\x02"  # the last (and only) record
    header = salt + RECORD_SIZE.to_bytes(4, "big") + bytes([len(sender_key)]) + sender_key
    if len(header) + len(record) + 16 > RECORD_SIZE:  # payload() keeps messages well below this
        raise ValueError
    return header + AESGCM(content_key).encrypt(nonce, record, None)


# ----------------------------------------------------------------------------------------------------------------------
# subscriptions
# ----------------------------------------------------------------------------------------------------------------------
def allowed_endpoint(endpoint: str) -> bool:
    """Whether the server may post to this address: one of a known push service (CONFIG.push_services), so a
    subscription cannot make it send requests anywhere else, such as to other machines on its network."""
    try:
        parts = urllib.parse.urlsplit(endpoint)
        host = (parts.hostname or "").lower()
        parts.port  # noqa: B018 - raises ValueError for a port that is not one
    except ValueError:
        return False
    if not host or parts.username or parts.password or len(endpoint) > 2048:
        return False
    for entry in CONFIG.push_services:
        if "://" in entry:
            scheme, _, allowed = entry.partition("://")
            if parts.scheme == scheme and host == allowed:
                return True
        elif parts.scheme == "https" and (host == entry or host.endswith("." + entry)):
            return True
    return False


def device_name(user_agent: str) -> str:
    """"Firefox · Windows" and the like, so a player can tell their devices apart."""
    ua = user_agent or ""
    browser = next((name for token, name in (("Edg/", "Edge"), ("OPR/", "Opera"), ("SamsungBrowser/", "Samsung Internet"),
                                             ("Firefox/", "Firefox"), ("FxiOS/", "Firefox"), ("CriOS/", "Chrome"),
                                             ("Chrome/", "Chrome"), ("Safari/", "Safari")) if token in ua), "")
    system = next((name for token, name in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"),
                                            ("Windows", "Windows"), ("Mac OS X", "macOS"), ("CrOS", "ChromeOS"),
                                            ("Linux", "Linux")) if token in ua), "")
    return " · ".join(part for part in (browser, system) if part)


def wanted(user_id: int) -> set[str]:
    row = db.query_one("SELECT push_off FROM users WHERE id = ?", (user_id,))
    off = set(db.jloads(row["push_off"], [])) if row else set(KINDS)
    return {kind for kind in KINDS if kind not in off}


def anyone() -> bool:
    """Whether any device gets browser notifications, to skip work for messages nobody would get."""
    return STATE.loop is not None and db.query_one("SELECT 1 FROM push_subscriptions LIMIT 1") is not None


# ----------------------------------------------------------------------------------------------------------------------
# sending
# ----------------------------------------------------------------------------------------------------------------------
@dataclass
class _State:
    loop: asyncio.AbstractEventLoop | None = None
    queue: asyncio.Queue | None = None
    worker: asyncio.Task | None = None
    sent: int = 0
    sending: bool = False


STATE = _State()


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    """A push service answers itself; a redirect could lead the request anywhere (see allowed_endpoint)."""

    def redirect_request(self, *args, **kwargs):
        return None


_OPENER = urllib.request.build_opener(_NoRedirects)


def _post(endpoint: str, body: bytes, headers: dict[str, str]) -> tuple[int, str, float | None]:
    """Posts one message; returns the push service's status, what it said, and how long to wait before trying again."""
    request = urllib.request.Request(endpoint, data=body, method="POST", headers={
        "Content-Type": "application/octet-stream", "Content-Encoding": "aes128gcm", "User-Agent": USER_AGENT,
        **headers})
    try:
        with _OPENER.open(request, timeout=15) as response:
            response.read(16 * 1024)
            return response.status, "", None
    except urllib.error.HTTPError as e:
        said = e.read(16 * 1024).decode(errors="replace").strip()[:300]
        try:
            wait = float(e.headers.get("Retry-After") or 0) or None
        except ValueError:
            wait = None
        return e.code, said or str(e.reason), wait
    except (urllib.error.URLError, OSError) as e:
        return 0, f"Could not reach the push service: {getattr(e, 'reason', e)}", None


@dataclass
class Message:
    subscription: int
    endpoint: str
    p256dh: str
    auth: str
    payload: bytes
    urgency: str = "normal"
    topic: str | None = None


async def deliver(message: Message) -> str | None:
    """Sends one message, trying again while the push service is busy. Returns None once it was accepted, or why not.
    A subscription the push service no longer knows is deleted."""
    error = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            body = encrypt(message.p256dh, message.auth, message.payload)
            headers = {"TTL": str(TTL), "Urgency": message.urgency, "Authorization": authorization(message.endpoint)}
        except ValueError:
            error = "The message could not be encrypted for this browser"
            break
        if message.topic:
            headers["Topic"] = message.topic
        status, said, wait = await asyncio.to_thread(_post, message.endpoint, body, headers)
        if 200 <= status < 300:
            STATE.sent += 1
            db.execute("UPDATE push_subscriptions SET last_sent_at = ?, last_error = NULL WHERE id = ?",
                       (time.time(), message.subscription))
            return None
        if status in (404, 410):  # unsubscribed in the browser, or expired
            db.execute("DELETE FROM push_subscriptions WHERE id = ?", (message.subscription,))
            return "This browser no longer takes notifications from this server; turn them on there again."
        error = f"The push service answered {status}: {said}" if status else said
        if status and status < 500 and status != 429:
            break
        if attempt < MAX_ATTEMPTS:
            await asyncio.sleep(min(wait or 2 ** attempt, 60))
    db.execute("UPDATE push_subscriptions SET last_error = ? WHERE id = ?", (error, message.subscription))
    log.warning("Browser notification not sent: %s", error)
    return error


async def _work() -> None:
    assert STATE.queue is not None
    while True:
        message = await STATE.queue.get()
        STATE.sending = True
        try:
            await deliver(message)
        except Exception:  # noqa: BLE001 - a broken message must not stop the ones after it
            log.exception("Sending a browser notification failed")
        finally:
            STATE.sending = False


def start() -> None:
    STATE.loop = asyncio.get_running_loop()
    STATE.queue = asyncio.Queue()
    STATE.worker = asyncio.create_task(_work())


def stop() -> None:
    if STATE.worker:
        STATE.worker.cancel()
    STATE.loop = STATE.queue = STATE.worker = None
    for pending in _UNSEEN.values():
        if pending.timer:
            pending.timer.cancel()
    _UNSEEN.clear()
    _PLAYING.clear()


def queued() -> int:
    return (STATE.queue.qsize() if STATE.queue else 0) + STATE.sending


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit - 1] + "…"


def payload(title: str, body: str, path: str, tag: str | None = None) -> bytes:
    """What the service worker (static/sw.js) shows: a title, a line or two, the page a click opens, and a tag under
    which a newer message replaces an older one."""
    data = {"title": _clip(title, 120), "body": _clip(body, 600), "url": f"/#{path}"}
    if tag:
        data["tag"] = tag
    return json.dumps(data, ensure_ascii=False).encode()


def message(row, data: bytes, tag: str | None = None, urgency: str = "normal") -> Message:
    """A message for one device (a row of push_subscriptions). The tag doubles as its topic at the push service, where
    a newer message with it replaces one not delivered yet."""
    return Message(row["id"], row["endpoint"], row["p256dh"], row["auth"], data, urgency,
                   topic=b64encode(hashlib.sha256(tag.encode()).digest()[:24]) if tag else None)


def subscriptions(users: Collection[int] | None, kind: str | None) -> list:
    """The devices of these users (of everyone, if None) whose owner wants this kind of message."""
    rows = db.query("SELECT p.id, p.user_id, p.endpoint, p.p256dh, p.auth, p.language, u.push_off "
                    "FROM push_subscriptions p JOIN users u ON u.id = p.user_id WHERE u.disabled = 0 ORDER BY p.id")
    return [r for r in rows if (users is None or r["user_id"] in users)
            and (kind is None or kind not in db.jloads(r["push_off"], []))]


def send(kind: str, users: Collection[int] | None, title: Text, body: Text, *, path: str, tag: str | None = None,
         urgency: str = "normal") -> int:
    """Queues a message for every device of these users (of everyone, if None) who want this kind (KINDS). `title`
    and `body` give the text in a language. Safe to call from any thread. Returns how many devices it goes to."""
    assert kind in KINDS, kind
    if STATE.loop is None:
        return 0
    rows = subscriptions(users, kind)
    texts: dict[str, bytes] = {}
    for row in rows:
        language = row["language"] if row["language"] in LANGUAGES else "en"
        if language not in texts:
            texts[language] = payload(title(language), body(language), path, tag)
        STATE.loop.call_soon_threadsafe(STATE.queue.put_nowait, message(row, texts[language], tag, urgency))
    return len(rows)


# ----------------------------------------------------------------------------------------------------------------------
# the items a player gets while not playing
# ----------------------------------------------------------------------------------------------------------------------
@dataclass
class _Unseen:
    items: list[tuple[str, str]] = field(default_factory=list)  # (item, who found it), the latest last
    timer: asyncio.TimerHandle | None = None
    last_sent: float = 0.0


_UNSEEN: dict[tuple[int, str], _Unseen] = {}  # (game, slot name) -> what came since they last played
_PLAYING: dict[tuple[int, str], int] = {}  # (game, slot name) -> game clients connected as that slot
LISTED_ITEMS = 4


def _slot_name(game_id: int, shown: str) -> str | None:
    """The slot a name from the server's log means: the slot's own name, or "Alias (Name)" for one with an alias."""
    names = {r["name"] for r in db.query("SELECT name FROM game_slots WHERE game_id = ? AND type = 1", (game_id,))}
    if shown in names:
        return shown
    if shown.endswith(")") and " (" in shown:
        inner = shown[shown.index(" (") + 2:-1]
        while inner not in names and " (" in inner:  # an alias may itself hold " ("
            inner = inner[inner.index(" (") + 2:]
        return inner if inner in names else None
    return None


def note_activity(game_id: int, entry: dict, line: str) -> None:
    """Follows the server's log (rooms._pump): who plays now (game clients, not text clients or trackers), and the
    items found for players who do not. Those are told after a while, in one message per slot."""
    kind = entry.get("kind")
    if kind in ("join", "part"):
        name = _slot_name(game_id, entry.get("player", ""))
        if name is None:
            return
        rest = line.split(f"{entry['player']} (Team #", 1)[-1].split(") ", 1)[-1]
        if kind == "join" and rest.startswith("playing "):
            _PLAYING[game_id, name] = _PLAYING.get((game_id, name), 0) + 1
            pending = _UNSEEN.pop((game_id, name), None)  # they see their items in the game now
            if pending and pending.timer:
                pending.timer.cancel()
        elif kind == "part" and rest.startswith("has left the game"):
            _PLAYING[game_id, name] = max(0, _PLAYING.get((game_id, name), 0) - 1)
        return
    if kind != "item" or entry.get("finder") == entry.get("receiver") or STATE.loop is None:
        return
    receiver = entry.get("receiver", "")
    if _PLAYING.get((game_id, receiver)):
        return
    pending = _UNSEEN.setdefault((game_id, receiver), _Unseen())
    pending.items.append((entry.get("item", ""), entry.get("finder", "")))
    del pending.items[:-200]
    if pending.timer is None:
        delay = max(CONFIG.push_item_seconds, pending.last_sent + 10 * CONFIG.push_item_seconds - time.time())
        pending.timer = STATE.loop.call_later(delay, _tell_items, game_id, receiver)


def server_stopped(game_id: int) -> None:
    """Nobody plays a game whose server stopped; what they got so far is still told."""
    for key in [k for k in _PLAYING if k[0] == game_id]:
        del _PLAYING[key]


def forget_game(game_id: int) -> None:
    server_stopped(game_id)
    for key in [k for k in _UNSEEN if k[0] == game_id]:
        if _UNSEEN[key].timer:
            _UNSEEN[key].timer.cancel()
        del _UNSEEN[key]


def _tell_items(game_id: int, receiver: str) -> None:
    pending = _UNSEEN.get((game_id, receiver))
    if pending is None:
        return
    pending.timer = None
    if _PLAYING.get((game_id, receiver)) or not pending.items:
        return
    row = db.query_one("SELECT s.slot, s.user_id, g.name FROM game_slots s JOIN games g ON g.id = s.game_id "
                       "WHERE s.game_id = ? AND s.name = ?", (game_id, receiver))
    if not row or row["user_id"] is None:
        _UNSEEN.pop((game_id, receiver), None)
        return
    pending.last_sent = time.time()
    items, total = pending.items[-LISTED_ITEMS:][::-1], len(pending.items)

    def body(language: str) -> str:
        listed = ", ".join(tr("{item} from {finder}", language=language, item=item, finder=finder)
                           for item, finder in items)
        if total > len(items):
            listed += " " + tr("and {n} more", language=language, n=total - len(items))
        return f"{row['name']}: {listed}"

    # one message per slot, which the next one replaces, with everything since they last played
    send("item_received", {row["user_id"]},
         lambda language: tr("{n} new items for {slot}" if total > 1 else "A new item for {slot}", language=language,
                             n=total, slot=receiver),
         body, path=f"/games/{game_id}", tag=f"items-{game_id}-{row['slot']}")
