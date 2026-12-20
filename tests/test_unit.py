"""Pure unit tests: no server, no Archipelago."""
import asyncio
import json
import logging
import re
import time
import zipfile
from pathlib import Path

import pytest

from archipelago_manager.archipelago import apbridge
from archipelago_manager.configs import configstore, yamlform, yamlinfo
from archipelago_manager.core import ics, settings
from archipelago_manager.core.config import CONFIG
from archipelago_manager.generation.jobs import _player_file_errors, _summarize_failure
from archipelago_manager.games.rooms import slot_rules
from archipelago_manager.routes.apworlds import InvalidAPWorld, inspect_apworld
from archipelago_manager.games.gamestore import classify
from archipelago_manager.core.security import client_address, hash_password, verify_password, LoginThrottle
from archipelago_manager.games.textclient import Session, concerns_me, render


class TestYamlInfo:
    def test_single_player(self):
        info = yamlinfo.analyze("name: Alice\ngame: Zillion\nZillion: {}\n", "alice")
        assert info.player_names == ["Alice"]
        assert info.games == ["Zillion"]
        assert info.warnings == [] and info.problems == []

    def test_missing_game_section_is_a_problem_the_generator_would_hit(self):
        info = yamlinfo.analyze("name: Alice\ngame: Zillion\n", "alice")
        assert len(info.problems) == 1 and "Zillion:" in info.problems[0]
        assert info.problems[0] in info.warnings  # shown to the user when saving
        # a section that is not a mapping (e.g. an empty "Zillion:" which YAML reads as null) counts as missing too
        assert yamlinfo.analyze("name: A\ngame: Zillion\nZillion:\n", "x").problems

    def test_bom_and_description(self):
        info = yamlinfo.analyze("\ufeffname: Bob\ndescription: my run\ngame: Zillion\n", "bob")
        assert info.player_names == ["Bob"] and info.description == "my run"

    def test_multiple_documents_and_weighted_games(self):
        text = "name: A\ngame:\n  Zillion: 50\n  Timespinner: 50\n  Gone: 0\n---\nname: B\ngame: Zillion\nZillion: {}\n"
        info = yamlinfo.analyze(text, "x")
        assert info.player_names == ["A", "B"]
        assert info.games == ["Timespinner", "Zillion"]  # weight 0 can never be rolled

    def test_missing_name_uses_file_stem_like_the_generator(self):
        info = yamlinfo.analyze("game: Zillion\n", "my_file")
        assert info.player_names == ["my_file"]
        assert any("file name" in w for w in info.warnings)

    def test_name_is_truncated_to_16_characters(self):
        info = yamlinfo.analyze("name: ABCDEFGHIJKLMNOPQRSTUVWXYZ\ngame: Zillion\n", "x")
        assert info.player_names == ["ABCDEFGHIJKLMNOP"]
        assert any("shortened" in w for w in info.warnings)

    @pytest.mark.parametrize("name", ["Player{number}", "P{PLAYER}", "Name%number%"])
    def test_placeholder_names_are_not_predictable(self, name):
        info = yamlinfo.analyze(f"name: {name}\ngame: Zillion\n", "x")
        assert info.player_names == []

    @pytest.mark.parametrize("name, expected", [("'%%'", "%"), ("a%%b", "a%b"), ("100%% run", "100% run"),
                                                ("x%%number%%", "x%number%")])
    def test_a_double_percent_is_one_as_in_the_generator(self, name, expected):
        # Generate.handle_name turns %% into %; slots are matched to their owners by the name it makes
        assert yamlinfo.analyze(f"name: {name}\ngame: Zillion\n", "x").player_names == [expected]

    @pytest.mark.parametrize("name, warning", [('"\\u200b\\u200b"', "no visible characters"), ('"\\u202eabc"', "direction"),
                                               ('"★★★"', None), ('"名前"', None), ('"!!!"', None)])
    def test_names_that_read_differently_are_pointed_out(self, name, warning):
        info = yamlinfo.analyze(f"name: {name}\ngame: Zillion\nZillion: {{}}\n", "x")
        assert info.player_names and info.problems == []  # Archipelago takes them; the player is told
        found = [w for w in info.warnings if "player name" in w]
        assert (warning in found[0]) if warning else not found, found

    @pytest.mark.parametrize("text, message", [
        ("name: x\n", "no 'game'"),
        ("game: [unclosed\n", "Invalid YAML"),
        ("name: a\nname: b\ngame: Zillion\n", "duplicate key"),
        ("- just\n- a list\n", "mapping"),
        ("meta_description: hi\n", "meta.yaml"),
        ("", "no player settings"),
        ("game:\n  Zillion: 0\n", "weight 0"),
        ("name: [1]\ngame: Zillion\n", "must be text"),
    ])
    def test_rejects_unusable_files(self, text, message):
        with pytest.raises(yamlinfo.YamlError, match=message):
            yamlinfo.analyze(text, "x")

    def test_rejects_binary_and_huge_files(self):
        with pytest.raises(yamlinfo.YamlError):
            yamlinfo.decode_text(b"\xff\xfe\x00bad")
        with pytest.raises(yamlinfo.YamlError, match="too large"):
            yamlinfo.decode_text(b"x" * (yamlinfo.MAX_YAML_BYTES + 1))

    def test_aliases_may_repeat_a_file_only_so_much(self):
        def nested(levels: int) -> str:  # each level repeats the one before nine times
            lines = ["name: A", "game: Zillion", "Zillion: {}", "x0: &a0 [lol, lol, lol, lol, lol, lol, lol, lol, lol]"]
            lines += [f"x{i}: &a{i} [{', '.join([f'*a{i - 1}'] * 9)}]" for i in range(1, levels + 1)]
            return "\n".join([*lines, f"description: *a{levels}"]) + "\n"

        assert yamlinfo.analyze(nested(3), "x").games == ["Zillion"]
        # 400 bytes that would be gigabytes once something prints or copies them
        for levels in (5, 9):
            with pytest.raises(yamlinfo.YamlError, match="repeat too much"):
                yamlinfo.analyze(nested(levels), "x")
        with pytest.raises(yamlinfo.YamlError, match="inside what it repeats"):
            yamlinfo.analyze("name: A\ngame: Zillion\nZillion: &z {again: *z}\n", "x")
        # an anchor used the way people do, to share options
        info = yamlinfo.analyze("name: A\ngame: Zillion\nshared: &s {skill: hard}\nZillion: *s\n", "x")
        assert info.problems == []
        with pytest.raises(yamlinfo.YamlError, match="Invalid YAML"):
            yamlinfo.analyze("name: A\ngame: Zillion\nZillion: *\n", "x")

    @pytest.mark.parametrize("raw, expected", [
        ("../../etc/passwd", "passwd"), ("a b.yaml", "a b.yaml"), ("we<ird>*.txt", "we_ird_.txt"),
        ("C:\\temp\\x.yaml", "x.yaml"), ("...", "file"), ("", "file"),
        # letters of every language stay; é typed as e + ´ becomes é; symbols alone leave nothing to call it by
        ("Ölfeld.yaml", "Ölfeld.yaml"), ("名前.yaml", "名前.yaml"), ("Ame\u0301thyste", "Améthyste"), ("★★★", "file"),
        ("🎮 \u202e", "file"),
    ])
    def test_safe_filename(self, raw, expected):
        assert yamlinfo.safe_filename(raw) == expected

    def test_discord_text_keeps_names_to_themselves(self):
        from archipelago_manager.notify import md
        assert md("**x**") == "\\*\\*x\\*\\*" and md("Ölfeld") == "Ölfeld"
        assert md("\u202eabc") == "\u2068\u202eabc\u2069"  # cannot turn the rest of the message around

    @pytest.mark.parametrize("raw, expected", [
        ("Ölfeld.yaml", "Ölfeld.yaml"), ("名前", "名前.yaml"), ("★★★.yaml", "config.yaml"), ("....yaml", "config.yaml"),
        ("🎮.yml", "config.yml"), ("<b>.YAML", "_b_.YAML"), ("", "config.yaml"), ("notes.txt", "notes.txt.yaml"),
    ])
    def test_config_names(self, raw, expected):
        assert configstore.normalize_name(raw) == expected


