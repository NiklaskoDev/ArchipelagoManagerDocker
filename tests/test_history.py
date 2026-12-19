"""Progress over time and the archive of finished games, read from the server's save."""
import json
import sqlite3
import time

import pytest

from helpers import APClient, make_game, save_now, wait_for, wait_state

pytestmark = pytest.mark.ap


def history(client, gid):
    r = client.get(f"/api/games/{gid}/history")
    assert r.status_code == 200, r.text
    return r.json()


def last_checked(h, name):
    points = next(s for s in h["slots"] if s["name"] == name)["points"]
    return points[-1][1] if points else None


def reach_goal(port, name, game):
    with APClient(port, name, game) as client:
        assert client.connected
        client.ws.send(json.dumps([{"cmd": "StatusUpdate", "status": 30}]))
        time.sleep(1)


def test_progress_is_recorded_and_finished_games_go_to_the_archive(admin, make_user, discord):
    _ann_name, ann = make_user("ann")
    _other_name, other = make_user("other")
    gid, _job = make_game(admin, names=("Hist", "Ory"), owners={"Hist": ann})
    assert other.get(f"/api/games/{gid}/history").status_code == 404  # like the game itself
    h = history(ann, gid)
    assert h["recorded_from"] is None and h["finished_at"] is None
    assert {s["name"]: s["points"] for s in h["slots"]} == {"Hist": [], "Ory": []}
    assert next(s for s in h["slots"] if s["name"] == "Hist")["total"] == 25
    r = admin.patch(f"/api/games/{gid}", json={"share_spoiler_when_done": True})
    assert r.status_code == 200 and r.json()["share_spoiler_when_done"] is True
    assert not any(f["kind"] == "spoiler" for f in ann.get(f"/api/games/{gid}").json()["shared_files"])

    # the first look at a running game is where the chart starts
    admin.post(f"/api/games/{gid}/start")
    port = wait_state(admin, gid, "running")["port"]
    h = wait_for(lambda: (x := history(ann, gid))["recorded_from"] and x, timeout=30, message="the first look")
    assert last_checked(h, "Hist") == 0 and last_checked(h, "Ory") == 0 and h["play_started_at"] is None

    # checks are points in time; the first one starts the game
    before = time.time()
    with APClient(port, "Hist", "ChecksFinder") as client:
        client.check(3)
    save_now(admin, gid)
    h = wait_for(lambda: (x := history(ann, gid)) and last_checked(x, "Hist") == 3 and x, timeout=60,
                 message="the checks in the history")
    assert before - 1 <= h["play_started_at"] <= time.time()
    hist = next(s for s in h["slots"] if s["name"] == "Hist")
    assert hist["points"][-1][0] == h["play_started_at"]  # taken from the save's own time of the last check
    assert last_checked(h, "Ory") == 0 and hist["goal_at"] is None

    # everyone reaching their goal finishes the game
    reach_goal(port, "Hist", "ChecksFinder")
    save_now(admin, gid)
    wait_for(lambda: next(s for s in history(ann, gid)["slots"] if s["name"] == "Hist")["goal_at"], timeout=60,
             message="the first goal")
    assert admin.get(f"/api/games/{gid}").json()["finished_at"] is None
    reach_goal(port, "Ory", "APQuest")
    save_now(admin, gid)
    game = wait_for(lambda: (g := admin.get(f"/api/games/{gid}").json())["finished_at"] and g, timeout=60,
                    message="the game to finish")
    assert all(s["goal_at"] for s in game["slots"] if s["type"] == 1)
    listed = next(g for g in admin.get("/api/games").json() if g["id"] == gid)
    assert listed["finished_at"] == game["finished_at"] and listed["goal_count"] == 2
    done = discord.wait_for("Everyone finished")
    assert any(f["name"] == "Time" and f["value"].endswith("min") for f in done["fields"])
    # the spoiler log is now the players' too
    assert any(f["kind"] == "spoiler" for f in ann.get(f"/api/games/{gid}").json()["shared_files"])

    # every player reached their goal: there is nothing left to play, so it stays in the archive, for everyone
    r = admin.post(f"/api/games/{gid}/archive", json={"archived": False})
    assert r.status_code == 409 and "stays in the archive" in r.json()["detail"]
    assert admin.get(f"/api/games/{gid}").json()["return_blocked"] == "finished"

    # an admin can take a game out of the archive and put it back; players cannot
    assert ann.patch(f"/api/games/{gid}", json={"finished": False}).status_code == 403
    assert admin.patch(f"/api/games/{gid}", json={"finished": False}).json()["finished_at"] is None
    assert admin.patch(f"/api/games/{gid}", json={"finished": True}).json()["finished_at"] is not None

    # resetting the progress starts the history over
    admin.post(f"/api/games/{gid}/stop")
    r = admin.post(f"/api/games/{gid}/reset-save")
    assert r.status_code == 200 and r.json()["finished_at"] is None
    h = history(admin, gid)
    assert h["recorded_from"] is None and all(not s["points"] and s["goal_at"] is None for s in h["slots"])
    admin.delete(f"/api/games/{gid}")


