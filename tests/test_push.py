"""Browser notifications (notify/push.py, routes/push.py): subscribing, the encryption and signature push services and
browsers check, and the messages players get about their games."""
import base64
import hashlib
import hmac
import json
import os
import re
import time

import httpx
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from archipelago_manager.notify import push
from helpers import APClient, FakePushService, make_game, save_now, wait_for, wait_state

FIREFOX_ON_WINDOWS = "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:140.0) Gecko/20100101 Firefox/140.0"


def b64d(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def b64e(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


class Browser:
    """What a browser holds for one push subscription: its key pair and secret, to read what arrives for it."""

    def __init__(self, endpoint: str) -> None:
        self.endpoint = endpoint
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.public = self.key.public_key().public_bytes(serialization.Encoding.X962,
                                                         serialization.PublicFormat.UncompressedPoint)
        self.auth = os.urandom(16)

    def subscription(self, language: str = "en", **extra) -> dict:
        return {"endpoint": self.endpoint, "keys": {"p256dh": b64e(self.public), "auth": b64e(self.auth)},
                "language": language, **extra}

    def read(self, body: bytes) -> dict:
        """Decrypts a message the way a browser does (RFC 8291, written out here on its own, not with push.py)."""
        salt, record_size, id_length = body[:16], int.from_bytes(body[16:20], "big"), body[20]
        sender = body[21:21 + id_length]
        assert record_size == 4096 and id_length == 65
        shared = self.key.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), sender))

        def hkdf(salt: bytes, secret: bytes, info: bytes, length: int) -> bytes:
            prk = hmac.new(salt, secret, hashlib.sha256).digest()
            return hmac.new(prk, info + b"\x01", hashlib.sha256).digest()[:length]

        ikm = hkdf(self.auth, shared, b"WebPush: info\x00" + self.public + sender, 32)
        record = AESGCM(hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)).decrypt(
            hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12), body[21 + id_length:], None)
        assert record.endswith(b"\x02")  # the last record, without padding
        return json.loads(record[:-1])


def check_signature(post: dict, server_key: str, origin: str) -> dict:
    """The VAPID header (RFC 8292): a token signed with the server's key, for this push service. Returns its claims."""
    match = re.fullmatch(r"vapid t=([\w-]+\.[\w-]+\.[\w-]+), k=([\w-]+)", post["headers"]["authorization"])
    assert match, post["headers"]["authorization"]
    token, key = match.groups()
    assert key == server_key
    header, claims, signature = token.split(".")
    assert json.loads(b64d(header)) == {"typ": "JWT", "alg": "ES256"}
    raw = b64d(signature)
    public = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), b64d(key))
    public.verify(encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big")),
                  f"{header}.{claims}".encode(), ec.ECDSA(hashes.SHA256()))  # raises if it does not fit
    data = json.loads(b64d(claims))
    assert data["aud"] == origin and time.time() < data["exp"] <= time.time() + 24 * 3600
    assert data["sub"].startswith(("https://", "mailto:"))
    return data


# ---------------------------------------------------------------------------------------------------------------------
# without a server
# ---------------------------------------------------------------------------------------------------------------------
def test_only_known_push_services_are_posted_to():
    assert push.allowed_endpoint("https://fcm.googleapis.com/fcm/send/abc:def")
    assert push.allowed_endpoint("https://updates.push.services.mozilla.com/wpush/v2/gAAAA")
    assert push.allowed_endpoint("https://web.push.apple.com/QGuQyavXutnMH")
    assert push.allowed_endpoint("https://wns2-par02p.notify.windows.com/w/?token=BQYAAA")
    # another scheme, another host, a host that only looks alike, a user in the address, the server's own network
    for endpoint in ("http://fcm.googleapis.com/fcm/send/x", "https://example.com/push", "https://fcm.googleapis.com.evil.test/x",
                     "https://evilfcm.googleapis.com/x", "https://user:pw@fcm.googleapis.com/x", "https://127.0.0.1/x",
                     "https://192.168.1.10:8080/x", "https://fcm.googleapis.com:notaport/x", "fcm.googleapis.com/x", ""):
        assert not push.allowed_endpoint(endpoint), endpoint


