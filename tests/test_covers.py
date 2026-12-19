"""Game covers (archipelago/covers.py). A local fake stands in for SteamGridDB and Wikipedia, so nothing leaves the
machine."""
import json
import struct
import threading
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, unquote_plus, urlsplit

import pytest

from archipelago_manager.archipelago.covers import kind, normalized, search_term
from conftest import Server


def png(width: int, height: int, rgb: tuple[int, int, int]) -> bytes:
    """A PNG of one colour, darker towards the bottom, without an imaging library."""
    rows = b"".join(b"\x00" + bytes(max(0, c - y * 60 // height) for c in rgb) * width for y in range(height))

    def chunk(name: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


class FakeCovers:
    """SteamGridDB's search and grids, Wikipedia's search with page images, and the pictures, like the real ones answer.
    `games`: SteamGridDB's games (name -> pictures); `pages`: Wikipedia's articles (title -> picture or None)."""

    def __init__(self, key: str = "goodkey") -> None:
        self.key = key
        self.games: dict[str, list[str]] = {}
        self.pages: dict[str, str | None] = {}
        self.images: dict[str, bytes] = {}
        self.requests: list[str] = []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def answer(self, status, body=b"", content_type="application/json"):
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                url = urlsplit(self.path)
                parts = [unquote(p) for p in url.path.strip("/").split("/")]
                fake.requests.append(self.path)
                if parts[0] == "img" and len(parts) == 2 and parts[1] in fake.images:
                    return self.answer(200, fake.images[parts[1]], "image/png")
                if parts[0] == "steamgriddb":
                    if self.headers.get("Authorization") != f"Bearer {fake.key}":
                        return self.answer(401, json.dumps({"success": False, "errors": ["Unauthorized"]}).encode())
                    ids = {name: i + 1 for i, name in enumerate(fake.games)}
                    if parts[1:3] == ["search", "autocomplete"]:
                        term = normalized(parts[3])
                        found = [{"id": ids[n], "name": n, "types": ["steam"], "verified": True}
                                 for n in fake.games if term in normalized(n) or normalized(n) in term]
                        return self.answer(200, json.dumps({"success": True, "data": found}).encode())
                    if parts[1:3] == ["grids", "game"]:
                        name = next(n for n, i in ids.items() if i == int(parts[3]))
                        assert "600x900" in parse_qs(url.query)["dimensions"][0]
                        data = [{"id": k, "url": f"{fake.url}/img/{p}", "thumb": f"{fake.url}/img/{p}", "width": 600,
                                 "height": 900} for k, p in enumerate(fake.games[name])]
                        return self.answer(200, json.dumps({"success": True, "data": data}).encode())
                if parts == ["w", "api.php"]:
                    query = parse_qs(url.query)
                    term = normalized(query["gsrsearch"][0].removesuffix(" video game"))
                    found = [t for t in fake.pages if term in normalized(t)]
                    pages = [{"pageid": i, "title": t, "index": i + 1, "fullurl": f"https://en.wikipedia.org/wiki/{t}",
                              **({"thumbnail": {"source": f"{fake.url}/img/{fake.pages[t]}", "width": 400, "height": 600}}
                                 if fake.pages[t] else {})} for i, t in enumerate(found)]
                    return self.answer(200, json.dumps({"batchcomplete": True, **({"query": {"pages": pages}} if pages else {})}).encode())
                return self.answer(404, b"{}")

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def picture(self, name: str, rgb: tuple[int, int, int]) -> bytes:
        self.images[name] = png(30, 45, rgb)
        return self.images[name]

    def asked(self, part: str) -> int:
        return sum(part in unquote_plus(r) for r in self.requests)

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture(scope="module")
def covers_server(tmp_path_factory):
    fake = FakeCovers()
    server = Server(tmp_path_factory.mktemp("covers") / "data", ap=False, extra_env={
        "STEAMGRIDDB_API_URL": f"{fake.url}/steamgriddb", "WIKIPEDIA_API_URL": f"{fake.url}/w/api.php"})
    server.start()
    try:
        server.client().post("/api/auth/setup", json={"username": "admin", "password": "adminpass1",
                                                      "code": server.setup_code()})
        admin = server.client("admin", "adminpass1")
        assert admin.post("/api/users", json={"username": "pat", "password": "password123", "role": "user"}).status_code == 200
        yield fake, admin, server.client("pat", "password123")
    finally:
        server.stop()
        fake.close()


def test_names_and_pictures():
    assert normalized("Pokémon Red and Blue") == "pokemonredandblue" and normalized("DOOM 1993") == "doom1993"
    assert search_term("Celeste (Open World)") == "Celeste" and search_term("(odd)") == "(odd)"
    assert kind(png(2, 2, (1, 2, 3))) == ("image/png", "png") and kind(b"\xff\xd8\xff\xe0rest") == ("image/jpeg", "jpg")
    assert kind(b"RIFF\x00\x00\x00\x00WEBPVP8 ") == ("image/webp", "webp")
    assert kind(b"<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>") is None


def cover(client, game, **params):
    return client.get("/api/covers", params={"game": game, **params})


def test_covers_come_from_wikipedia_without_a_key(covers_server):
    """Without a SteamGridDB key, the picture of Wikipedia's article about the game, when its title holds the game's
    name. The server keeps it: a game is looked up once, also when nothing was found."""
    fake, admin, pat = covers_server
    knight = fake.picture("knight.png", (40, 60, 120))
    fake.pages.update({"Hollow Knight": "knight.png", "Doom (1993 video game)": "doom.png", "Celeste (video game)": "celeste.png",
                       "Bumper sticker": "sticker.png"})
    fake.picture("doom.png", (120, 30, 30))
    fake.picture("celeste.png", (200, 80, 160))
    fake.picture("sticker.png", (9, 9, 9))
    r = cover(pat, "Hollow Knight")
    assert r.status_code == 200 and r.content == knight and r.headers["content-type"] == "image/png"
    assert r.headers["cache-control"] == "private, no-cache"  # asked without its version
    version = pat.get("/api/covers/index").json()["covers"]["Hollow Knight"]
    r = cover(pat, "Hollow Knight", v=version)
    assert r.content == knight and r.headers["cache-control"] == "private, max-age=31536000, immutable"
    assert fake.asked("gsrsearch=Hollow Knight video game") == 1
    about = admin.get("/api/covers/about", params={"game": "Hollow Knight"}).json()
    assert about == {"game": "Hollow Knight", "source": "wikipedia", "title": "Hollow Knight", "chosen": False,
                     "page_url": "https://en.wikipedia.org/wiki/Hollow Knight", "version": version}
    # names that differ from the article's title: what Archipelago adds in parentheses, a year in the title
    assert cover(pat, "DOOM 1993").content == fake.images["doom.png"]
    assert cover(pat, "Celeste (Open World)").content == fake.images["celeste.png"]
    # an article whose title does not hold the name is not the game's ("Bumper sticker" for Bumper Stickers)
    for _ in range(2):
        assert cover(pat, "Bumper Stickers").status_code == 404
    assert fake.asked("gsrsearch=Bumper Stickers video game") == 1
    assert pat.get("/api/covers/index").json()["covers"]["Bumper Stickers"] == 0
    # no SteamGridDB without a key
    assert fake.asked("/steamgriddb/") == 0


def test_steamgriddb_with_a_key(covers_server):
    """With a key, SteamGridDB first: the covers found so far are looked up again. A key it refuses, or a game it does
    not have, falls back to Wikipedia. The key itself never goes back to the browser."""
    fake, admin, pat = covers_server
    grid = fake.picture("knight-grid.png", (10, 200, 90))
    fake.games.update({"Hollow Knight": ["knight-grid.png"], "Hollow Knight: Silksong": ["silk.png"]})
    fake.picture("silk.png", (240, 240, 240))
    r = admin.patch("/api/settings", json={"steamgriddb_key": "goodkey"})
    assert r.status_code == 200 and r.json()["steamgriddb_key_set"] is True and "steamgriddb_key" not in r.json()
    assert "steamgriddb_key" not in admin.get("/api/settings").json()
    assert "Hollow Knight" not in pat.get("/api/covers/index").json()["covers"]
    assert cover(pat, "Hollow Knight").content == grid
    about = admin.get("/api/covers/about", params={"game": "Hollow Knight"}).json()
    assert (about["source"], about["title"], about["page_url"]) == ("steamgriddb", "Hollow Knight", "https://www.steamgriddb.com/game/1")
    assert cover(pat, "DOOM 1993").content == fake.images["doom.png"]  # not on SteamGridDB: Wikipedia
    assert admin.patch("/api/settings", json={"steamgriddb_key": "bad key"}).status_code == 400
    admin.patch("/api/settings", json={"steamgriddb_key": "wrongkey"})
    assert cover(pat, "Hollow Knight").content == fake.images["knight.png"]  # refused: Wikipedia
    admin.patch("/api/settings", json={"steamgriddb_key": "goodkey"})


def test_an_administrator_chooses_a_cover(covers_server):
    """An administrator searches both sources, picks one of the pictures, uploads their own or has none; a lookup
    leaves their choice alone. Players only see the covers."""
    fake, admin, pat = covers_server
    fake.pages["Pokémon Red and Blue"] = "pokemon.png"
    fake.picture("pokemon.png", (220, 40, 40))
    found = admin.post("/api/covers/search", json={"query": "Hollow Knight"}).json()
    assert found["steamgriddb"] is True and found["problems"] == []
    assert [(f["source"], f["title"]) for f in found["results"]] == [
        ("steamgriddb", "Hollow Knight"), ("steamgriddb", "Hollow Knight: Silksong"), ("wikipedia", "Hollow Knight")]
    silk = found["results"][1]
    r = admin.get(f"/api/covers/preview/{silk['id']}")
    assert r.content == fake.images["silk.png"] and r.headers["x-content-type-options"] == "nosniff"
    assert pat.get(f"/api/covers/preview/{silk['id']}").status_code == 403
    assert pat.post("/api/covers/search", json={"query": "x"}).status_code == 403
    r = admin.put("/api/covers", json={"game": "Hollow Knight", "choice": "found", "picture": silk["id"]})
    assert r.status_code == 200 and r.json()["chosen"] and r.json()["title"] == "Hollow Knight: Silksong"
    assert cover(pat, "Hollow Knight").content == fake.images["silk.png"]
    assert admin.put("/api/covers", json={"game": "Hollow Knight", "choice": "found", "picture": "0" * 24}).status_code == 404

    # their own picture: only pictures, and only from an administrator
    own = png(12, 18, (1, 2, 3))
    assert pat.post("/api/covers/upload", params={"game": "SMZ3"}, content=own).status_code == 403
    r = admin.post("/api/covers/upload", params={"game": "SMZ3"}, content=b"<svg><script>alert(1)</script></svg>")
    assert r.status_code == 400 and "JPEG, PNG, WebP or GIF" in r.json()["detail"]
    r = admin.post("/api/covers/upload", params={"game": "SMZ3"}, content=own)
    assert r.status_code == 200 and r.json()["source"] == "upload" and r.json()["chosen"]
    assert cover(pat, "SMZ3").content == own

    # looking everything up again keeps what an administrator chose
    assert cover(pat, "DOOM 1993").status_code == 200
    assert admin.post("/api/covers/look-again").json()["forgotten"] == 1
    assert cover(pat, "Hollow Knight").content == fake.images["silk.png"] and cover(pat, "SMZ3").content == own
    # no picture, then the automatic one again
    assert admin.put("/api/covers", json={"game": "Hollow Knight", "choice": "none"}).json()["source"] == "none"
    assert cover(pat, "Hollow Knight").status_code == 404 and pat.get("/api/covers/index").json()["covers"]["Hollow Knight"] == 0
    r = admin.put("/api/covers", json={"game": "Hollow Knight", "choice": "automatic"})
    assert r.json()["source"] == "steamgriddb" and not r.json()["chosen"]
    assert cover(pat, "Hollow Knight").content == fake.images["knight-grid.png"]
    log = admin.get("/api/audit", params={"action": "apworld"}).json()["entries"]
    assert [e["action"] for e in log[:3]] == ["apworld.cover", "apworld.cover", "apworld.covers_again"]


def test_nothing_is_looked_up_when_it_is_off(covers_server):
    fake, admin, pat = covers_server
    fake.pages["Terraria"] = "terraria.png"
    fake.picture("terraria.png", (90, 160, 60))
    assert admin.patch("/api/settings", json={"cover_lookup": False}).json()["cover_lookup"] is False
    before = len(fake.requests)
    assert cover(pat, "Terraria").status_code == 404 and len(fake.requests) == before
    assert cover(pat, "SMZ3").status_code == 200  # what is kept stays
    admin.patch("/api/settings", json={"cover_lookup": True})
    assert cover(pat, "Terraria").content == fake.images["terraria.png"]
