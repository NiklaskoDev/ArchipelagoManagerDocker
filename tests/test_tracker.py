"""The tracker: a slot's received items, its locations and its hints, read from the server's save."""
import json
import time

import pytest

from helpers import APClient, make_game, player_yaml, run_job, save_now, upload_yaml, wait_for, wait_state

pytestmark = pytest.mark.ap

CHECKS_FINDER_BASE = 81000  # ChecksFinder's locations are "Tile 1" (81000) to "Tile 25"


def tile(location: int) -> str:
    return f"Tile {location - CHECKS_FINDER_BASE + 1}"


def test_a_slots_tracker(admin, make_user):
    ann_name, ann = make_user("ann")
    _other_name, other = make_user("other")
    gid, _job = make_game(admin, names=("Trax", "Quill"), owners={"Trax": ann})
    slots = {s["name"]: s["slot"] for s in admin.get(f"/api/games/{gid}").json()["slots"]}
    url = f"/api/games/{gid}/slots/{slots['Trax']}/tracker"

    # before anyone played: everything still to check
    tracker = ann.get(url).json()
    assert (tracker["name"], tracker["game"], tracker["goal"]) == ("Trax", "ChecksFinder", False)
    assert tracker["items"] == [] and tracker["hints"] == []
    assert len(tracker["locations"]) == 25 and not any(loc["checked"] for loc in tracker["locations"])
    assert {loc["location"] for loc in tracker["locations"]} == {f"Tile {n}" for n in range(1, 26)}

    # a slot's tracker is for its owner and the admins
    assert other.get(url).status_code == 404
    assert ann.get(f"/api/games/{gid}/slots/{slots['Quill']}/tracker").status_code == 404
    assert admin.get(f"/api/games/{gid}/slots/{slots['Quill']}/tracker").json()["game"] == "APQuest"
    assert admin.get(f"/api/games/{gid}/slots/99/tracker").status_code == 404

    admin.post(f"/api/games/{gid}/start")
    port = wait_state(admin, gid, "running")["port"]
    log = lambda: [line["text"] for line in admin.get(f"/api/games/{gid}/log").json()["lines"]]  # noqa: E731
    with APClient(port, "Trax", "ChecksFinder") as client:
        first, hinted = client.missing[0], client.missing[1]
        client.ws.send(json.dumps([{"cmd": "LocationChecks", "locations": [first]}]))
        time.sleep(1)
        for command in ("/send Trax Map Width", f"/hint_location Trax {tile(hinted)}"):
            assert admin.post(f"/api/games/{gid}/command", json={"command": command}).status_code == 200
        wait_for(lambda: any(f"is at {tile(hinted)} in" in line for line in log()), timeout=15, message="the hint")
    save_now(admin, gid)

    tracker = ann.get(url).json()
    checked = {loc["location"] for loc in tracker["locations"] if loc["checked"]}
    assert checked == {tile(first)}
    # an item sent from the console comes from Archipelago itself (without the flags the multiworld gave it)
    # (the console's sending is not in the activity feed, so when it came is not known)
    assert {"item": "Map Width", "from": "Archipelago", "location": "Cheat Console", "flags": 0, "start": False,
            "at": None} in tracker["items"]
    hint = next(h for h in tracker["hints"] if h["location"] == tile(hinted))
    assert hint["finder"] == "Trax" and hint["in_my_world"] and not hint["found"]
    assert hint["receiver"] in ("Trax", "Quill") and hint["item"]

    # once the hinted location is checked, the hint shows as found
    with APClient(port, "Trax", "ChecksFinder") as client:
        client.ws.send(json.dumps([{"cmd": "LocationChecks", "locations": [hinted]}]))
        time.sleep(1)
    save_now(admin, gid)
    tracker = ann.get(url).json()
    assert next(h for h in tracker["hints"] if h["location"] == tile(hinted))["found"] is True
    assert sum(loc["checked"] for loc in tracker["locations"]) == 2
    admin.post(f"/api/games/{gid}/stop")
    admin.delete(f"/api/games/{gid}")