def slot_of(game, name):
    return next(s for s in game["slots"] if s["name"] == name)


def test_a_player_who_released_their_items_is_done(admin, make_user, discord):
    """A release (!release, or /release from the console) checks every location of the slot, but the save keeps no mark
    of it: the server's log tells. A slot released is done, as one at its goal is."""
    ann_name, ann = make_user("ann")
    bob_name, bob = make_user("bob")
    gid, _job = make_game(admin, names=("Rel", "Goal"), owners={"Rel": ann, "Goal": bob})
    admin.post(f"/api/games/{gid}/start")
    port = wait_state(admin, gid, "running")["port"]
    slots = {s["name"]: s["slot"] for s in admin.get(f"/api/games/{gid}").json()["slots"]}
    for client, name in ((ann, "Rel"), (bob, "Goal")):
        r = client.put(f"/api/games/{gid}/slots/{slots[name]}/status", json={"status": "stuck", "note": "need a key"})
        assert r.status_code == 200, r.text

    def said(client, name):
        return next(g["status"] for g in client.get(f"/api/profiles/{name}").json()["recent"] if g["id"] == gid)

    assert (said(ann, ann_name), said(bob, bob_name)) == ("stuck", "stuck")
    reach_goal(port, "Goal", "APQuest")
    save_now(admin, gid)
    wait_for(lambda: slot_of(admin.get(f"/api/games/{gid}").json(), "Goal")["goal_at"], timeout=60,
             message="the goal")
    # what a player said about how they are doing goes once they are done, also from their profile while the others
    # play on
    game = admin.get(f"/api/games/{gid}").json()
    assert (slot_of(game, "Goal")["player_status"], slot_of(game, "Rel")["player_status"]) == (None, "stuck")
    assert (said(ann, ann_name), said(bob, bob_name)) == ("stuck", None)
    r = bob.put(f"/api/games/{gid}/slots/{slots['Goal']}/status", json={"status": "playing"})
    assert r.status_code == 400 and "has no status" in r.json()["detail"]
    r = admin.post(f"/api/games/{gid}/backups")  # from before the release
    assert r.status_code == 200, r.text
    before = next(b["name"] for b in r.json()["backups"] if b["reason"] == "manual")

    # releasing the last one who was not done finishes the game, the moment the server says so
    released_at = time.time()
    assert admin.post(f"/api/games/{gid}/command", json={"command": "/release Rel"}).status_code == 200
    game = wait_for(lambda: (g := admin.get(f"/api/games/{gid}").json())["finished_at"] and g, timeout=30,
                    message="the release to finish the game")
    rel = slot_of(game, "Rel")
    assert rel["status"] == "released" and released_at - 1 <= rel["released_at"] <= time.time()
    assert (rel["player_status"], rel["status_note"], said(ann, ann_name)) == (None, None, None)
    assert rel["goal_at"] is None and slot_of(game, "Goal")["status"] == "goal"
    # the release that came with the goal (release "auto") is not one of its own
    assert slot_of(game, "Goal")["released_at"] is None
    assert game["outcome"] == "finished" and (game["goal_count"], game["released_count"]) == (1, 1)
    assert game["return_blocked"] == "finished"
    r = admin.post(f"/api/games/{gid}/archive", json={"archived": False})
    assert r.status_code == 409 and "released their items" in r.json()["detail"]
    h = history(ann, gid)
    assert {s["name"]: (s["goal_at"] is not None, s["released_at"]) for s in h["slots"]} == {
        "Goal": (True, None), "Rel": (False, rel["released_at"])}
    # the spectators see it too
    token = admin.post(f"/api/games/{gid}/spectate").json()["spectate"]["token"]
    watched = {p["name"]: p for p in admin.get(f"/api/watch/{token}").json()["players"]}
    assert watched["Rel"]["status"] == "released" and watched["Rel"]["released_at"] == rel["released_at"]
    # and Discord: not every player reached their goal, but everyone is done
    save_now(admin, gid)
    done = discord.wait_for("Everyone is done with")
    assert done["description"] == "1 of 2 players reached their goal, the others released their items."
    assert "Rel reached their goal" not in discord.titles()

    # a backup from before the release brings the slot back into play once the server has its save
    admin.post(f"/api/games/{gid}/stop")
    wait_state(admin, gid, "stopped")
    time.sleep(max(0.0, rel["released_at"] + 6 - time.time()))
    assert admin.post(f"/api/games/{gid}/backups/{before}/restore").status_code == 200
    assert admin.patch(f"/api/games/{gid}", json={"finished": False}).json()["finished_at"] is None
    admin.post(f"/api/games/{gid}/start")
    wait_state(admin, gid, "running")
    rel = wait_for(lambda: (s := slot_of(admin.get(f"/api/games/{gid}").json(), "Rel"))["released_at"] is None and s,
                   timeout=60, message="the release to be undone")
    assert rel["status"] != "released" and rel["checked"] < rel["locations"]
    admin.post(f"/api/games/{gid}/stop")
    admin.delete(f"/api/games/{gid}")


