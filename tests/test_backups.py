"""Copies of a game's save: automatic, by hand and before resets, and restoring them."""
import io
import json
import sqlite3
import time
import zipfile
import zlib

import httpx
import pytest

from archipelago_manager.games.backups import RestoreError, _members, _read_complete
from helpers import APClient, make_game, save_now, wait_for, wait_state


def test_a_save_caught_mid_write_is_not_copied(tmp_path):
    whole = zlib.compress(b"progress" * 1000)
    (tmp_path / "whole.apsave").write_bytes(whole)
    (tmp_path / "half.apsave").write_bytes(whole[: len(whole) // 2])
    assert _read_complete(tmp_path / "whole.apsave") == whole
    assert _read_complete(tmp_path / "half.apsave") is None


@pytest.mark.ap
def test_backups_make_a_reset_undoable(admin, make_user):
    _name, player = make_user("player")
    gid, _job = make_game(admin, names=("Bax", "Bix"), owners={"Bax": player})
    url = f"/api/games/{gid}/backups"
    assert admin.get(url).json()["backups"] == [] and admin.get(url).json()["has_save"] is False
    assert admin.post(url).status_code == 409  # nothing to back up before the first save

    admin.post(f"/api/games/{gid}/start")
    port = wait_state(admin, gid, "running")["port"]
    with APClient(port, "Bax", "ChecksFinder") as client:
        client.check(2)
    save_now(admin, gid)
    # while the game runs, the first change of the save is copied automatically
    auto = wait_for(lambda: [b for b in admin.get(url).json()["backups"] if b["reason"] == "auto"], timeout=40,
                    message="an automatic backup")
    assert len(auto) == 1 and auto[0]["size"] > 0
    manual = admin.post(url).json()["backups"][0]
    assert manual["reason"] == "manual" and manual["name"].endswith("-manual.apsave")
    data = admin.get(f"{url}/{manual['name']}").content
    assert zlib.decompress(data)  # a whole save, ready to keep elsewhere

    # restoring needs the server stopped; resetting keeps a copy first
    assert admin.post(f"{url}/{manual['name']}/restore").status_code == 409
    admin.post(f"/api/games/{gid}/stop")
    wait_state(admin, gid, "stopped")
    assert admin.post(f"/api/games/{gid}/reset-save").status_code == 200
    listing = admin.get(url).json()
    assert listing["has_save"] is False and listing["backups"][0]["reason"] == "before-reset"

    r = admin.post(f"{url}/{manual['name']}/restore")
    assert r.status_code == 200 and r.json()["progress"]["checked"] == 2
    assert [b["reason"] for b in admin.get(url).json()["backups"]].count("before-restore") == 0  # there was no save
    admin.post(f"/api/games/{gid}/start")
    wait_state(admin, gid, "running")
    with APClient(port, "Bax", "ChecksFinder") as client:
        assert len(client.response["checked_locations"]) == 2  # the server picked the restored progress up
        client.ws.send(json.dumps([{"cmd": "LocationChecks", "locations": client.missing[:1]}]))
        time.sleep(1)
    save_now(admin, gid)
    admin.post(f"/api/games/{gid}/stop")
    wait_state(admin, gid, "stopped")
    # restoring over existing progress keeps that progress as a copy too
    admin.post(f"{url}/{manual['name']}/restore")
    assert admin.get(url).json()["backups"][0]["reason"] == "before-restore"
    assert admin.get(f"/api/games/{gid}").json()["progress"]["checked"] == 2

    # only admins, and only real backup names
    assert player.get(url).status_code == 403
    assert player.post(f"{url}/{manual['name']}/restore").status_code == 403
    assert player.get(f"{url}/{manual['name']}").status_code == 403
    assert admin.get(f"{url}/not-a-backup.apsave").status_code == 404
    assert admin.post(f"{url}/multidata.apsave/restore").status_code == 404  # only names of backups are taken
    assert admin.post(f"{url}/..%2Fmultidata.apsave/restore").status_code in (404, 405)  # never leaves the folder
    assert admin.delete(f"{url}/{manual['name']}").json()["backups"][0]["name"] != manual["name"]
    admin.delete(f"/api/games/{gid}")


@pytest.mark.ap
def test_old_backups_are_pruned(admin):
    gid, _job = make_game(admin, names=("Prune",))
    admin.post(f"/api/games/{gid}/start")
    wait_state(admin, gid, "running")
    save_now(admin, gid)
    admin.post(f"/api/games/{gid}/stop")
    wait_state(admin, gid, "stopped")
    for _ in range(23):
        assert admin.post(f"/api/games/{gid}/backups").status_code == 200
    manual = [b for b in admin.get(f"/api/games/{gid}/backups").json()["backups"] if b["reason"] == "manual"]
    assert len(manual) == 20 and len({b["name"] for b in manual}) == 20  # several in one second get their own names
    admin.delete(f"/api/games/{gid}")


def _zipped(files: dict[str, bytes | str], prefix: str = "") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in files.items():
            zf.writestr(prefix + name, data)
    return buf.getvalue()


def test_what_a_restore_takes_from_a_zip():
    files = {"manager.sqlite3": b"db", "manager.sqlite3-shm": b"x", "configs/1/a.yaml": "a: 1", "tmp/upload.bin": b"x",
             "templates/t.yaml": b"x", "ap-versions/0.6.1/x": b"x", "before-restore-2026-01-01-000000/old": b"x",
             "restore-pending/x": b"x", ".restore.json": b"{}"}
    for prefix in ("", "config/"):  # a zip of the folder's contents, or of the folder itself
        with zipfile.ZipFile(io.BytesIO(_zipped(files, prefix))) as zf:
            assert sorted(str(path) for _info, path in _members(zf)) == ["configs/1/a.yaml", "manager.sqlite3"]
    for bad, message in (({"configs/a.yaml": "a: 1"}, "it has no manager.sqlite3"),
                         ({"manager.sqlite3": b"db", "../out.txt": b"x"}, "outside the data folder"),
                         ({"manager.sqlite3": b"db", "/etc/out.txt": b"x"}, "outside the data folder")):
        with zipfile.ZipFile(io.BytesIO(_zipped(bad))) as zf, pytest.raises(RestoreError, match=message):
            _members(zf)


def _health(server) -> dict | None:
    try:
        return httpx.get(f"{server.base_url}/api/health", timeout=2).json()
    except (httpx.HTTPError, ValueError):
        return None


def test_an_admin_restores_everything_from_a_backup(plain_server, tmp_path):
    server, data = plain_server, plain_server.data_dir
    assert server.client().post("/api/auth/setup", json={"username": "admin", "password": "adminpass1",
                                                         "code": server.setup_code()}).status_code == 200
    admin = server.client("admin", "adminpass1")
    assert admin.post("/api/users", json={"username": "kept", "password": "password123", "role": "user"}).status_code == 200
    note = data / "games" / "77" / "note.txt"
    note.parent.mkdir(parents=True)
    note.write_text("from before")
    backup = admin.get(admin.post("/api/system/backup").json()["url"]).content

    # what happens after the backup, which the restore undoes
    assert admin.post("/api/users", json={"username": "later", "password": "password123", "role": "user"}).status_code == 200
    note.write_text("changed")
    (data / "games" / "78").mkdir()

    # only for admins; and what is not a backup of everything changes nothing
    assert server.client("kept", "password123").post("/api/system/restore", content=backup).status_code == 403
    with zipfile.ZipFile(io.BytesIO(backup)) as zf:
        (tmp_path / "newer.sqlite3").write_bytes(zf.read("manager.sqlite3"))
    conn = sqlite3.connect(tmp_path / "newer.sqlite3")
    conn.execute("PRAGMA user_version = 999")
    conn.close()
    newer = _zipped({"manager.sqlite3": (tmp_path / "newer.sqlite3").read_bytes()})
    for body, message in ((b"not a zip", "This is not a zip file"),
                          (_zipped({"configs/a.yaml": "a: 1"}), "This zip is not a backup of everything: it has no"),
                          (_zipped({"manager.sqlite3": "not a database"}), "The database in this backup cannot be read"),
                          (_zipped({"manager.sqlite3": b"", "games/1/x": b"x"}), "This zip is not a backup of everything: its"),
                          (newer, "This backup comes from a newer version of the manager (database version 999")):
        r = admin.post("/api/system/restore", content=body)
        assert r.status_code == 400 and r.json()["detail"].startswith(message), r.text
    assert not (data / "restore-pending").exists()

    started = _health(server)["started"]
    r = admin.post("/api/system/restore", params={"name": "everything.zip"}, content=backup)
    assert r.status_code == 200, r.text
    assert r.json() == {"users": 2, "games": 0, "configs": 0, "restarting": True}
    wait_for(lambda: (health := _health(server)) and health["started"] != started, message="the restart")
    assert server.proc.poll() is None  # the same process, started anew: the container keeps running

    admin = server.client("admin", "adminpass1")
    assert {u["username"] for u in admin.get("/api/users").json()} == {"admin", "kept"}
    assert note.read_text() == "from before" and not (data / "games" / "78").exists()
    # the data it replaced is kept beside it, and left out of the next backup
    replaced = [p for p in data.iterdir() if p.name.startswith("before-restore-")]
    assert len(replaced) == 1 and not (data / "restore-pending").exists()
    assert (replaced[0] / "games" / "77" / "note.txt").read_text() == "changed"
    old = sqlite3.connect(replaced[0] / "manager.sqlite3")
    assert old.execute("SELECT count(*) FROM users WHERE username = 'later'").fetchone()[0] == 1
    old.close()
    with zipfile.ZipFile(io.BytesIO(admin.get(admin.post("/api/system/backup").json()["url"]).content)) as zf:
        assert not any(name.startswith("before-restore-") for name in zf.namelist())
    # the restored log tells who restored what
    entry = admin.get("/api/audit", params={"action": "system.restore"}).json()["entries"][0]
    assert entry["username"] == "admin" and entry["details"]["file"] == "everything.zip"
