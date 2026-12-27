"""For the person who runs the server, on the server's own command line:

  python -m app.manage add-customer --slug acme --name-en "Acme" --name-ar "أكمي" --site-en "Head office" --site-ar "المقر" \\
                                    --admin-name "Sara" --admin-email sara@acme.example
  python -m app.manage link EMAIL           a link to choose a password, for when email does not work
  python -m app.manage two-step-off EMAIL   for an admin who lost both phone and recovery codes
  python -m app.manage status               what is wrong now, and the last backups
"""

import argparse
import re
import sys
from zoneinfo import ZoneInfo

import psycopg
from psycopg.rows import dict_row

from app import two_step
from app.accounts import add_person, end_sessions, new_link
from app.auth import tidy
from app.config import settings
from app.db import audit


def add_customer(db, a) -> str:
    if not re.fullmatch(r"[a-z0-9-]{2,40}", a.slug):
        sys.exit("The slug may have small letters, digits and dashes only.")
    ZoneInfo(a.timezone)
    if db.execute("SELECT 1 FROM tenants WHERE slug = %s", [a.slug]).fetchone():
        sys.exit("There is a customer with this slug already.")
    tenant = db.execute("INSERT INTO tenants (slug, name_en, name_ar) VALUES (%s,%s,%s) RETURNING id", [a.slug, a.name_en, a.name_ar]).fetchone()["id"]
    db.execute("INSERT INTO sites (tenant_id, name_en, name_ar, timezone) VALUES (%s,%s,%s,%s)", [tenant, a.site_en, a.site_ar, a.timezone])
    # Silence is the first sign of most problems, so every customer starts with this rule.
    db.execute("""INSERT INTO rules (tenant_id, name_en, name_ar, kind, duration_s, severity)
                  VALUES (%s, 'Device not reporting', 'الجهاز لا يرسل بيانات', 'offline', 900, 'warning')""", [tenant])
    user = add_person(db, tenant, a.admin_name, a.admin_email, "admin")
    if not user:
        db.rollback()
        sys.exit("This email is already in use.")
    audit(db, tenant, None, "person.add", user, {"role": "admin", "by": "server"})
    return new_link(db, user, "invite")


def _user(db, email: str) -> dict:
    row = db.execute("""SELECT u.id, u.password_set_at, r.tenant_id FROM users u JOIN user_tenant_roles r ON r.user_id = u.id
                        WHERE u.email = %s AND u.active""", [tidy(email)]).fetchone()
    return row or sys.exit("No active account has this email.")


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="do", required=True)
    c = sub.add_parser("add-customer")
    for name in ("slug", "name-en", "name-ar", "site-en", "site-ar", "admin-name", "admin-email"):
        c.add_argument(f"--{name}", required=True)
    c.add_argument("--timezone", default="Asia/Riyadh")
    for name in ("link", "two-step-off"):
        sub.add_parser(name).add_argument("email")
    sub.add_parser("status")
    a = p.parse_args(argv)
    with psycopg.connect(settings().database_url, row_factory=dict_row, options="-c timezone=UTC") as db:
        if a.do == "add-customer":
            print("Give this link to the admin. It works once, for 7 days:\n" + add_customer(db, a))
        elif a.do == "link":
            user = _user(db, a.email)
            audit(db, user["tenant_id"], None, "person.link", user["id"], {"by": "server"})
            print("It works once, for a limited time:\n" + new_link(db, user["id"], "reset" if user["password_set_at"] else "invite"))
        elif a.do == "two-step-off":
            user = _user(db, a.email)
            two_step.switch_off(db, user["id"])
            end_sessions(db, user["id"])
            audit(db, user["tenant_id"], None, "person.two_step_off", user["id"], {"by": "server"})
            print("Two-step sign-in is off for this account.")
        else:
            for r in db.execute("SELECT * FROM system_problems ORDER BY since").fetchall() or [None]:
                print(f"PROBLEM {r['name']} since {r['since']:%Y-%m-%d %H:%M} UTC: {r['detail']}" if r else "No problems.")
            for r in db.execute("SELECT * FROM backups ORDER BY id DESC LIMIT 5").fetchall():
                print(f"{r['kind']} {r['finished_at']:%Y-%m-%d %H:%M} UTC {'ok' if r['ok'] else 'FAILED'} {(r['bytes'] or 0) / 1e6:.1f} MB {r['detail']}")


if __name__ == "__main__":
    main()