def test_a_game_that_is_over_has_a_recap(admin, make_user, discord):
    """Once everyone is done: how long it took, the items found and given away, the hints, the goals and the longest
    stretches without a check, on the game's page and in the message that everyone is done."""
    _ann_name, ann = make_user("ann")
    gid, _job = make_game(admin, names=("Giver", "Taker"), owners={"Giver": ann})
    assert ann.get(f"/api/games/{gid}/recap").status_code == 404  # not over yet
    admin.post(f"/api/games/{gid}/start")
    port = wait_state(admin, gid, "running")["port"]
    with APClient(port, "Giver", "ChecksFinder") as client:
        client.check(4)
        time.sleep(1)
    save_now(admin, gid)
    reach_goal(port, "Taker", "APQuest")  # release "auto": what was left in Taker's world goes out with the goal
    save_now(admin, gid)
    wait_for(lambda: slot_of(admin.get(f"/api/games/{gid}").json(), "Taker")["goal_at"], timeout=60, message="the goal")
    time.sleep(1)
    assert admin.post(f"/api/games/{gid}/command", json={"command": "/release Giver"}).status_code == 200
    game = wait_for(lambda: (g := admin.get(f"/api/games/{gid}").json())["finished_at"] and g, timeout=30,
                    message="the game to finish")
    save_now(admin, gid)

    r = ann.get(f"/api/games/{gid}/recap")
    assert r.status_code == 200, r.text
    recap = r.json()
    # every location was checked in the end, by playing or by a release
    placements = [p for player in ("Giver", "Taker")
                  for p in admin.get(f"/api/games/{gid}/spoiler", params={"player": player}).json()["items"] if p["location"]]
    assert recap["found"] == len(placements) == sum(s["locations"] for s in game["slots"] if s["type"] == 1)
    given = {}
    for p in placements:
        if p["finder"] != p["receiver"]:
            given[p["finder"]] = given.get(p["finder"], 0) + 1
    assert recap["for_others"] == sum(given.values())
    most = max(given.values())
    assert recap["generous"]["count"] == most and given[recap["generous"]["name"]] == most
    assert {p["name"]: p["for_others"] for p in recap["players"]} == {"Giver": given.get("Giver", 0), "Taker": given.get("Taker", 0)}
    assert recap["hints"] == sum(s["hints_used"] for s in game["slots"])
    assert recap["first_goal"]["name"] == "Taker" and recap["first_goal"]["after"] >= 0
    assert recap["last_goal"] is None  # one goal: the first is the last
    assert recap["duration"] > 0 and recap["race"] is False
    assert all(p["longest_wait"] is not None and p["longest_wait"] >= 0 for p in recap["players"])
    assert recap["slowest"] is None or recap["slowest"]["sphere"] > 1
    # the same in the message that everyone is done
    done = discord.wait_for("Everyone is done with")
    fields = {f["name"]: f["value"] for f in done["fields"]}
    assert fields["Items found"] == f"{recap['found']}, {recap['for_others']} of them for others"
    assert fields["Gave the others the most"] == f"{recap['generous']['name']}: {recap['generous']['count']}"
    assert fields["Hints used"] == str(recap["hints"]) and fields["First goal"].startswith("Taker after ")
    assert "Longest without a check" in fields
    admin.post(f"/api/games/{gid}/stop")
    admin.delete(f"/api/games/{gid}")