class TestServerOptions:
    def test_defaults_roundtrip(self):
        assert settings.clean_server_options({}) == settings.DEFAULT_SERVER_OPTIONS

    def test_overrides_merge_over_base(self):
        base = settings.clean_server_options({"hint_cost": 50})
        assert settings.clean_server_options({"release_mode": "goal"}, base=base)["hint_cost"] == 50

    @pytest.mark.parametrize("bad", [
        {"nope": 1}, {"hint_cost": -1}, {"hint_cost": 101}, {"hint_cost": "10"}, {"hint_cost": True},
        {"release_mode": "sometimes"}, {"remaining_mode": "auto"}, {"compatibility": 5}, {"disable_item_cheat": "yes"},
        {"auto_shutdown_minutes": 10 ** 9},
    ])
    def test_rejects_bad_values(self, bad):
        with pytest.raises(settings.SettingsError):
            settings.clean_server_options(bad)


class TestSecurity:
    def test_password_hashing(self):
        stored = hash_password("correct horse")
        assert stored != "correct horse" and stored.startswith("scrypt$")
        assert verify_password("correct horse", stored)
        assert not verify_password("wrong", stored)
        assert hash_password("correct horse") != stored  # salted

    @pytest.mark.parametrize("garbage", ["", "plain", "scrypt$1$2", "md5$a$b$c$d$e", "scrypt$x$y$z$!!$!!"])
    def test_verify_never_raises_on_garbage(self, garbage):
        assert verify_password("x", garbage) is False

    def test_login_throttle(self):
        throttle = LoginThrottle(limit=3, window=60)
        for _ in range(3):
            assert not throttle.blocked("ip|user")
            throttle.fail("ip|user")
        assert throttle.blocked("ip|user")
        assert not throttle.blocked("other")
        throttle.clear("ip|user")
        assert not throttle.blocked("ip|user")

    @pytest.mark.parametrize("host, counted_as", [
        ("192.0.2.7", "192.0.2.7"),
        # every address of a home connection's IPv6 network counts as one, so hopping between them buys no guesses
        ("2001:db8:1:2:aaaa::1", "2001:db8:1:2::/64"), ("2001:db8:1:2:ffff:ffff:ffff:ffff", "2001:db8:1:2::/64"),
        ("2001:db8:1:3::1", "2001:db8:1:3::/64"),
        ("::ffff:192.0.2.7", "192.0.2.7"),  # IPv4 by way of an IPv6 socket
        ("testclient", "testclient"),
    ])
    def test_failed_attempts_are_counted_per_address_or_ipv6_network(self, host, counted_as):
        from starlette.requests import Request
        assert client_address(Request({"type": "http", "client": (host, 50000)})) == counted_as


class TestClassify:
    @pytest.mark.parametrize("name, kind, slot", [
        ("AP_123_P1_Alice.apz5", "patch", 1),
        ("AP_123_P12_Some_Name.apmc", "patch", 12),
        ("AP_123_Spoiler.txt", "spoiler", None),
        ("AP_123.archipelago", "multidata", None),
        ("alice.yaml", "yaml", None),
        ("player.YML", "yaml", None),
        ("README.txt", "other", None),
    ])
    def test_classify(self, name, kind, slot):
        assert classify(name) == (kind, slot)


class TestBaseRomMessages:
    TRACEBACK = ["Traceback (most recent call last):", '  File "Generate.py", line 1, in <module>']

    def test_a_missing_rom_says_which_file_goes_where(self):
        error = _summarize_failure(self.TRACEBACK + [
            "FileNotFoundError: Zelda no Densetsu - Kamigami no Triforce (Japan).sfc does not exist, but "
            "ALTTPSettings.rom_file is required", "Press enter to close."])
        first, rest = error.split("\n", 1)
        assert first.startswith("A file needed to generate is missing on the server.")
        assert '"Zelda no Densetsu - Kamigami no Triforce (Japan).sfc" into ' in first
        assert "FileNotFoundError" in rest  # the generator's own words stay below

    def test_a_wrong_rom_is_called_the_wrong_version(self):
        error = _summarize_failure(self.TRACEBACK + [
            "Exception: Supplied Base Rom does not match known MD5 for NA (1.0) release. Get the correct game and "
            "version, then dump it"])
        assert error.startswith("The base ROM on the server is not the version the game needs.")

    def test_other_failures_are_left_alone(self):
        error = _summarize_failure(["ValueError: player_sprite: banana is not a valid choice"])
        assert error == "ValueError: player_sprite: banana is not a valid choice"

    def test_files_in_the_data_folder_are_shown_relative_to_it(self):
        inside = apbridge.describe_file(CONFIG.data_dir / "ap-data" / "Archipelago" / "Game (USA).sfc")
        assert inside == {"file": "Game (USA).sfc", "folder": "ap-data/Archipelago", "in_data_dir": True}
        assert apbridge.file_location_text(inside) == '"Game (USA).sfc" into ap-data/Archipelago/ in the data folder'
        outside = apbridge.describe_file("/opt/archipelago/Game (USA).sfc")
        assert apbridge.file_location_text(outside) == '"Game (USA).sfc" into /opt/archipelago/'


class TestPlayerFileErrors:
    def test_each_file_gets_the_causes_listed_under_it(self):
        lines = [
            "ValueError: Encountered 2 error(s) in player files. See logs for full tracebacks.",
            "",
            "1. File Alice.yaml document #1 (with name: Alice) is invalid. Please fix your yaml.",
            "KeyError: 'Could not find option \"banana\" for \"PlayerSprite\"'",
            " Which caused: Options.OptionError: Error generating option player_sprite in APQuest",
            "",
            "2. File /data/jobs/3/Players/Bob-2.yaml is invalid. Please fix your yaml.",
            "Press enter to close.Exception ignored in atexit callback: <built-in function input>",
            "EOFError: EOF when reading a line",
        ]
        assert _player_file_errors(lines) == {
            "Alice.yaml": "KeyError: 'Could not find option \"banana\" for \"PlayerSprite\"'\n"
                          "Which caused: Options.OptionError: Error generating option player_sprite in APQuest",
            # nothing listed under it: the line naming the file is all there is
            "Bob-2.yaml": "2. File /data/jobs/3/Players/Bob-2.yaml is invalid. Please fix your yaml.",
        }

    def test_failures_of_the_whole_multiworld_name_no_file(self):
        assert _player_file_errors(["Exception: Game appears as unbeatable. Aborting."]) == {}


class TestRomPlaces:
    def test_roms_are_only_written_inside_the_data_folder(self):
        from fastapi import HTTPException
        from archipelago_manager.routes.roms import _writable
        inside = CONFIG.data_dir / "ap-data" / "Archipelago" / "Game (USA).sfc"
        assert _writable({"game": "G", "path": str(inside)}) == inside.resolve()
        for outside in ("/etc/game.sfc", str(CONFIG.data_dir / ".." / "elsewhere" / "game.sfc")):
            with pytest.raises(HTTPException) as e:
                _writable({"game": "G", "path": outside})
            assert e.value.status_code == 409 and "outside the data folder" in e.value.detail