def test_the_sphere_tracker(admin, make_user):
    """Every location found so far by its logical sphere, for everyone who sees the game."""
    _ann_name, ann = make_user("ann")
    _other_name, other = make_user("other")
    gid, _job = make_game(admin, names=("Sph", "Ere"), owners={"Sph": ann})
    url = f"/api/games/{gid}/spheres"

    # before anyone played: the spheres with how many locations each player has in them, nothing found
    before = ann.get(url).json()
    assert before["recorded"] is True and before["version"] == "unsaved" and before["spheres"]
    assert all(s["found"] == [] and all(p["found"] == 0 for p in s["players"]) for s in before["spheres"])
    totals = {}
    for sphere in before["spheres"]:
        for player in sphere["players"]:
            totals[player["name"]] = totals.get(player["name"], 0) + player["total"]
    assert totals == {"Sph": 25, "Ere": totals["Ere"]} and totals["Ere"] > 0  # ChecksFinder has 25 locations
    # like the game's activity feed: not for those who do not see the game
    assert other.get(url).status_code == 404

    admin.post(f"/api/games/{gid}/start")
    port = wait_state(admin, gid, "running")["port"]
    with APClient(port, "Sph", "ChecksFinder") as client:
        checked = client.missing[:4]
        client.check(4)
    save_now(admin, gid)

    after = ann.get(url).json()
    assert after["version"] != "unsaved"
    found = [(number, c) for number, s in enumerate(after["spheres"], 1) for c in s["found"]]
    assert sorted(c["location"] for _n, c in found) == sorted(tile(location) for location in checked)
    for number, c in found:
        assert c["finder"] == "Sph" and c["game"] == "ChecksFinder" and c["receiver"] in ("Sph", "Ere") and c["item"]
        assert next(p for p in after["spheres"][number - 1]["players"] if p["name"] == "Sph")["found"] >= 1
    assert sum(p["found"] for s in after["spheres"] for p in s["players"]) == 4
    # what the browser has already comes back as unchanged while the save is the same
    assert ann.get(url, params={"known": after["version"]}).json() == {"version": after["version"], "unchanged": True}
    admin.post(f"/api/games/{gid}/stop")
    admin.delete(f"/api/games/{gid}")


def test_the_spoiler_search(admin, make_user):
    """Where the items lie, searched by name: for the administrators alone, read from the multiworld itself."""
    _ann_name, ann = make_user("ann")
    _org_name, organizer = make_user("org", role="organizer")
    # Spo starts with a Map Width; no spoiler log is needed
    spo = upload_yaml(ann, f"spo-{time.time_ns()}", "name: Spo\ngame: ChecksFinder\nChecksFinder:\n  start_inventory:\n    Map Width: 1\n")
    ler = upload_yaml(admin, f"ler-{time.time_ns()}", player_yaml("Ler", "APQuest"))
    gid = run_job(admin, [r.json()["created"][0]["id"] for r in (spo, ler)], spoiler=0)["game_id"]
    url = f"/api/games/{gid}/spoiler"

    # not for the players, nor for organizers
    assert ann.get(url, params={"q": "map"}).status_code == 403
    assert organizer.get(url, params={"q": "map"}).status_code == 403
    assert admin.get("/api/games/999999/spoiler").status_code == 404

    # without a search, how many items there are and whose, but none of them
    empty = admin.get(url).json()
    assert empty["players"] == ["Ler", "Spo"] and empty["total"] == 0 and empty["items"] == []
    assert empty["count"] >= 25  # at least ChecksFinder's 25 locations hold an item

    # by name, every word of it, in any case; the starting inventory first, as sphere 0
    widths = admin.get(url, params={"q": "WIDTH map"}).json()
    assert widths["total"] == len(widths["items"]) > 1
    start, *placed = widths["items"]
    assert start == {"item": "Map Width", "receiver": "Spo", "location": None, "finder": None, "flags": 0, "sphere": 0, "found": True}
    for c in placed:
        assert c["item"] == "Map Width" and c["receiver"] == "Spo" and c["finder"] in ("Spo", "Ler") and c["location"]
        assert c["found"] is False and (c["sphere"] is None or c["sphere"] >= 1)
    assert [c["sphere"] or 99 for c in placed] == sorted(c["sphere"] or 99 for c in placed)
    assert admin.get(url, params={"q": "no such item anywhere"}).json()["total"] == 0

    # a player's items: all of them together are every placed item
    every_item = []
    for name in empty["players"]:
        theirs = admin.get(url, params={"player": name}).json()
        assert theirs["total"] == len(theirs["items"]) and {c["receiver"] for c in theirs["items"]} == {name}
        every_item += theirs["items"]
    assert len(every_item) == empty["count"] and sum(c["location"] is None for c in every_item) == 1
    assert {c["location"] for c in every_item if c["finder"] == "Spo"} == {f"Tile {n}" for n in range(1, 26)}

    # found, once checked and saved
    admin.post(f"/api/games/{gid}/start")
    port = wait_state(admin, gid, "running")["port"]
    with APClient(port, "Spo", "ChecksFinder") as client:
        checked = client.missing[:3]
        client.check(3)
    save_now(admin, gid)
    found = [c for name in empty["players"] for c in admin.get(url, params={"player": name}).json()["items"]
             if c["found"] and c["location"]]
    assert sorted(c["location"] for c in found) == sorted(tile(location) for location in checked)
    assert all(c["finder"] == "Spo" for c in found)
    admin.post(f"/api/games/{gid}/stop")
    admin.delete(f"/api/games/{gid}")


