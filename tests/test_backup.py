"""Which backups are kept. Making and restoring one is tried on the whole platform, in .github/workflows/checks.yml."""

import importlib.util
from datetime import datetime, timedelta
from pathlib import Path

spec = importlib.util.spec_from_file_location("backup", Path(__file__).parent.parent / "infrastructure/backup/backup.py")
backup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(backup)


def test_what_is_kept_after_two_years_of_daily_backups():
    last = datetime(2027, 3, 31, 2)
    days = {f"platform-{last - timedelta(days=n):%Y%m%dT%H%M}.tar.age": (last - timedelta(days=n)).date() for n in range(730)}
    kept = {days[n] for n in backup.kept([*days, "notes.txt", "platform-20270331T0200.tar.part"])}
    assert all((last - timedelta(days=n)).date() in kept for n in range(14))
    assert {(d.year, d.month) for d in kept} == {(2026, m) for m in range(4, 13)} | {(2027, 1), (2027, 2), (2027, 3)}
    assert len({d.isocalendar()[:2] for d in kept if d > (last - timedelta(weeks=8)).date()}) >= 8
    assert len(kept) < 14 + 8 + 12


def test_the_only_backup_is_never_deleted():
    assert backup.kept(["platform-20200101T0200.tar.age"]) == {"platform-20200101T0200.tar.age"}