def test_moving_a_game_to_the_archive_stops_it_and_an_aborted_one_comes_back(admin, make_user):
    _name, ann = make_user("ann")
    before = admin.get("/api/system").json()
    gid, _job = make_game(admin, names=("Arch", "Ive"), owners={"Arch": ann})
    admin.post(f"/api/games/{gid}/start")
    wait_state(admin, gid, "running")
    system = admin.get("/api/system").json()  # the dashboard's "games running": running / not in the archive
    assert (system["running_games"], system["games"]) == (before["running_games"] + 1, before["games"] + 1)
    r = admin.post(f"/api/games/{gid}/archive", json={"archived": True})
    assert r.status_code == 200 and r.json()["outcome"] == "aborted" and r.json()["state"] == "stopped"
    assert r.json()["desired_state"] == "stopped"  # and it stays so after a restart of the manager
    assert r.json()["return_blocked"] is None  # aborted, on a version this server has
    system = admin.get("/api/system").json()  # a game in the archive counts neither way
    assert (system["running_games"], system["games"]) == (before["running_games"], before["games"])
    r = admin.post(f"/api/games/{gid}/archive", json={"archived": False})
    assert r.status_code == 200 and r.json()["finished_at"] is None and r.json()["state"] == "stopped"
    assert admin.get("/api/system").json()["games"] == before["games"] + 1
    admin.delete(f"/api/games/{gid}")


def test_a_game_played_before_the_history_is_archived_at_the_next_start(tmp_path):
    """After the update, games that already have a save get a first point where they stand, and finished ones go to
    the archive, without anyone having to start them."""
    from conftest import Server
    from helpers import upload_yaml, player_yaml, run_job
    server = Server(tmp_path / "data", ap=True)
    server.start()
    try:
        server.client().post("/api/auth/setup", json={"username": "admin", "password": "adminpass1",
                                                      "code": server.setup_code()})
        admin = server.client("admin", "adminpass1")
        ids = [upload_yaml(admin, name, player_yaml(name)).json()["created"][0]["id"] for name in ("Old", "Timer")]
        gid = run_job(admin, ids)["game_id"]
        admin.post(f"/api/games/{gid}/start")
        port = wait_state(admin, gid, "running")["port"]
        with APClient(port, "Old", "ChecksFinder") as client:
            client.check(2)
        reach_goal(port, "Old", "ChecksFinder")
        reach_goal(port, "Timer", "ChecksFinder")
        admin.post(f"/api/games/{gid}/stop")
        wait_state(admin, gid, "stopped")
    finally:
        server.stop()
    # what a database from before the history looks like
    conn = sqlite3.connect(tmp_path / "data" / "manager.sqlite3")
    conn.execute("DELETE FROM game_progress")
    conn.execute("UPDATE game_slots SET goal_at = NULL, goal_logged_at = NULL")
    conn.execute("UPDATE games SET play_started_at = NULL, finished_at = NULL")
    conn.commit()
    conn.close()

    server.start()
    try:
        admin = server.client("admin", "adminpass1")
        game = wait_for(lambda: (g := admin.get(f"/api/games/{gid}").json())["finished_at"] and g, timeout=60,
                        message="the catch-up")
        assert game["state"] == "stopped"
        h = history(admin, gid)
        # where things stood when recording began; when play began is not known
        assert h["play_started_at"] is None and h["recorded_from"] is not None
        # one point each, where they stood (reaching the goal released the rest of their locations: release "auto")
        assert {s["name"]: s["points"] for s in h["slots"]} == {s["name"]: [[h["recorded_from"], s["checked"]]]
                                                               for s in game["slots"]}
        assert all(s["checked"] == 25 for s in game["slots"])
        assert all(s["goal_at"] == h["recorded_from"] for s in h["slots"])
    finally:
        server.stop()