class TestTextClientMessages:
    def test_messages_are_shown_as_archipelago_shows_them(self):
        session = Session(game_id=1, slot=1, user_id=1)
        session.players = {1: "Me", 2: "You"}
        session.slot_games = {1: "A", 2: "B"}
        session.names = {"A": ({10: "Sword"}, {20: "Cave"}), "B": ({11: "Bomb"}, {21: "Tower"}),
                         "Archipelago": ({}, {-2: "Cheat Console"})}
        data = [{"type": "player_id", "text": "2"}, {"text": " sent "},
                {"type": "item_id", "text": "10", "player": 1, "flags": 1}, {"text": " to "},
                {"type": "player_id", "text": "1"}, {"text": " ("}, {"type": "location_id", "text": "21", "player": 2},
                {"text": ")"}]
        assert render(session, data) == [
            {"text": "You", "kind": "player", "me": False}, {"text": " sent "},
            {"text": "Sword", "kind": "item", "item": "progression"}, {"text": " to "},
            {"text": "Me", "kind": "player", "me": True}, {"text": " ("}, {"text": "Tower", "kind": "location"},
            {"text": ")"}]
        assert concerns_me(session, {"type": "ItemSend", "data": data, "receiving": 1})
        assert not concerns_me(session, {"type": "ItemSend", "data": [{"type": "player_id", "text": "2"}],
                                         "receiving": 2, "item": {"player": 2}})
        # the server's own slot 0 hands out items from the "Archipelago" game
        assert render(session, [{"type": "location_id", "text": "-2", "player": 0}]) == [
            {"text": "Cheat Console", "kind": "location"}]
        assert render(session, [{"type": "item_id", "text": "99", "player": 2, "flags": 4},
                                {"type": "hint_status", "text": "(found)", "hint_status": 40},
                                {"type": "color", "text": "x", "color": "red"}, "junk"]) == [
            {"text": "Unknown item", "kind": "item", "item": "trap"},
            {"text": "(found)", "kind": "hint_status", "status": 40}, {"text": "x", "kind": "color", "color": "red"}]
        assert json.dumps(render(session, [])) == "[]"


class TestYamlForm:
    """The options form's reading and writing, with a made-up game described the way ap_helper.py describes one."""
    SCHEMA = {"game": "G", "presets": {}, "items": ["Sword", "Shield"], "item_groups": ["Weapons"], "locations": [],
              "location_groups": [], "groups": [{"name": "Game Options", "collapsed": False, "options": [
                  {"key": "mode", "label": "Mode", "type": "choice", "choices": [["easy", "Easy", 0], ["hard", "Hard", 1]],
                   "aliases": {"on": "hard"}, "random": True, "default": "easy"},
                  {"key": "boss", "label": "Boss", "type": "text_choice", "choices": [["none", "None", 0]], "aliases": {},
                   "random": True, "default": "none"},
                  {"key": "size", "label": "Size", "type": "range", "min": 1, "max": 10, "named": [["unlimited", -1]],
                   "random": True, "default": 5},
                  {"key": "fast", "label": "Fast", "type": "toggle", "random": True, "default": False},
                  {"key": "seed", "label": "Seed", "type": "text", "random": False, "default": ""},
                  {"key": "traps", "label": "Traps", "type": "counter", "keys": ["Bee", "Ice"], "min": 0, "max": None,
                   "random": False, "default": {}},
                  {"key": "local_items", "label": "Local Items", "type": "set", "names": "items", "groups": True,
                   "random": False, "default": []},
              ]}]}

    def read(self, key, value):
        doc = {"name": "P", "game": "G", "G": {key: value}}
        return yamlform.form_state(doc, "G", self.SCHEMA)["options"][key]

    @pytest.mark.parametrize("key,raw,expected", [
        ("mode", {"easy": 0, "hard": 50}, {"value": "hard"}),  # the one value the weights can roll
        ("mode", {"easy": 1, "hard": 1}, {"kept": "{easy: 1, hard: 1}"}),
        ("mode", "on", {"value": "hard"}),  # an alias
        ("mode", 1, {"value": "hard"}),  # the choice's number
        ("mode", "Random", {"random": True}),
        ("mode", "medium", {"kept": "medium"}),
        ("boss", "Moldorm", {"value": "Moldorm"}),  # a text of one's own
        ("size", "high", {"value": 10}),
        ("size", "unlimited", {"value": -1}),
        ("size", "7", {"value": 7}),
        ("size", 11, {"kept": "11"}),
        ("size", "random-range-2-4", {"kept": "random-range-2-4"}),
        ("fast", "yes", {"value": True}),
        ("fast", {"false": 50, "true": 0}, {"value": False}),
        ("seed", "random", {"value": "random"}),  # for text, just a word
        ("traps", {"Bee": 2}, {"value": {"Bee": 2}}),
        ("traps", {"Wasp": 1}, {"kept": "{Wasp: 1}"}),
        ("local_items", ["Weapons", "Shield"], {"value": ["Weapons", "Shield"]}),
        ("local_items", ["Bow"], {"kept": "[Bow]"}),
    ])
    def test_reading(self, key, raw, expected):
        assert self.read(key, raw) == expected

    def test_writing_keeps_the_rest_of_the_file(self):
        text = "# a comment\nname: Old\ngame: G\nrequires: {version: 0.6.0}\nG:\n  mode: {easy: 1, hard: 1}\n  extra: 3\n"
        written = yamlform.write(text, "G", self.SCHEMA, name="New", description="d",
                                 values={"size": -1, "local_items": ["Sword", "Sword"], "traps": {"Bee": 0}})
        assert written == ("name: New\ndescription: d\ngame: G\nrequires:\n  version: 0.6.0\nG:\n"
                           "  mode:\n    easy: 1\n    hard: 1\n  extra: 3\n  size: -1\n  local_items:\n  - Sword\n"
                           "  traps:\n    Bee: 0\n")

    @pytest.mark.parametrize("values", [{"mode": "medium"}, {"mode": ["easy"]}, {"size": 0}, {"fast": "yes"},
                                        {"seed": "random", "local_items": ["Bow"]}, {"traps": {"Bee": -1}},
                                        {"unknown": 1}])
    def test_values_the_options_do_not_take_are_refused(self, values):
        with pytest.raises(yamlform.FormError):
            yamlform.write(None, "G", self.SCHEMA, name="P", description="", values=values)

    def test_files_the_form_cannot_edit(self):
        for text in ("name: A\ngame: G\n---\nname: B\ngame: G\n", "game: {G: 1, H: 1}\n", "- a list\n", "name: {A: 1, B: 1}\ngame: G\n"):
            with pytest.raises(yamlform.NoFormError):
                yamlform.single_player(text)


def test_a_copied_config_gets_the_new_player_name_and_keeps_the_rest():
    name = lambda text: yamlinfo.load_documents(yamlinfo.with_player_name(text, "Ann"))[0]["name"]  # noqa: E731
    original = "# my settings\nname: Alice # me\ngame: ChecksFinder\nChecksFinder: {}\n"
    copied = yamlinfo.with_player_name(original, "Ann")
    assert copied == '# my settings\nname: "Ann"\ngame: ChecksFinder\nChecksFinder: {}\n'
    # no name yet, also after a document marker; a "name" inside the game's options is not the player name
    assert name("---\ngame: A\nA: {}\n") == "Ann"
    assert yamlinfo.with_player_name("game: A\nA:\n  name: inner\n", "Ann").startswith('name: "Ann"\ngame: A')
    assert name("name: {Alice: 1, Bob: 1}\ngame: A\nA: {}\n") == "Ann"
    # names that are not safe to write, files where it cannot be done
    for bad in ("", "x" * 17, "{player}", "Ann%number%", "a\tb"):
        with pytest.raises(yamlinfo.YamlError):
            yamlinfo.with_player_name(original, bad)
    with pytest.raises(yamlinfo.YamlError, match="several players"):
        yamlinfo.with_player_name("name: a\ngame: A\nA: {}\n---\nname: b\ngame: A\nA: {}\n", "Ann")
    with pytest.raises(yamlinfo.YamlError, match="could not be set"):
        yamlinfo.with_player_name("name: >\n  Long\n  Name\ngame: A\nA: {}\n", "Ann")
    # what a name looks like in the file does not change what it is
    assert name(original.replace("Alice", '"Al: ice"')) == "Ann"
    assert yamlinfo.load_documents(yamlinfo.with_player_name(original, "Ä ö: \"x\""))[0]["name"] == 'Ä ö: "x"'


