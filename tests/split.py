"""Prints the test files of one of CI's test groups, so that the groups take about as long:

    pytest $(python tests/split.py 2 6)     # the second of six groups

Whole files go to a group (a file's tests share a server), the longest first, each to the group with the least so far.
SECONDS is how long each file took in a full run; a file not listed counts as an average one. The groups only need to
come out about even, so the list needs updating only when a file grows a lot.
"""
import sys
from pathlib import Path

SECONDS = {
    "test_activity": 25, "test_apworlds": 64, "test_audit": 2, "test_auth": 27, "test_away": 25, "test_backups": 23,
    "test_configs": 19, "test_covers": 2, "test_discord_login": 14, "test_friends": 10, "test_games": 50,
    "test_generation": 55, "test_ggimport": 30, "test_handover": 12, "test_history": 182, "test_invites": 5,
    "test_limits": 42, "test_mystery": 30, "test_notifications": 158, "test_option_forms": 22, "test_organizers": 11,
    "test_pings": 43, "test_presets": 6, "test_profiles": 41, "test_push": 43, "test_reminders": 71, "test_roms": 9,
    "test_rooms": 58, "test_schedule": 47, "test_security": 7, "test_sharing": 1, "test_signups": 59,
    "test_sleep": 118, "test_sources": 37, "test_spectate": 9, "test_textclient": 21, "test_tls": 27, "test_tokens": 6,
    "test_tracker": 47, "test_translations": 2, "test_unit": 1, "test_updates": 20, "test_versions": 37,
}


def groups(files: list[Path], count: int) -> list[list[Path]]:
    average = sum(SECONDS.values()) / len(SECONDS)
    weight = {f: SECONDS.get(f.stem, average) for f in files}
    totals, members = [0.0] * count, [[] for _ in range(count)]
    for f in sorted(files, key=lambda f: (-weight[f], f.name)):
        least = totals.index(min(totals))
        totals[least] += weight[f]
        members[least].append(f)
    return members


if __name__ == "__main__":
    group, count = int(sys.argv[1]), int(sys.argv[2])
    here = Path(__file__).parent
    files = sorted(here.glob("test_*.py"))
    if not 1 <= group <= count <= len(files):
        sys.exit(f"no group {group} of {count} for {len(files)} test files")
    print("\n".join(str(f.relative_to(here.parent)) for f in sorted(groups(files, count)[group - 1])))