def test_hint_points_and_release_and_collect(admin, make_user):
    """The tracker shows what the server's rules give a player, and the player releases and collects from the page."""
    _ann_name, ann = make_user("ann")
    _bob_name, bob = make_user("bob")
    gid, _job = make_game(admin, names=("Rel", "Col"), owners={"Rel": ann, "Col": bob})
    rules = {"release_mode": "goal", "collect_mode": "enabled", "hint_cost": 20, "location_check_points": 2}
    assert admin.patch(f"/api/games/{gid}", json={"options": rules}).status_code == 200
    slots = {s["name"]: s["slot"] for s in admin.get(f"/api/games/{gid}").json()["slots"]}
    url = f"/api/games/{gid}/slots/{slots['Rel']}"

    # before the server ran, from the game's settings: a hint costs 20% of the 25 locations
    tracker = ann.get(f"{url}/tracker").json()
    assert (tracker["hint_points"], tracker["hint_cost"], tracker["points_per_check"]) == (0, 5, 2)
    assert (tracker["release"], tracker["collect"]) == ("after_goal", "available")
    assert "server_rules" not in tracker
    # only the slot's player does this, and only while the server runs
    assert bob.post(f"{url}/action", json={"action": "release"}).status_code == 404
    assert admin.post(f"{url}/action", json={"action": "release"}).status_code == 404
    assert ann.post(f"{url}/action", json={"action": "everything"}).status_code == 400
    r = ann.post(f"{url}/action", json={"action": "collect"})
    assert r.status_code == 409 and "not running" in r.json()["detail"]

    admin.post(f"/api/games/{gid}/start")
    port = wait_state(admin, gid, "running")["port"]
    with APClient(port, "Rel", "ChecksFinder") as client:
        client.check(3)
    # spending a hint costs points
    assert ann.post(f"{url}/client", json={}).status_code == 200
    wait_for(lambda: ann.post(f"{url}/client", json={}).json()["state"] == "connected", timeout=30, message="connecting")
    assert ann.post(f"{url}/client/say", json={"text": "!hint Map Width"}).status_code == 200
    time.sleep(1)
    save_now(admin, gid)
    tracker = ann.get(f"{url}/tracker").json()
    assert tracker["hints_used"] == 1 and tracker["hint_points"] == 2 * 3 - 5

    # the server has the last word: !release only after the goal here
    r = ann.post(f"{url}/action", json={"action": "release"})
    assert r.status_code == 200 and r.json()["done"] is False and "beaten the game" in r.json()["message"]
    # !collect any time: everything of Rel's that was still somewhere comes to Rel
    assert tracker["items_left"] > 0
    r = ann.post(f"{url}/action", json={"action": "collect"})
    assert r.status_code == 200 and r.json()["done"] is True, r.text
    tracker = wait_for(lambda: (x := ann.get(f"{url}/tracker").json())["collect"] == "done" and x, timeout=30,
                       message="the collect in the save")
    assert tracker["items_left"] == 0

    # after the goal, !release sends the rest of Rel's world to its players
    with APClient(port, "Rel", "ChecksFinder") as client:
        client.ws.send(json.dumps([{"cmd": "StatusUpdate", "status": 30}]))
        time.sleep(1)
    save_now(admin, gid)
    assert ann.get(f"{url}/tracker").json()["release"] == "available"
    r = ann.post(f"{url}/action", json={"action": "release"})
    assert r.status_code == 200 and r.json()["done"] is True and "released" in r.json()["message"]
    tracker = wait_for(lambda: (x := ann.get(f"{url}/tracker").json())["release"] == "done" and x, timeout=30,
                       message="the release in the save")
    assert all(location["checked"] for location in tracker["locations"])

    # rules changed while the server runs show once it saved: free hints now
    rules = {"release_mode": "disabled", "hint_cost": 0}
    assert admin.patch(f"/api/games/{gid}", json={"options": rules}).status_code == 200
    save_now(admin, gid)
    tracker = ann.get(f"{url}/tracker").json()
    assert (tracker["hint_cost"], tracker["hint_points"]) == (0, 2 * 25)
    # a player without a text client open gets connected for the button; the server refuses what its rules forbid
    r = bob.post(f"/api/games/{gid}/slots/{slots['Col']}/action", json={"action": "release"})
    assert r.status_code == 200 and r.json()["done"] is False and "disabled" in r.json()["message"]
    admin.post(f"/api/games/{gid}/stop")
    admin.delete(f"/api/games/{gid}")