def test_what_the_rules_give_a_slot():
    def tracker(checked=0, total=25, goal=False, hints_used=0, items_left=5):
        return {"locations": [{"checked": i < checked} for i in range(total)], "goal": goal, "hints_used": hints_used,
                "items_left": items_left}
    options = {"hint_cost": 10, "location_check_points": 1, "release_mode": "goal", "collect_mode": "auto"}
    rules = slot_rules(tracker(checked=4, hints_used=1), options)
    # a hint costs 10% of 25 locations (rounded down, at least 1); every check earns one point
    assert (rules["hint_points"], rules["hint_cost"], rules["points_per_check"]) == (4 - 2, 2, 1)
    assert (rules["release"], rules["collect"]) == ("after_goal", "automatic")
    assert slot_rules(tracker(total=5), options)["hint_cost"] == 1
    assert slot_rules(tracker(), {**options, "hint_cost": 0})["hint_cost"] == 0
    # at the goal, both are the player's to use; nothing left means nothing to do
    rules = slot_rules(tracker(checked=3, goal=True), options)
    assert (rules["release"], rules["collect"]) == ("available", "available")
    rules = slot_rules(tracker(checked=25, goal=True, items_left=0), options)
    assert (rules["release"], rules["collect"]) == ("done", "done")
    # enabled and auto-enabled work any time; disabled never
    for mode, expected in (("enabled", "available"), ("auto-enabled", "available"), ("disabled", "disabled")):
        assert slot_rules(tracker(), {**options, "release_mode": mode})["release"] == expected


def test_race_times_read_like_a_stopwatch():
    from archipelago_manager.notify import race_time
    assert [race_time(s) for s in (0, 9.9, 75, 3600, 3600 * 26 + 61, -5)] == ["0:00", "0:09", "1:15", "1:00:00",
                                                                              "26:01:01", "0:00"]


def test_the_activity_feed_keeps_what_players_see(tmp_path, monkeypatch):
    from archipelago_manager.games import activity
    parse = activity.parse
    assert parse("Notice (all): Old (Team #1) playing ChecksFinder has joined. Client(0.6.8), ['AP'].") == \
        {"kind": "join", "player": "Old", "game": "ChecksFinder"}
    assert parse("(Team #1) Old sent Key to the Castle to Bob (Room (2))") == \
        {"kind": "item", "finder": "Old", "item": "Key to the Castle", "receiver": "Bob", "location": "Room (2)"}
    assert parse("Notice (Team #1): [Hint]: Trax's Map Width is at Tile 10 in Quill's World at Cave. (found)") == \
        {"kind": "hint", "receiver": "Trax", "item": "Map Width", "location": "Tile 10", "finder": "Quill",
         "entrance": "Cave", "status": "found"}
    assert parse("Notice (all): Ann: hello: there") == {"kind": "chat", "player": "Ann", "text": "hello: there"}
    assert parse("Notice (all): [Server]: GO") == {"kind": "server", "text": "GO"}
    assert parse("Notice (all): Al (Ann) (Team #1) has completed their goal.") == {"kind": "goal", "player": "Al (Ann)"}
    # text clients and trackers stop viewing or tracking (the manager counts who is connected from these)
    assert parse("Notice (all): Ann (Team #1) has stopped viewing the game. Client(0.6.8), ['TextOnly'].") == \
        {"kind": "part", "player": "Ann"}
    # chat that imitates the server's lines is chat
    assert parse("Notice (all): Ann: Bob (Team #1) has left the game. Client(0.6.8), ['AP'].") == \
        {"kind": "chat", "player": "Ann", "text": "Bob (Team #1) has left the game. Client(0.6.8), ['AP']."}
    assert parse("Notice (all): Ann: Bob (Team #1) has completed their goal.")["kind"] == "chat"
    # remote administration, cheats, answers to one client and the server's own lines are not shown
    for line in ("Notice (all): Ann: !admin login ****", "Notice (all): Ann: !ADMIN /send Ann X",
                 'Notice (all): Cheat console: sending "X" to Ann', "Notice (Player Ann in team 1): You have 3 points",
                 "Set option password to ********", "> /send Ann X", "Hosting game at 0.0.0.0:38281"):
        assert parse(line) is None, line

    # kept with the game, and read back after a restart
    game_id = 987654321
    monkeypatch.setattr(activity, "_path", lambda _game_id: tmp_path / "activity.jsonl")  # not in the data folder
    try:
        activity.note(game_id, "Notice (all): Ann: first")
        activity.note(game_id, "Set option password to ********")
        activity.note(game_id, "Notice (all): Ann: second")
        activity.forget(game_id)
        kept = activity.entries(game_id)
        assert [(e["seq"], e["text"]) for e in kept["entries"]] == [(1, "first"), (2, "second")] and kept["last"] == 2
        assert [e["text"] for e in activity.entries(game_id, after=1)["entries"]] == ["second"]
    finally:
        activity.forget(game_id)


def test_the_feed_knows_when_each_received_item_was_sent(tmp_path, monkeypatch):
    """For the tracker: (finder, location) -> time per receiver, from both of the feed's files and what comes after."""
    from archipelago_manager.games import activity
    game_id = 987654322
    monkeypatch.setattr(activity, "_path", lambda _game_id: tmp_path / "activity.jsonl")
    older = {"seq": 1, "at": 100.0, "kind": "item", "finder": "Old", "item": "Key", "receiver": "Bob", "location": "Room (2)"}
    newer = [{"seq": 2, "at": 200.0, "kind": "chat", "player": "Bob", "text": '"kind": "item"'},
             {"seq": 3, "at": 300.0, "kind": "item", "finder": "Bob", "item": "Map", "receiver": "Bob", "location": "Cave"},
             {"seq": 4, "at": 400.0, "kind": "item", "finder": "Bob", "item": "Gem", "receiver": "Ann", "location": "Hill"}]
    (tmp_path / "activity.jsonl.1").write_text(json.dumps(older) + "\n", encoding="utf-8")  # the file before it started over
    (tmp_path / "activity.jsonl").write_text("".join(json.dumps(e) + "\n" for e in newer) + "not json\n", encoding="utf-8")
    try:
        assert activity.received_times(game_id, "Bob") == {("Old", "Room (2)"): 100.0, ("Bob", "Cave"): 300.0}
        assert activity.received_times(game_id, "Ann") == {("Bob", "Hill"): 400.0}
        assert activity.received_times(game_id, "Nobody") == {}
        # what is sent from now on counts too; a location checked again (after a reset) by its later time
        activity.note(game_id, "(Team #1) Ann sent Sword to Bob (Hill (top))")
        activity.note(game_id, "(Team #1) Old sent Key to Bob (Room (2))")
        times = activity.received_times(game_id, "Bob")
        assert times[("Ann", "Hill (top)")] > 400 and times[("Old", "Room (2)")] > 400 and len(times) == 3
        # read afresh from the files, the same
        activity.forget(game_id)
        assert activity.received_times(game_id, "Bob") == times
    finally:
        activity.forget(game_id)