def test_releases_from_before_the_update_are_found_in_the_activity(tmp_path):
    """Slots released before the manager noted releases are marked at the next start, from the game's activity, and a
    game everyone is done with goes to the archive."""
    from conftest import Server
    from helpers import upload_yaml, player_yaml, run_job
    server = Server(tmp_path / "data", ap=True)
    server.start()
    try:
        server.client().post("/api/auth/setup", json={"username": "admin", "password": "adminpass1",
                                                      "code": server.setup_code()})
        admin = server.client("admin", "adminpass1")
        ids = [upload_yaml(admin, name, player_yaml(name)).json()["created"][0]["id"] for name in ("Gone", "Won")]
        gid = run_job(admin, ids)["game_id"]
        admin.post(f"/api/games/{gid}/start")
        port = wait_state(admin, gid, "running")["port"]
        reach_goal(port, "Won", "ChecksFinder")
        admin.post(f"/api/games/{gid}/command", json={"command": "/release Gone"})
        save_now(admin, gid)
        wait_for(lambda: last_checked(history(admin, gid), "Gone") == 25, timeout=60, message="the release in the history")
        released_at = slot_of(admin.get(f"/api/games/{gid}").json(), "Gone")["released_at"]
        assert released_at is not None
        admin.post(f"/api/games/{gid}/stop")
        wait_state(admin, gid, "stopped")
    finally:
        server.stop()
    # what the database of a manager that did not note releases looks like
    conn = sqlite3.connect(tmp_path / "data" / "manager.sqlite3")
    conn.execute("UPDATE game_slots SET released_at = NULL")
    conn.execute("UPDATE games SET finished_at = NULL")
    # with statuses left from before the manager cleared them for slots that are done (v27)
    conn.execute("UPDATE game_slots SET player_status = 'stuck', status_note = 'need a key', status_at = 1")
    conn.execute("DROP TABLE game_covers")  # (v28)
    conn.execute("PRAGMA user_version = 26")
    conn.commit()
    conn.close()

    server.start()
    try:
        admin = server.client("admin", "adminpass1")
        game = wait_for(lambda: (g := admin.get(f"/api/games/{gid}").json())["finished_at"] and g, timeout=60,
                        message="the catch-up")
        assert slot_of(game, "Gone")["released_at"] == released_at and slot_of(game, "Gone")["status"] == "released"
        assert slot_of(game, "Won")["released_at"] is None and game["outcome"] == "finished"
        # Won's went with the update, at its goal; Gone's once its release was found
        assert all(s["player_status"] is None and s["status_note"] is None for s in game["slots"])
        # finished when the last of them was done (a goal counts from the server's announcement, as in the history)
        won = next(s for s in history(admin, gid)["slots"] if s["name"] == "Won")
        assert game["finished_at"] == max(released_at, won["goal_at"])
    finally:
        server.stop()
