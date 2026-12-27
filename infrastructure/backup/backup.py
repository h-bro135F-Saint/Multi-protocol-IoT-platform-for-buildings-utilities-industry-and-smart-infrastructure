"""Encrypted backups of everything that cannot be made again, and the way back.

  loop                 every day at BACKUP_AT; once a week the new backup is restored into a spare database as a test
  now                  one backup at once
  test                 one backup at once, with the restore test
  restore FILE         puts a backup in place of what is there; needs the private key at /key
  env FILE             prints the settings (.env) that were saved with the backup; needs the private key at /key

A backup is one file: both databases, the certificate authority, the keys and the settings.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

OUT = Path("/backups")
FILES = Path("/files")  # the volumes that are saved, one folder each, and the file env
KEEP_DAYS, KEEP_WEEKS, KEEP_MONTHS = 14, 8, 12
TEST_EVERY = timedelta(days=7)
# Rows are only ever added to these, so a restored copy must hold at least what was there when the dump began.
COUNTED = ["devices", "telemetry_readings", "audit_events", "tenants", "users"]
ZONE = ZoneInfo(os.environ.get("BACKUP_ZONE", "Asia/Riyadh"))
NAME = re.compile(r"platform-(\d{8}T\d{4})\.tar\.age")


def run(*args: str, **kw) -> str:
    done = subprocess.run(args, capture_output=True, text=True, check=False, **kw)
    if done.returncode:
        raise RuntimeError(f"{Path(args[0]).name}: {done.stderr.strip()[-800:]}")
    return done.stdout


def sql(query: str, db: str = "iot", **values: str) -> str:
    """Values stand in the query as :'name'."""
    given = [part for key, value in values.items() for part in ("-v", f"{key}={value}")]
    return run("psql", "-X", "-qAt", "-v", "ON_ERROR_STOP=1", *given, "-d", db, input=query).strip()


def counts(db: str) -> dict[str, int]:
    return {t: int(sql(f"SELECT count(*) FROM {t}", db)) for t in COUNTED}


def record(kind: str, ok: bool, size: int = 0, detail: str = "") -> None:
    print(f"{kind} {'ok' if ok else 'FAILED'} {size / 1e6:.1f} MB {detail}")
    try:
        sql("INSERT INTO backups (kind, ok, bytes, detail) VALUES (:'kind', :'ok'::boolean, :'size'::bigint, :'detail')",
            kind=kind, ok=str(ok), size=str(size), detail=detail[:500])
    except RuntimeError as exc:
        print("could not record this in the database:", exc)


def load(folder: Path, platform: str, chirpstack: str | None) -> None:
    """Fills empty databases from the dumps."""
    sql(f"CREATE DATABASE {platform}", "postgres")
    sql("CREATE EXTENSION IF NOT EXISTS timescaledb", platform)
    sql("SELECT timescaledb_pre_restore()", platform)
    run("pg_restore", "--exit-on-error", "-d", platform, str(folder / "platform.dump"))
    sql("SELECT timescaledb_post_restore()", platform)
    if chirpstack:
        sql(f"CREATE DATABASE {chirpstack} OWNER chirpstack", "postgres")
        run("pg_restore", "--exit-on-error", "-d", chirpstack, str(folder / "chirpstack.dump"))


def restore_test(folder: Path, before: dict, after: dict) -> None:
    try:
        for name in ("restore_test", "restore_test_lorawan"):
            sql(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)", "postgres")
        load(folder, "restore_test", "restore_test_lorawan")
        found = counts("restore_test")
        for table, n in found.items():
            if not before[table] <= n <= after[table]:
                raise RuntimeError(f"{table}: {n} rows restored, {before[table]} to {after[table]} expected")
        record("restore_test", True, detail=json.dumps(found))
    except RuntimeError as exc:
        record("restore_test", False, detail=str(exc))
    finally:
        for name in ("restore_test", "restore_test_lorawan"):
            try:
                sql(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)", "postgres")
            except RuntimeError as exc:
                print(exc)


def backup(test: bool) -> bool:
    os.umask(0o077)
    try:
        key = os.environ["BACKUP_PUBLIC_KEY"]
        if not key.startswith("age1"):
            raise RuntimeError("BACKUP_PUBLIC_KEY must be an age public key, which begins with age1")
        with tempfile.TemporaryDirectory(dir="/work") as name:
            folder = Path(name)
            before = counts("iot")
            run("pg_dump", "-Fc", "-Z", "zstd:3", "-d", "iot", "-f", str(folder / "platform.dump"))
            run("pg_dump", "-Fc", "-Z", "zstd:3", "-d", "chirpstack", "-f", str(folder / "chirpstack.dump"))
            after = counts("iot")
            shutil.copytree(FILES, folder / "files", copy_function=shutil.copy2)
            owners = {str(p.relative_to(FILES)): [p.stat().st_uid, p.stat().st_gid] for p in FILES.rglob("*")}
            (folder / "manifest.json").write_text(json.dumps({"made": datetime.now(ZONE).isoformat(), "rows": before, "owners": owners}))
            target = OUT / f"platform-{datetime.now(ZONE):%Y%m%dT%H%M}.tar.age"
            part = target.with_suffix(".part")
            tar = subprocess.Popen(["tar", "-C", str(folder), "-cf", "-", "."], stdout=subprocess.PIPE)
            run("age", "-r", key, "-o", str(part), stdin=tar.stdout)
            tar.stdout.close()
            if tar.wait():
                raise RuntimeError("tar failed")
            with part.open("rb") as f:
                os.fsync(f.fileno())
            part.rename(target)
            prune()
            record("backup", True, target.stat().st_size, target.name)
            if test:
                restore_test(folder, before, after)
        return True
    except (RuntimeError, OSError, KeyError) as exc:
        for part in OUT.glob("*.part"):
            part.unlink()
        record("backup", False, detail=f"{type(exc).__name__}: {exc}")
        return False


def kept(names: list[str]) -> set[str]:
    """The newest of each of the last days, weeks and months that have one."""
    groups: dict[str, dict] = {"day": {}, "week": {}, "month": {}}
    for name in sorted((n for n in names if NAME.fullmatch(n)), reverse=True):
        at = datetime.strptime(NAME.fullmatch(name)[1], "%Y%m%dT%H%M")
        for kind, key in (("day", at.date()), ("week", at.isocalendar()[:2]), ("month", (at.year, at.month))):
            groups[kind].setdefault(key, name)
    return {n for kind, most in (("day", KEEP_DAYS), ("week", KEEP_WEEKS), ("month", KEEP_MONTHS)) for n in list(groups[kind].values())[:most]}


def prune() -> None:
    names = [p.name for p in OUT.iterdir()]
    for name in {n for n in names if NAME.fullmatch(n)} - kept(names):
        (OUT / name).unlink()


def unpack(file: str, folder: Path) -> None:
    age = subprocess.Popen(["age", "-d", "-i", "/key", file], stdout=subprocess.PIPE)
    tar = subprocess.run(["tar", "-C", str(folder), "-xf", "-"], stdin=age.stdout, check=False)
    if age.wait():
        sys.exit("The backup could not be opened. Either /key is not the private key that belongs to it, or the file is damaged.")
    if tar.returncode:
        sys.exit("The backup file is damaged. Try the one before it.")


def restore(file: str, replace: bool) -> None:
    exists = sql("SELECT count(*) FROM pg_database WHERE datname = 'iot'", "postgres") == "1"
    used = exists and sql("SELECT to_regclass('public.tenants') IS NOT NULL", "iot") == "t" and sql("SELECT count(*) FROM tenants") != "0"
    if used and not replace:
        sys.exit("There are customers in this database. Add --replace to put the backup in their place.")
    with tempfile.TemporaryDirectory(dir="/work") as name:
        folder = Path(name)
        unpack(file, folder)
        manifest = json.loads((folder / "manifest.json").read_text())
        print("Restoring the backup of", manifest["made"])
        for role, login in (("iot_api", "NOLOGIN"), ("chirpstack", "LOGIN")):
            if sql("SELECT count(*) FROM pg_roles WHERE rolname = :'role'", "postgres", role=role) == "0":
                sql(f"CREATE ROLE {role} {login}", "postgres")
        sql("ALTER ROLE chirpstack PASSWORD :'word'", "postgres", word=os.environ["CHIRPSTACK_DB_PASSWORD"])
        for db in ("iot", "chirpstack"):
            sql(f"DROP DATABASE IF EXISTS {db} WITH (FORCE)", "postgres")
        load(folder, "iot", "chirpstack")
        for source in (folder / "files").iterdir():
            if source.is_dir():
                target = FILES / source.name
                for old in target.iterdir():
                    shutil.rmtree(old) if old.is_dir() else old.unlink()
                shutil.copytree(source, target, dirs_exist_ok=True)
        for path, (uid, gid) in manifest["owners"].items():
            if path != "env" and (FILES / path).exists():
                os.chown(FILES / path, uid, gid)
        now = counts("iot")
        short = [t for t, n in manifest["rows"].items() if now[t] < n]
        if short:
            sys.exit(f"Fewer rows than the backup should have: {short}")
        print("Restored:", json.dumps(now))


def loop() -> None:
    hour, minute = map(int, os.environ.get("BACKUP_AT", "02:00").split(":"))
    while True:
        now = datetime.now(ZONE)
        due = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        due -= timedelta(days=due > now)
        try:
            # Times come from the database, so a restart neither repeats nor skips a backup.
            last = sql("SELECT coalesce(max(finished_at), '-infinity') < :'due'::timestamptz FROM backups WHERE kind = 'backup' AND ok", due=due.isoformat())
            old = sql("SELECT coalesce(max(finished_at), '-infinity') < now() - :'gap'::interval FROM backups WHERE kind = 'restore_test' AND ok",
                      gap=f"{TEST_EVERY.days} days")
            if last == "t" and not backup(test=old == "t"):
                time.sleep(1500)
        except RuntimeError as exc:
            print("waiting for the database:", exc)
        time.sleep(300)


if __name__ == "__main__":
    match sys.argv[1:]:
        case ["loop"]:
            loop()
        case ["now" | "test" as how]:
            sys.exit(0 if backup(test=how == "test") else 1)
        case ["restore", file, *more]:
            restore(file, "--replace" in more)
        case ["env", file]:
            with tempfile.TemporaryDirectory() as name:
                unpack(file, Path(name))
                print((Path(name) / "files" / "env").read_text(), end="")
        case _:
            sys.exit(__doc__)