def test_custom_worlds_go_into_the_versions_they_work_with():
    assert apbridge.parse_version("0.6.2") == (0, 6, 2) and apbridge.parse_version("v0.5.1") == (0, 5, 1)
    assert apbridge.parse_version("") is None and apbridge.parse_version("next") is None
    assert apbridge.works_with({"game": "X"}, (0, 5, 0)) and apbridge.works_with({"game": "X"}, (0, 7, 0))
    # a file without a manifest ({}): Archipelago 0.7.0 refuses it, and with it every other world
    assert apbridge.works_with({}, (0, 5, 0)) and apbridge.works_with({}, (0, 6, 8))
    assert not apbridge.works_with({}, (0, 7, 0)) and not apbridge.works_with({}, (1, 0, 0))
    assert apbridge.works_with({"minimum_ap_version": "0.6.0"}, (0, 6, 2))
    assert not apbridge.works_with({"minimum_ap_version": "0.6.0"}, (0, 5, 1))
    assert not apbridge.works_with({"maximum_ap_version": "0.5.1"}, (0, 6, 2))
    assert apbridge.works_with({"minimum_ap_version": "0.5.0", "maximum_ap_version": "0.6.9"}, (0, 6, 2))
    # a version Archipelago cannot read (it wants three numbers) keeps a world out of every version
    assert not apbridge.works_with({"minimum_ap_version": "nonsense"}, (0, 6, 2))
    assert not apbridge.works_with({"game": "X", "world_version": "1.0"}, (0, 6, 8))
    assert apbridge.unreadable_version({"world_version": "1.0.0", "maximum_ap_version": "0.6"}) == "maximum_ap_version"




def test_the_recap_finds_the_sphere_the_game_took_longest_to_get_to(monkeypatch):
    """Half of each sphere's locations found: the longest time between two spheres in a row. A release's finds do not
    count, nor a sphere too few of whose finds the activity knows."""
    from archipelago_manager.games import recap
    place = lambda finder, location, sphere: {"finder": finder, "receiver": "B", "location": location,  # noqa: E731
                                              "sphere": sphere, "found": True, "flags": 1}
    placements = [place("A", f"S1-{i}", 1) for i in range(4)] + [place("A", f"S2-{i}", 2) for i in range(4)] \
        + [place("B", f"S3-{i}", 3) for i in range(4)] + [place("B", f"S4-{i}", 4) for i in range(4)] \
        + [{"finder": None, "receiver": "A", "location": None, "sphere": 0, "found": True, "flags": 0}]
    times = {("A", f"S1-{i}"): 100 + i for i in range(4)}
    times |= {("A", f"S2-{i}"): 200 + i for i in range(4)}      # sphere 2: about 100 s after sphere 1
    times |= {("B", f"S3-{i}"): 1200 + i for i in range(4)}     # sphere 3: about 1000 s after sphere 2
    times |= {("B", "S4-0"): 1300}                              # sphere 4: one of four, the rest...
    times |= {("B", f"S4-{i}"): 9000 for i in range(1, 4)}      # ...from B's release, which says nothing
    monkeypatch.setattr(recap.activity, "found_times", lambda _game_id: times)
    monkeypatch.setattr(recap.activity, "releases", lambda _game_id: [("B", 9001.0)])
    assert recap._slowest_sphere(1, placements) == {"sphere": 3, "after": 1000.0}
    # without what the activity knows of sphere 3, there are no two spheres in a row after sphere 2
    monkeypatch.setattr(recap.activity, "found_times", lambda _game_id: {k: v for k, v in times.items() if k[1][:2] != "S3"})
    assert recap._slowest_sphere(1, placements) == {"sphere": 2, "after": 100.0}
    monkeypatch.setattr(recap.activity, "found_times", lambda _game_id: {})
    assert recap._slowest_sphere(1, placements) is None


def test_a_world_without_a_manifest_is_kept_out_of_archipelago_0_7(tmp_path, monkeypatch):
    """Upgrading the image to Archipelago 0.7 with such a world installed must not stop every world loading there."""
    folder, library = tmp_path / "custom_worlds", tmp_path / "library"
    folder.mkdir()
    library.mkdir()
    (library / "1.apworld").write_bytes(b"no manifest")
    (library / "2.apworld").write_bytes(b"with manifest")
    (folder / "adofai.apworld").write_bytes(b"no manifest")  # copied there while the image had 0.6.8
    rows = [{"id": 1, "module": "adofai", "manifest": "{}"}, {"id": 2, "module": "modern", "manifest": '{"game": "M"}'},
            # installed before such files were refused: a version Archipelago cannot read stops it loading any world
            {"id": 3, "module": "twoparts", "manifest": '{"game": "T", "world_version": "1.0"}'}]
    (library / "3.apworld").write_bytes(b"unreadable version")
    (folder / "twoparts.apworld").write_bytes(b"unreadable version")
    monkeypatch.setattr(apbridge.db, "query", lambda sql, params=(): rows if "FROM apworlds" in sql else [])
    monkeypatch.setattr(apbridge, "apworld_library_path", lambda apworld_id: library / f"{apworld_id}.apworld")
    monkeypatch.setattr(apbridge.STATE, "info", None)
    for version, present in (([0, 7, 0], ["modern.apworld"]), ([0, 6, 8], ["adofai.apworld", "modern.apworld"])):
        monkeypatch.setattr(apbridge.STATE, "where", {"worlds_folder": str(folder), "version_tuple": version})
        asyncio.run(apbridge.sync_apworlds())
        assert sorted(path.name for path in folder.iterdir()) == present

def test_a_world_without_a_manifest_is_known_by_the_game_its_code_names(tmp_path):
    def apworld(files: dict[str, str]) -> Path:
        path = tmp_path / f"world{len(list(tmp_path.iterdir()))}.apworld"
        with zipfile.ZipFile(path, "w") as zf:
            for name, text in files.items():
                zf.writestr(name, text)
        return path

    world = ('raise RuntimeError("only read, never run")\n'
             'from worlds.AutoWorld import World, WebWorld\n'
             'class DanceWeb(WebWorld):\n    theme = "dirt"\n'
             'class DanceItem(Item):\n    game = "Not this"\n'
             'class ADOFAIWorld(World):\n    game = "A Dance of Fire and Ice"\n    topology_present = True\n')
    meta = inspect_apworld(apworld({"adofai/__init__.py": world, "adofai/docs/setup_en.md": "x"}))
    assert (meta["game"], meta["module"], meta["version"], meta["manifest"]) == ("A Dance of Fire and Ice", "adofai", None, {})
    # the class can be in another file of the world, under a dotted base and with an annotation
    meta = inspect_apworld(apworld({"split/__init__.py": "from .world import SplitWorld\n",
                                    "split/world.py": 'import worlds.AutoWorld\nclass SplitWorld(worlds.AutoWorld.World):\n'
                                                      '    game: str = "Split"\n'}))
    assert (meta["game"], meta["module"]) == ("Split", "split")
    # nothing is guessed: no World class, two games, a name that is not plain text, code that does not parse
    for code in ('game = "Loose"\n', world + 'class OtherWorld(World):\n    game = "Other"\n',
                 'class DanceWorld(World):\n    game = GAME_NAME\n', 'class DanceWorld(World):\n    game = (\n',
                 'class DanceTest(WorldTestBase):\n    game = "Dance"\n'):
        with pytest.raises(InvalidAPWorld, match="cannot be read from its code"):
            inspect_apworld(apworld({"dance/__init__.py": code}))
    # and it still has to be a world: one folder with an __init__.py
    for files in ({"readme.txt": "x"}, {"a/__init__.py": world, "b/__init__.py": world}):
        with pytest.raises(InvalidAPWorld, match="exactly one"):
            inspect_apworld(apworld(files))