def test_a_player_marks_the_hints_for_their_items(admin, make_user):
    """Priority, no priority or avoid: the receiver of a hint marks it on the tracker, and the player in whose world the
    item is sees it as well."""
    _ann_name, ann = make_user("ann")
    _bob_name, bob = make_user("bob")
    gid, _job = make_game(admin, names=("Mark", "Seek"), owners={"Mark": ann, "Seek": bob})
    slots = {s["name"]: s["slot"] for s in admin.get(f"/api/games/{gid}").json()["slots"]}
    url = f"/api/games/{gid}/slots/{slots['Mark']}"

    admin.post(f"/api/games/{gid}/start")
    wait_state(admin, gid, "running")
    log = lambda: [line["text"] for line in admin.get(f"/api/games/{gid}/log").json()["lines"]]  # noqa: E731
    assert admin.post(f"/api/games/{gid}/command", json={"command": "/hint Mark Map Width"}).status_code == 200
    wait_for(lambda: any("Map Width is at" in line for line in log()), timeout=15, message="the hint")
    save_now(admin, gid)
    hints = ann.get(f"{url}/tracker").json()["hints"]
    hint = next(h for h in hints if h["for_me"] and not h["found"])
    assert hint["finder_slot"] in slots.values() and hint["location_id"] > 0
    hint_url = f"{url}/hints/{hint['finder_slot']}/{hint['location_id']}"

    # the manager connects as the player, if no text client is open, and the save has it right away
    for status in (20, 30):
        r = ann.put(hint_url, json={"status": status})
        assert r.status_code == 200 and r.json() == {"status": status}, r.text
        mine = wait_for(lambda s=status: next((h for h in ann.get(f"{url}/tracker").json()["hints"]
                                               if h["location_id"] == hint["location_id"] and h["status"] == s), None),
                        timeout=15, message="the status in the save")
        assert mine["for_me"]
    if hint["finder_slot"] == slots["Seek"]:
        theirs = bob.get(f"/api/games/{gid}/slots/{slots['Seek']}/tracker").json()["hints"]
        assert next(h for h in theirs if h["location_id"] == hint["location_id"])["status"] == 30

    # only the receiver marks a hint: the server refuses anyone else, and the manager talks only for a slot's own player
    r = bob.put(f"/api/games/{gid}/slots/{slots['Seek']}/hints/{hint['finder_slot']}/{hint['location_id']}", json={"status": 20})
    assert r.status_code == 409 and "No Permission" in r.json()["detail"], r.text
    assert admin.put(hint_url, json={"status": 20}).status_code == 404
    assert ann.put(hint_url, json={"status": 40}).status_code == 400  # found is up to the server
    # a location of the same world that holds no hint: the seed decides where the hinted items are, so not a fixed one
    no_hint = max(h["location_id"] for h in hints if h["finder_slot"] == hint["finder_slot"]) + 1
    assert ann.put(f"{url}/hints/{hint['finder_slot']}/{no_hint}", json={"status": 30}).status_code == 404

    admin.post(f"/api/games/{gid}/stop")
    wait_state(admin, gid, "stopped")
    r = ann.put(hint_url, json={"status": 10})
    assert r.status_code == 409 and "not running" in r.json()["detail"]
    admin.delete(f"/api/games/{gid}")