def test_devices_are_told_apart_by_browser_and_system():
    assert push.device_name(FIREFOX_ON_WINDOWS) == "Firefox · Windows"
    assert push.device_name("Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) "
                            "Chrome/131.0.0.0 Mobile Safari/537.36") == "Chrome · Android"
    assert push.device_name("Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like "
                            "Gecko) Version/18.1 Mobile/15E148 Safari/604.1") == "Safari · iPhone"
    assert push.device_name("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                            "Chrome/131.0.0.0 Safari/537.36 Edg/131.0.0.0") == "Edge · Windows"
    assert push.device_name("python-httpx/0.28") == ""


def test_a_message_fits_one_record_whatever_its_text():
    browser = Browser("https://fcm.googleapis.com/x")
    message = push.payload("Ü" * 500, "😀" * 2000, "/games/1", "items-1-2")
    assert browser.read(push.encrypt(b64e(browser.public), b64e(browser.auth), message)) == json.loads(message)
    data = json.loads(message)
    assert len(data["title"]) == 120 and len(data["body"]) == 600 and data["url"] == "/#/games/1"


# ---------------------------------------------------------------------------------------------------------------------
# subscribing
# ---------------------------------------------------------------------------------------------------------------------
@pytest.fixture
def pushes():
    service = FakePushService()
    yield service
    service.close()


def test_a_browser_subscribes_and_gets_a_test_notification(ap_server, make_user, pushes):
    _name, ann = make_user("pushann")
    state = ann.get("/api/auth/push").json()
    assert state["kinds"] == list(push.KINDS) and state["on"] == list(push.KINDS) and state["devices"] == []
    assert len(b64d(state["key"])) == 65
    assert ann.get("/api/auth/push").json()["key"] == state["key"]  # one key for the server, kept
    browser = Browser(pushes.endpoint("ann"))

    # only to a push service the server knows, and with keys a browser would have made
    r = ann.put("/api/auth/push/devices", json={**browser.subscription(), "endpoint": "http://192.168.1.10/push"})
    assert r.status_code == 400 and "push service" in r.json()["detail"]
    bad = browser.subscription()
    bad["keys"]["p256dh"] = b64e(b"\x04" + b"\x01" * 64)  # not a point on the curve
    assert ann.put("/api/auth/push/devices", json=bad).status_code == 400
    bad["keys"] = {"p256dh": b64e(browser.public), "auth": b64e(b"short")}
    assert ann.put("/api/auth/push/devices", json=bad).status_code == 400
    assert ann.post("/api/auth/push/test").status_code == 409  # no browser yet

    r = ann.put("/api/auth/push/devices", json=browser.subscription("de"), headers={"User-Agent": FIREFOX_ON_WINDOWS})
    assert r.status_code == 200, r.text
    [device] = r.json()["devices"]
    assert device["device"] == "Firefox · Windows" and device["endpoint"] == browser.endpoint
    assert ann.put("/api/auth/push/devices", json=browser.subscription("de")).json()["devices"][0]["id"] == device["id"]

    # the test message arrives encrypted for that browser, signed with the server's key, in its language
    r = ann.post("/api/auth/push/test")
    assert r.status_code == 200 and r.json()["results"] == [{"id": device["id"], "error": None}]
    [post] = pushes.taken()
    assert post["path"] == "/push/ann"
    assert post["headers"]["content-encoding"] == "aes128gcm" and post["headers"]["ttl"] == "86400"
    assert post["headers"]["urgency"] == "normal" and len(post["headers"]["topic"]) == 32
    check_signature(post, state["key"], pushes.origin)
    assert browser.read(post["body"]) == {"title": "Benachrichtigungen funktionieren",
                                          "body": "So erreichen dich Neuigkeiten zu deinen Spielen auf diesem Gerät.",
                                          "url": "/#/", "tag": "test"}
    assert ann.get("/api/auth/push").json()["devices"][0]["last_sent_at"]

    # what to hear about holds for every device
    r = ann.put("/api/auth/push/kinds", json={"on": ["hint_found", "item_received"]})
    assert r.json()["on"] == ["item_received", "hint_found"]
    assert ann.put("/api/auth/push/kinds", json={"on": ["everything"]}).status_code == 400

    # the browser renews its subscription by itself (sw.js): the new one takes the old one's place and language
    renewed = Browser(pushes.endpoint("ann-renewed"))
    r = ann.put("/api/auth/push/devices", json=renewed.subscription("", replaces=browser.endpoint))
    assert [d["endpoint"] for d in r.json()["devices"]] == [renewed.endpoint]
    ann.post("/api/auth/push/test")
    assert renewed.read(pushes.taken()[-1]["body"])["title"] == "Benachrichtigungen funktionieren"

    # API tokens do not reach it: which devices get a player's news is up to the player
    token = ann.post("/api/tokens", json={"name": "bot", "access": "write"}).json()["token"]
    with httpx.Client(base_url=ap_server.base_url, headers={"Authorization": f"Bearer {token}"}) as bot:
        assert bot.get("/api/auth/push").status_code == 403

    # someone else signing in on that browser and turning them on takes it over
    _name, bob = make_user("pushbob")
    assert bob.put("/api/auth/push/devices", json=renewed.subscription("en")).status_code == 200
    assert ann.get("/api/auth/push").json()["devices"] == []
    assert ann.delete(f"/api/auth/push/devices/{bob.get('/api/auth/push').json()['devices'][0]['id']}").status_code == 404

    # a browser that unsubscribed: its push service says so, and it is forgotten
    pushes.answers.append(410)
    result = bob.post("/api/auth/push/test").json()
    assert result["results"][0]["error"] and result["devices"] == []

    # turned off in the browser, or signing out there
    assert ann.put("/api/auth/push/devices", json=browser.subscription()).status_code == 200
    assert ann.post("/api/auth/push/forget", json={"endpoint": browser.endpoint}).json()["devices"] == []


# ---------------------------------------------------------------------------------------------------------------------
# news about a game
# ---------------------------------------------------------------------------------------------------------------------
def wait_for_push(pushes: FakePushService, browser: Browser, test, *, after: int = 0, timeout: float = 60) -> dict:
    """The first message to this browser, since the `after`-th post, that passes `test`."""
    def find():
        for post in pushes.taken()[after:]:
            if post["path"] == urlpath(browser) and test(message := browser.read(post["body"])):
                return message
        return None
    return wait_for(find, timeout=timeout, message="a browser notification")


def urlpath(browser: Browser) -> str:
    return "/" + browser.endpoint.split("/", 3)[3]


def received(pushes: FakePushService, browser: Browser, after: int = 0) -> list[dict]:
    return [browser.read(p["body"]) for p in pushes.taken()[after:] if p["path"] == urlpath(browser)]


@pytest.mark.ap
def test_players_hear_about_their_games(ap_server, admin, make_user, pushes):
    _ann_name, ann = make_user("pann")
    _bob_name, bob = make_user("pbob")
    browser = Browser(pushes.endpoint("pann"))
    assert ann.put("/api/auth/push/devices", json=browser.subscription()).status_code == 200
    try:
        # a new game she plays in: ready, and its server open
        gid, _job = make_game(admin, names=("PushA", "PushB", "PushC"), owners={"PushA": ann, "PushB": ann, "PushC": bob},
                              host_after=True)
        game = wait_state(admin, gid, "running")
        name = game["name"]
        ready = wait_for_push(pushes, browser, lambda m: m["title"].startswith("New game ready"))
        assert ready == {"title": f"New game ready: {name}", "url": f"/#/games/{gid}",
                         "body": f"The server is open: connect to play.example.test:{game['port']}."}

        # bob is stuck: she hears what he waits for in her worlds, or else just that he is stuck
        assert admin.post(f"/api/games/{gid}/command", json={"command": "/hint PushC Map Bombs"}).status_code == 200
        save_now(admin, gid)
        hints = [h for h in admin.get(f"/api/games/{gid}/slots/3/tracker").json()["hints"] if not h["found"]]
        assert hints
        held = [h for h in hints if h["finder"] in ("PushA", "PushB")]
        mark = len(pushes.taken())
        assert bob.put(f"/api/games/{gid}/slots/3/status", json={"status": "stuck", "note": "need bombs"}).status_code == 200
        stuck = wait_for_push(pushes, browser, lambda m: m["title"].startswith("PushC"), after=mark)
        if held:
            assert stuck["title"] == ("PushC waits for an item from your world" if len(held) == 1
                                      else f"PushC waits for {len(held)} items from your world")
            assert stuck["body"].startswith(f"In {name}: Map Bombs at ")
        else:
            assert stuck == {"title": "PushC is stuck", "body": f"In {name}: need bombs", "url": f"/#/games/{gid}"}

        # an item hinted for her that bob finds
        port = game["port"]
        with APClient(port, "PushC", "ChecksFinder") as client:
            assert client.connected
            hinted = None
            for item in ("Map Bombs", "Map Width", "Map Height"):
                assert admin.post(f"/api/games/{gid}/command", json={"command": f"/hint PushA {item}"}).status_code == 200
                save_now(admin, gid)
                hinted = next((h for h in admin.get(f"/api/games/{gid}/slots/1/tracker").json()["hints"]
                               if h["finder"] == "PushC" and not h["found"] and h["location_id"] in client.missing), None)
                if hinted:
                    break
            assert hinted, "no item of PushA's in PushC's world"
            mark = len(pushes.taken())
            client.ws.send(json.dumps([{"cmd": "LocationChecks", "locations": [hinted["location_id"]]}]))
            time.sleep(1)
            save_now(admin, gid)
            found = wait_for_push(pushes, browser, lambda m: m["title"].startswith("Hinted item found"), after=mark)
            assert found == {"title": f"Hinted item found: {hinted['item']}", "url": f"/#/games/{gid}",
                             "body": f"PushC found it at {hinted['location']} in {name}."}

            # items bob finds for her: not while she plays that slot, which shows them herself
            time.sleep(3)  # what the hinted check sent her is told by now
            mark = len(pushes.taken())
            first = len(admin.get(f"/api/games/{gid}/activity").json()["entries"])
            with APClient(port, "PushA", "ChecksFinder") as playing:
                assert playing.connected
                time.sleep(0.5)
                client.check(12)
                time.sleep(3)
            entries = admin.get(f"/api/games/{gid}/activity").json()["entries"][first:]
            sent = {e["receiver"] for e in entries if e["kind"] == "item" and e["finder"] == "PushC"}
            titles = [m["title"] for m in received(pushes, browser, mark)]
            assert not [t for t in titles if t.endswith("for PushA")], titles
            if "PushB" in sent:
                assert [t for t in titles if t.endswith("for PushB")], titles

            # once she left, she hears about the next ones, in one message for the slot
            time.sleep(0.5)
            mark = len(pushes.taken())
            first = len(admin.get(f"/api/games/{gid}/activity").json()["entries"])
            client.check(len(client.missing))
        entries = admin.get(f"/api/games/{gid}/activity").json()["entries"][first:]
        for_her = [e for e in entries if e["kind"] == "item" and e["finder"] == "PushC" and e["receiver"] == "PushA"]
        assert for_her
        items = wait_for_push(pushes, browser, lambda m: m["title"].endswith("for PushA"), after=mark, timeout=30)
        n = len(for_her)
        assert items["title"] == (f"{n} new items for PushA" if n > 1 else "A new item for PushA")
        assert items["body"].startswith(f"{name}: {for_her[-1]['item']} from PushC")
        assert items["url"] == f"/#/games/{gid}" and items["tag"] == f"items-{gid}-1"

        # what she turned off, she does not hear about
        assert ann.put("/api/auth/push/kinds", json={"on": ["hint_found"]}).status_code == 200
        mark = len(pushes.taken())
        admin.post(f"/api/games/{gid}/stop")
        wait_state(admin, gid, "stopped")
        assert admin.post(f"/api/games/{gid}/start").status_code == 200
        wait_state(admin, gid, "running")
        time.sleep(2)
        assert not [m for m in received(pushes, browser, mark) if m["title"].endswith("is online")]
        admin.post(f"/api/games/{gid}/stop")
        admin.delete(f"/api/games/{gid}")
    finally:
        ann.post("/api/auth/push/forget", json={"endpoint": browser.endpoint})