def test_calendar_files_keep_to_the_standard():
    summary = "Race; with, commas \\ and\na line break\x07" + "é" * 60
    text = ics.event(uid="game-1-start@example.com", at=1_800_000_000, summary=summary, description="",
                     url="https://example.com/#/games/1", remind_minutes=15)
    assert text.startswith("BEGIN:VCALENDAR\r\n") and text.endswith("END:VCALENDAR\r\n")
    assert "\n" not in text.replace("\r\n", "")  # every line ends in CRLF, and line breaks in values are escaped
    # long lines go on in the next one, never longer than 75 bytes and never in the middle of a character
    assert all(len(line.encode()) <= 75 for line in text.split("\r\n"))
    unfolded = text.replace("\r\n ", "")
    assert "\r\nSUMMARY:Race\\; with\\, commas \\\\ and\\na line break" + "é" * 60 + "\r\n" in unfolded
    assert "\r\nDTSTART:20270115T080000Z\r\n" in unfolded and "\r\nTRIGGER:-PT15M\r\n" in unfolded
    assert "DESCRIPTION:" not in unfolded.split("BEGIN:VALARM")[0]  # none given


def test_the_chosen_light_theme_has_the_light_colors_of_the_system():
    # style.css has them twice: for a system that asks for light, and for whoever chose light in the user menu
    import archipelago_manager
    css = (Path(archipelago_manager.__file__).parent / "static" / "style.css").read_text(encoding="utf-8")
    system = re.search(r'@media \(prefers-color-scheme: light\) \{\s*:root:not\(\[data-theme="dark"\]\) \{(.*?)\}', css, re.S)
    chosen = re.search(r':root\[data-theme="light"\] \{(.*?)\}', css, re.S)
    colors = lambda block: re.findall(r"(--[\w-]+):\s*([^;]+);", block.group(1))  # noqa: E731
    assert colors(system) and colors(chosen) == colors(system)


def test_pages_load_scripts_and_styles_of_their_build(tmp_path, monkeypatch):
    """The pages name the build of the scripts and styles they load (main.page_html), and the build changes with any
    file of the web UI, so that a new version comes from addresses no browser or cache has kept."""
    import os
    from archipelago_manager import main
    page = ('<link rel="icon" href="favicon.svg"><link rel="stylesheet" href="style.css"><script src="js/theme.js"></script>'
            '<script type="module" src="js/app.js"></script><a href="#/games">x</a><a href="/api/x.js">y</a>'
            '<script src="https://cdn.example/x.js"></script><img src="data:x.js">')
    assert main.page_html(page, "b1") == (
        '<link rel="icon" href="favicon.svg"><link rel="stylesheet" href="/v/b1/style.css"><script src="/v/b1/js/theme.js">'
        '</script><script type="module" src="/v/b1/js/app.js"></script><a href="#/games">x</a><a href="/api/x.js">y</a>'
        '<script src="https://cdn.example/x.js"></script><img src="data:x.js">')

    (tmp_path / "js").mkdir()
    (tmp_path / "js" / "app.js").write_text("export const a = 1;")
    (tmp_path / "index.html").write_text("<!doctype html>")
    monkeypatch.setattr(main, "STATIC_DIR", tmp_path)
    monkeypatch.setattr(main, "_ui_build", ["", 0.0])
    monkeypatch.setattr(main, "UI_BUILD_SECONDS", 0.0)
    first = main.ui_build()
    assert len(first) == 16 and main.ui_build() == first  # the same files: the same build
    (tmp_path / "js" / "app.js").write_text("export const a = 2;")
    os.utime(tmp_path / "js" / "app.js", ns=(1, 1))
    second = main.ui_build()
    assert second != first
    (tmp_path / "js" / "new.js").write_text("")
    assert main.ui_build() not in (first, second)


def test_pages_preload_what_their_modules_import(tmp_path, monkeypatch):
    """A page lists every script its modules import, directly or through others (main.page_html), so that the browser
    asks for them all at once instead of one level of imports after another. Whether the files are minified or not."""
    from archipelago_manager import main
    (tmp_path / "js" / "views").mkdir(parents=True)
    files = {
        "app.js": 'import { t } from "./i18n.js";\nimport {\n  a,\n  b as c,\n} from "./util.js";\nimport "./side.js";\n'
                  'export * from "./api.js";\nconst view = () => import("./views/game.js");  // when it is needed\n'
                  'const u = new URL("./data.js", import.meta.url);',
        "i18n.js": 'import{x as y}from"./util.js";export{y}from"./deep/more.js";',  # minified
        "util.js": "export const a = 1, b = 2;", "side.js": "", "api.js": 'import"./i18n.js";export const api=1;',
        "deep/more.js": 'import d from "../util.js"; export const y = d;', "views/game.js": 'import "../lazy.js";',
        "watch.js": 'import { api } from "./api.js"; import "../../escape.js"; import "https://cdn.example/x.js";',
    }
    for name, text in files.items():
        (tmp_path / "js" / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / "js" / name).write_text(text)
    monkeypatch.setattr(main, "STATIC_DIR", tmp_path)
    page = ('<html><head><link rel="stylesheet" href="style.css"><script src="js/theme.js"></script></head>'
            '<body><script type="module" src="js/app.js"></script></body></html>')
    html = main.page_html(page, "b2")
    assert html == ('<html><head><link rel="stylesheet" href="/v/b2/style.css"><script src="/v/b2/js/theme.js"></script>'
                    + "".join(f'<link rel="modulepreload" href="/v/b2/js/{name}">\n'
                              for name in ("api.js", "deep/more.js", "i18n.js", "side.js", "util.js"))
                    + '</head><body><script type="module" src="/v/b2/js/app.js"></script></body></html>')
    assert main.module_imports("b2", "js/watch.js") == ("js/api.js", "js/i18n.js", "js/util.js", "js/deep/more.js")
    assert main.page_html("<head></head><p>no modules</p>", "b2") == "<head></head><p>no modules</p>"
    # the dictionary i18n.js fetches, along with the scripts, for a page that shows another language than English
    dictionary = '<link rel="preload" href="/v/b2/js/i18n/de.json" as="fetch" crossorigin>\n</head>'
    assert dictionary in main.page_html(page, "b2", "de")
    assert "i18n/de.json" not in main.page_html(page.replace("js/app.js", "js/side.js"), "b2", "de")  # no i18n.js


def test_a_page_names_the_dictionary_of_the_language_it_will_show():
    """As i18n.js chooses: the language chosen in this browser (its cookie), else the first one the browser asks for
    that there is a dictionary for; English has none (main.page_language)."""
    from archipelago_manager.main import dictionaries, page_language
    assert {"de", "fr", "nl"} <= dictionaries() and "en" not in dictionaries()
    assert page_language("fr", "de-DE,de;q=0.9") == "fr"
    assert page_language("en", "de-DE,de;q=0.9") is None  # English chosen
    assert page_language(None, "de-DE,de;q=0.9,en;q=0.8") == "de"
    assert page_language(None, "es-ES,es;q=0.9,nl;q=0.8,en;q=0.7") == "nl"  # no Spanish
    assert page_language(None, "es, en-GB;q=0.9, fr;q=0.8") is None  # English comes first
    assert page_language(None, "fr;q=0.5, de;q=0.9") == "de"  # by weight
    assert page_language(None, "de;q=0, fr;q=0.3") == "fr"  # q=0 turns it down
    assert page_language("xx", "nl") == "nl" and page_language(None, "") is None and page_language(None, "*") is None


def test_the_web_ui_is_sent_compressed_to_browsers_that_take_it(tmp_path):
    # The image has a gzip and a brotli copy next to each of the web UI's text files (docker/build-assets.mjs)
    import gzip
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from archipelago_manager.main import WebUIFiles, accepts

    script = b"export const a=1;" * 200
    (tmp_path / "js").mkdir()
    (tmp_path / "js" / "app.js").write_bytes(script)
    (tmp_path / "js" / "app.js.gz").write_bytes(gzip.compress(script))
    (tmp_path / "plain.css").write_text("body{margin:0}")  # no copy: as it is, as before
    (tmp_path / "index.html").write_text("<!doctype html>")
    app = FastAPI()
    app.mount("/", WebUIFiles(directory=tmp_path, html=True))
    client = TestClient(app)

    r = client.get("/js/app.js", headers={"Accept-Encoding": "gzip, deflate"})
    assert r.headers["content-encoding"] == "gzip" and r.headers["vary"] == "Accept-Encoding"
    assert r.headers["content-type"].startswith("text/javascript") and r.content == script  # the client unpacks it
    assert int(r.headers["content-length"]) < len(script)
    again = client.get("/js/app.js", headers={"Accept-Encoding": "gzip", "If-None-Match": r.headers["etag"]})
    assert again.status_code == 304 and again.headers["vary"] == "Accept-Encoding"

    plain = client.get("/js/app.js", headers={"Accept-Encoding": "identity"})
    assert "content-encoding" not in plain.headers and plain.content == script and plain.headers["vary"] == "Accept-Encoding"
    assert plain.headers["etag"] != r.headers["etag"]  # two different bodies
    css = client.get("/plain.css", headers={"Accept-Encoding": "gzip"})
    assert "content-encoding" not in css.headers and css.text == "body{margin:0}"
    assert client.get("/", headers={"Accept-Encoding": "gzip"}).text == "<!doctype html>"

    for header, takes in (("gzip, deflate, br", True), ("", False), ("br", False), ("*", True), ("gzip;q=0", False),
                          ("*, gzip;q=0", False), ("gzip; q=0.5", True), ("GZIP", True), ("*;q=0", False)):
        assert accepts(header, "gzip") is takes, header
    assert accepts("gzip, br", "br") and not accepts("gzip", "br") and not accepts("br;q=0, *", "br")

    # A brotli copy as well: the browsers that take it get that one (smaller), the others still the gzip copy
    brotli = b"brotli bytes"  # what is in the copy is not looked at, only sent
    (tmp_path / "js" / "app.js.br").write_bytes(brotli)
    with client.stream("GET", "/js/app.js", headers={"Accept-Encoding": "gzip, deflate, br, zstd"}) as br:
        # (headers only: the client would try to unpack the body)
        assert br.headers["content-encoding"] == "br" and br.headers["vary"] == "Accept-Encoding"
        assert int(br.headers["content-length"]) == len(brotli) and br.headers["content-type"].startswith("text/javascript")
        assert br.headers["etag"] not in (r.headers["etag"], plain.headers["etag"])
    assert client.get("/js/app.js", headers={"Accept-Encoding": "gzip"}).headers["content-encoding"] == "gzip"
    assert client.get("/js/app.js", headers={"Accept-Encoding": "br;q=0, gzip"}).headers["content-encoding"] == "gzip"
    (tmp_path / "js" / "app.js.gz").unlink()  # a copy of one kind only (gzip is not always smaller than a tiny file)
    assert "content-encoding" not in client.get("/js/app.js", headers={"Accept-Encoding": "gzip"}).headers


def test_larger_json_answers_are_sent_gzipped(tmp_path):
    """The API's larger JSON answers go out gzipped to clients that take it (main.JSONAnswers), also when they come
    in parts, as main.around_requests passes them on; other answers and small ones as they are."""
    import gzip
    from fastapi import FastAPI
    from fastapi.responses import PlainTextResponse, StreamingResponse
    from fastapi.testclient import TestClient
    from archipelago_manager.main import JSONAnswers

    big = {"items": [f"Item number {n}" for n in range(500)]}
    app = FastAPI()
    app.get("/big")(lambda: big)
    app.get("/small")(lambda: {"ok": True})
    app.get("/text")(lambda: PlainTextResponse("x" * 5000))
    app.get("/parts")(lambda: StreamingResponse(iter([b'{"a":', b" " * 5000 + b"1}"]), media_type="application/json"))
    app.get("/events")(lambda: StreamingResponse(iter([b"data: 1\n\n" * 500]), media_type="text/event-stream"))

    @app.middleware("http")  # like main.around_requests: what it passes on comes in parts
    async def passing_on(request, call_next):
        return await call_next(request)

    app.add_middleware(JSONAnswers)
    client = TestClient(app)

    raw = client.get("/big", headers={"Accept-Encoding": "gzip"})
    assert raw.headers["content-encoding"] == "gzip" and raw.headers["vary"] == "Accept-Encoding" and raw.json() == big
    sent = int(raw.headers["content-length"])
    assert sent < len(raw.content) / 5 and sent == len(gzip.compress(raw.content, 6, mtime=0))
    parts = client.get("/parts", headers={"Accept-Encoding": "gzip"})
    assert parts.headers["content-encoding"] == "gzip" and parts.json() == {"a": 1}
    assert "content-encoding" not in client.get("/big", headers={"Accept-Encoding": "identity"}).headers
    assert "content-encoding" not in client.get("/big", headers={"Accept-Encoding": "gzip;q=0"}).headers
    for path in ("/small", "/text", "/events"):
        r = client.get(path, headers={"Accept-Encoding": "gzip"})
        assert r.status_code == 200 and "content-encoding" not in r.headers, path
    assert client.get("/big").json() == big


def test_an_api_answer_that_did_not_change_is_not_sent_again():
    """Answers to the API's GETs carry an ETag; a client that sends it back gets 304 Not Modified, without the answer,
    as long as the answer is the same (main.JSONAnswers). Not for other requests or failed ones."""
    from fastapi import FastAPI, HTTPException
    from fastapi.responses import JSONResponse, PlainTextResponse
    from fastapi.testclient import TestClient
    from archipelago_manager.main import JSONAnswers

    news = {"items": [f"Item number {n}" for n in range(500)]}
    app = FastAPI()
    app.get("/api/news")(lambda: news)
    app.post("/api/news")(lambda: news)
    app.get("/api/text")(lambda: PlainTextResponse("x"))
    app.get("/api/tagged")(lambda: JSONResponse({"a": 1}, headers={"ETag": '"own"'}))
    app.get("/news")(lambda: news)

    @app.get("/api/missing")
    def missing():
        raise HTTPException(404, "no such thing")

    @app.middleware("http")  # like main.around_requests: headers of its own, and the answer passed on in parts
    async def passing_on(request, call_next):
        response = await call_next(request)
        response.headers["X-UI-Build"] = "b1"
        response.headers["Cache-Control"] = "no-store"
        return response

    app.add_middleware(JSONAnswers)
    client = TestClient(app)

    first = client.get("/api/news", headers={"Accept-Encoding": "gzip"})
    etag = first.headers["etag"]
    assert first.status_code == 200 and etag.startswith('W/"') and first.json() == news
    assert client.get("/api/news", headers={"Accept-Encoding": "identity"}).headers["etag"] == etag  # either way
    same = client.get("/api/news", headers={"If-None-Match": etag, "Accept-Encoding": "gzip"})
    assert same.status_code == 304 and same.content == b"" and same.headers["etag"] == etag
    assert same.headers["x-ui-build"] == "b1" and same.headers["cache-control"] == "no-store"
    assert "content-type" not in same.headers and "content-encoding" not in same.headers
    # also among others, and as a strong tag
    assert client.get("/api/news", headers={"If-None-Match": f'"x", {etag.removeprefix("W/")}'}).status_code == 304

    news["items"].append("one more")
    changed = client.get("/api/news", headers={"If-None-Match": etag})
    assert changed.status_code == 200 and changed.json() == news and changed.headers["etag"] != etag

    for method, path in (("POST", "/api/news"), ("GET", "/api/missing"), ("GET", "/api/text"), ("GET", "/news")):
        r = client.request(method, path)
        assert "etag" not in r.headers, path
    assert client.get("/api/tagged").headers["etag"] == '"own"'


def test_worlds_that_did_not_load_whichever_way_archipelago_lists_them():
    # Archipelago 0.6.8 keeps a reason for each; earlier versions, which can be installed besides it, only the names
    from types import SimpleNamespace
    import ap_helper
    assert ap_helper.failed_worlds(SimpleNamespace(failed_world_loads={"zillion": "No module named 'zilliandomizer'"})) \
        == {"zillion": "No module named 'zilliandomizer'"}
    assert ap_helper.failed_worlds(SimpleNamespace(failed_world_loads=["zillion"])) == {"zillion": ""}
    assert ap_helper.failed_worlds(SimpleNamespace(failed_world_loads=[])) == {}
    assert ap_helper.failed_worlds(SimpleNamespace()) == {}


def test_the_data_folder_is_counted_once_however_many_ask_and_kept_a_while(monkeypatch):
    from archipelago_manager.routes import admin
    walks = []

    def slow_walk():
        walks.append(1)
        time.sleep(0.2)
        return 1234

    monkeypatch.setattr(admin, "_data_folder_size", slow_walk)
    monkeypatch.setattr(admin, "_data_size", {})
    monkeypatch.setattr(admin, "_counting", None)

    async def ask(times):
        return await asyncio.gather(*(admin.data_size() for _ in range(times)))

    assert asyncio.run(ask(3)) == [1234] * 3 and len(walks) == 1  # three pages at once: one walk
    assert asyncio.run(ask(1)) == [1234] and len(walks) == 1  # soon after: what was counted
    admin._data_size["at"] -= admin.DATA_SIZE_MAX_AGE
    assert asyncio.run(ask(1)) == [1234] and len(walks) == 2  # later: counted again



def test_installed_versions_are_added_up_again_only_where_they_changed(tmp_path, monkeypatch):
    from archipelago_manager.routes import admin
    monkeypatch.setattr(admin, "_known_folders", {})
    venv, game = tmp_path / "ap-versions" / "0.6.7" / "venv", tmp_path / "games" / "1"
    venv.mkdir(parents=True)
    game.mkdir(parents=True)
    (venv / "lib.py").write_bytes(b"x" * 100)
    (game / "save.apsave").write_bytes(b"s" * 10)

    def count():
        return admin._dir_size(tmp_path, remember_under=tmp_path / "ap-versions")

    assert count() == 110
    (game / "save.apsave").write_bytes(b"s" * 50)  # a save is written in place: counted again every time
    assert count() == 150
    (venv / "lib.py").write_bytes(b"x" * 300)  # an installed version's own files are not looked at again ...
    assert count() == 150
    time.sleep(0.05)  # (folder times tick every few milliseconds)
    (venv / "server.log").write_bytes(b"l" * 7)  # ... until its folder changes, such as a new log
    assert count() == 50 + 300 + 7
    for path in (venv / "lib.py", venv / "server.log"):  # a removed version is gone from the count
        path.unlink()
    venv.rmdir()
    assert count() == 50 and not any("0.6.7" in folder and "venv" in folder for folder in admin._known_folders)

def test_slow_requests_are_logged_by_their_route(caplog):
    from starlette.requests import Request

    from archipelago_manager import main

    class Route:
        path = "/api/watch/{token}"

    def request(path):
        return Request({"type": "http", "method": "GET", "path": path, "root_path": "", "scheme": "http",
                        "server": ("test", 80), "headers": [], "query_string": b"", "route": Route()})

    with caplog.at_level(logging.WARNING, logger="archipelago_manager"):
        main.note_if_slow(request("/api/watch/s3cret"), main.SLOW_REQUEST + 1)
        main.note_if_slow(request("/api/games"), main.SLOW_REQUEST - 1)  # quick enough
        main.note_if_slow(request("/assets/app.js"), main.SLOW_REQUEST + 1)  # not one of the API's
    logged = [r.getMessage() for r in caplog.records if r.name == "archipelago_manager"]
    # by its route: a path can hold a token, which does not belong in the log
    assert len(logged) == 1 and "GET /api/watch/{token} took" in logged[0] and "s3cret" not in logged[0]


def test_missing_files_and_games_follow_what_archipelago_reported(tmp_path, monkeypatch):
    present = tmp_path / "alpha.sfc"
    present.write_bytes(b"rom")

    def rom(name, needed=True):
        return {"setting": f"{name}.rom_file", "path": str(tmp_path / name), "description": "", "needed": needed,
                "valid": None}

    info = {"games": [
        {"name": "Zed", "hidden": False, "roms": [rom("zed.nes")]},
        {"name": "alpha", "hidden": False, "roms": [{**rom("alpha.sfc"), "valid": True}]},
        {"name": "Beta", "hidden": True, "roms": [rom("beta.gb", needed=False)], "needs_file": {"path": str(tmp_path / "x.bin")}},
        {"name": "Plain", "hidden": False, "roms": []},
    ]}
    monkeypatch.setattr(apbridge.STATE, "info", info)
    asked = {"Zed", "alpha", "Beta", "Plain", "Unknown"}
    # the same as narrowing the full list to the games asked about: one entry per game, the first file it misses
    expected, seen = [], set()
    for entry in apbridge.roms():
        if entry["game"] in asked and entry["needed"] and not entry["exists"] and entry["game"] not in seen:
            seen.add(entry["game"])
            expected.append({key: entry[key] for key in ("game", "setting", "file", "folder", "in_data_dir")})
    assert apbridge.missing_files(asked) == expected and [e["game"] for e in expected] == ["Beta", "Zed"]
    assert apbridge.missing_files({"alpha", "Plain"}) == []
    assert apbridge.missing_games(asked) == ["Unknown"] and "Beta" in apbridge.installed_games(include_hidden=True)
    # a new list from Archipelago counts at once
    monkeypatch.setattr(apbridge.STATE, "info", {"games": info["games"][1:]})
    assert apbridge.missing_games(asked) == ["Unknown", "Zed"]


def test_templates_made_while_the_games_changed_are_made_again(monkeypatch):
    """A custom game installed while the templates are made (at startup, say): the first ones lack it, so they are
    not kept, and the templates are made again for the games there are now."""
    old, new = {"games": [], "version": "old"}, {"games": [], "version": "new"}
    made = []

    async def make(info):
        made.append(info["version"])
        if len(made) == 1:
            apbridge.STATE.info = new  # installed meanwhile
        return {"templates": {}, "forms": {}, "for": info["version"]}, Path("/nowhere")

    monkeypatch.setattr(apbridge, "_make_templates", make)
    for name, value in (("info", old), ("templates", None), ("templates_for", None), ("templates_lock", None)):
        monkeypatch.setattr(apbridge.STATE, name, value)
    assert asyncio.run(apbridge.ensure_templates())["for"] == "new" and made == ["old", "new"]
    assert asyncio.run(apbridge.ensure_templates())["for"] == "new" and made == ["old", "new"]  # kept from now on
