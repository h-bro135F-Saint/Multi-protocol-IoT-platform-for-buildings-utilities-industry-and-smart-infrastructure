"""Signing in, passwords, two-step sign-in, people and the wall between customers."""

import re
import time
import uuid

import psycopg
import pytest
from app import accounts, two_step
from app.accounts import send_account_mail
from app.auth import as_customer
from app.config import settings
from psycopg.rows import dict_row

V1 = "/api/v1"
GOOD = "a quiet morning in Jeddah"


@pytest.fixture
def clean(database):
    """Committed changes are undone by hand, because these tests go through the API."""
    def wipe():
        with psycopg.connect(database) as conn:
            conn.execute("TRUNCATE sign_in_failures, account_mails, account_links, recovery_codes")
            conn.execute("""UPDATE users SET totp_secret = NULL, totp_waiting = NULL, totp_step = NULL, active = true,
                            password_hash = (SELECT password_hash FROM users WHERE email = 'viewer@demo.example')""")
            conn.execute("UPDATE tenants SET two_step_required = false")
    wipe()
    yield
    wipe()


@pytest.fixture
def mails(monkeypatch):
    sent = []
    monkeypatch.setattr(settings(), "smtp_host", "mail.example")
    monkeypatch.setattr(accounts, "send_mail", sent.append)
    return sent


@pytest.fixture
def conn(database):
    with psycopg.connect(database, row_factory=dict_row, autocommit=True) as c:
        yield c


def sign_in(client, email="operator@demo.example", password="demo-password", code="", **headers):
    r = client.post(f"{V1}/auth/login", json={"email": email, "password": password, "code": code}, headers=headers)
    client.cookies.clear()
    return r


def bearer(r):
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def token_of(mail):
    return re.search(r"/password#(\S+)", mail.get_content()).group(1)


def now_code(secret, ahead=0):
    return two_step.code_at(secret, int(time.time()) // 30 + ahead)


# Signing in -----------------------------------------------------------------------------------------------------------


def test_five_wrong_passwords_close_the_door_for_a_while(client, clean, conn):
    for _ in range(5):
        assert sign_in(client, password="wrong").status_code == 401
    r = sign_in(client)
    assert r.status_code == 429 and r.headers["retry-after"] == "900"
    assert sign_in(client, "viewer@demo.example").status_code == 200  # someone else at the same place
    conn.execute("UPDATE sign_in_failures SET at = at - interval '16 minutes'")
    assert sign_in(client).status_code == 200
    assert conn.execute("SELECT count(*) AS n FROM sign_in_failures").fetchone()["n"] == 0


def test_unknown_emails_are_counted_and_answered_the_same(client, clean):
    known_, unknown = [[sign_in(client, e, "wrong") for _ in range(6)] for e in ("operator@demo.example", "nobody@demo.example")]
    assert [(r.status_code, r.json()) for r in known_] == [(r.status_code, r.json()) for r in unknown]


def test_a_stranger_elsewhere_does_not_lock_the_owner_out(client, clean, monkeypatch):
    monkeypatch.setattr(settings(), "proxies", 1)
    for _ in range(6):
        sign_in(client, password="wrong", **{"X-Forwarded-For": "203.0.113.9"})
    assert sign_in(client, **{"X-Forwarded-For": "203.0.113.9"}).status_code == 429
    assert sign_in(client, **{"X-Forwarded-For": "198.51.100.4"}).status_code == 200
    # What the caller adds in front is not believed; our own server's entry is the last one.
    assert sign_in(client, password="wrong", **{"X-Forwarded-For": "1.1.1.1, 203.0.113.9"}).status_code == 429


def test_guessing_from_many_places_is_stopped_too(client, clean, conn):
    who = accounts.fingerprint("operator@demo.example")
    for i in range(30):
        conn.execute("INSERT INTO sign_in_failures (email_hash, ip, kind) VALUES (%s,%s,'password')", [who, f"10.0.0.{i}"])
    assert sign_in(client).status_code == 429


def test_signing_out_ends_the_session_on_the_server(client, clean):
    a, b = bearer(sign_in(client)), bearer(sign_in(client))
    assert len(client.get(f"{V1}/auth/sessions", headers=a).json()) >= 2
    assert client.post(f"{V1}/auth/logout", headers=a).status_code == 204
    assert client.get(f"{V1}/devices", headers=a).status_code == 401
    assert client.get(f"{V1}/devices", headers=b).status_code == 200
    c = bearer(sign_in(client))
    assert client.post(f"{V1}/auth/sessions/end-others", headers=c).status_code == 204
    assert client.get(f"{V1}/devices", headers=b).status_code == 401
    assert [s["this"] for s in client.get(f"{V1}/auth/sessions", headers=c).json()] == [True]


# Passwords ------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("password", "fine"), [
    (GOOD, True), ("short", False), ("aaaaaaaaaaaaaa", False), ("abcabcabcabcabc", False), ("operator1234", False), ("operator and a long walk", True)])
def test_what_makes_a_password_good_enough(password, fine):
    try:
        accounts.check_password(password, "operator@demo.example")
        assert fine
    except accounts.HTTPException as exc:
        assert not fine and exc.status_code == 422


def test_changing_the_password(client, clean, mails, conn):
    here, there = bearer(sign_in(client)), bearer(sign_in(client))
    change = lambda **b: client.put(f"{V1}/auth/password", json=b, headers=here)
    assert change(current="wrong", password=GOOD).status_code == 422
    assert change(current="demo-password", password="short").status_code == 422
    assert change(current="demo-password", password="demo-password").status_code == 422
    assert change(current="demo-password", password=GOOD).status_code == 204
    assert client.get(f"{V1}/auth/me", headers=here).status_code == 200
    assert client.get(f"{V1}/auth/me", headers=there).status_code == 401
    assert sign_in(client).status_code == 401 and sign_in(client, password=GOOD).status_code == 200
    assert send_account_mail(conn) and "password was changed" in mails[0]["Subject"]


def test_a_forgotten_password(client, clean, mails, conn):
    assert client.post(f"{V1}/auth/forgot", json={"email": " Operator@demo.example "}).status_code == 204
    assert client.post(f"{V1}/auth/forgot", json={"email": "nobody@demo.example"}).status_code == 204
    before = bearer(sign_in(client))
    assert send_account_mail(conn) and not send_account_mail(conn)
    token = token_of(mails[0])
    assert token not in str(conn.execute("SELECT * FROM account_links").fetchall())
    assert client.post(f"{V1}/auth/link", json={"token": token}).json() == {"kind": "reset", "email": "operator@demo.example"}
    use = lambda p: client.post(f"{V1}/auth/link/password", json={"token": token, "password": p}).status_code
    assert (use("short"), use(GOOD), use(GOOD + "!")) == (422, 204, 410)
    assert client.get(f"{V1}/auth/me", headers=before).status_code == 401
    assert sign_in(client, password=GOOD).status_code == 200


def test_links_expire_and_a_new_one_replaces_the_old(client, clean, mails, conn):
    for _ in range(5):
        client.post(f"{V1}/auth/forgot", json={"email": "operator@demo.example"})
    while send_account_mail(conn):
        pass
    assert len(mails) == 3  # no more than three an hour, however often it is asked
    look = lambda i: client.post(f"{V1}/auth/link", json={"token": token_of(mails[i])}).status_code
    assert (look(0), look(2)) == (410, 200)
    conn.execute("UPDATE account_links SET expires_at = now() - interval '1 second' WHERE used_at IS NULL")
    assert look(2) == 410


def test_a_mail_server_that_is_down_is_tried_again(clean, conn, client, mails, monkeypatch):
    client.post(f"{V1}/auth/forgot", json={"email": "operator@demo.example"})

    def down(_):
        raise ConnectionRefusedError
    monkeypatch.setattr(accounts, "send_mail", down)
    assert send_account_mail(conn)
    assert conn.execute("SELECT count(*) AS n FROM account_links").fetchone()["n"] == 0  # no link nobody received
    row = conn.execute("SELECT status, attempts, next_at > now() AS later FROM account_mails").fetchone()
    assert row == {"status": "pending", "attempts": 1, "later": True}


# Two-step sign-in -----------------------------------------------------------------------------------------------------


def test_codes_follow_the_standard():
    import base64
    secret = base64.b32encode(b"12345678901234567890").decode()
    assert [two_step.code_at(secret, t // 30) for t in (59, 1111111109, 20000000000)] == ["287082", "081804", "353130"]  # RFC 6238, last six


def switch_on(client, headers):
    begun = client.post(f"{V1}/auth/two-step", json={"password": "demo-password"}, headers=headers).json()
    assert begun["address"].startswith("otpauth://totp/IoT%20platform:operator%40demo.example?secret=")
    assert client.post(f"{V1}/auth/two-step/confirm", json={"code": "000000"}, headers=headers).status_code in (422, 200)
    r = client.post(f"{V1}/auth/two-step/confirm", json={"code": now_code(begun["secret"], -1)}, headers=headers)
    return begun["secret"], r.json()["recovery_codes"]


def test_two_step_sign_in(client, clean, conn):
    h, other = bearer(sign_in(client)), bearer(sign_in(client))
    assert client.post(f"{V1}/auth/two-step", json={"password": "wrong"}, headers=h).status_code == 422
    secret, recovery = switch_on(client, h)
    assert secret not in str(conn.execute("SELECT * FROM users").fetchall()) and len(set(recovery)) == 10
    assert client.get(f"{V1}/auth/me", headers=other).status_code == 401
    r = sign_in(client)
    assert r.status_code == 401 and r.json()["detail"] == "Code needed"
    assert sign_in(client, code="12345").json()["detail"] == "Wrong code"
    assert sign_in(client, password="wrong", code=now_code(secret)).json()["detail"] == "Wrong email or password"
    code = now_code(secret)
    assert sign_in(client, code=f"{code[:3]} {code[3:]}").status_code == 200
    assert sign_in(client, code=code).status_code == 401  # seen over the shoulder, it is already worthless
    assert sign_in(client, code=recovery[0].lower()).status_code == 200
    assert sign_in(client, code=recovery[0]).status_code == 401
    h = bearer(sign_in(client, code=recovery[1]))
    assert client.post(f"{V1}/auth/two-step/off", json={"password": "demo-password"}, headers=h).status_code == 204
    assert sign_in(client).status_code == 200


def test_codes_cannot_be_guessed_from_many_places(client, clean, conn):
    switch_on(client, bearer(sign_in(client)))
    who = accounts.fingerprint("operator@demo.example")
    for i in range(50):
        conn.execute("INSERT INTO sign_in_failures (email_hash, ip, kind, at) VALUES (%s,%s,'code', now() - interval '5 hours')", [who, f"10.0.0.{i}"])
    assert sign_in(client, code="000000").status_code == 429


def test_an_organisation_can_require_it(client, clean, login, conn):
    admin = login("admin")
    require = lambda on: client.put(f"{V1}/people/two-step", json={"two_step_required": on}, headers=admin).status_code
    assert require(True) == 409  # the admin's own account first
    conn.execute("UPDATE users SET totp_secret = %s WHERE email = 'admin@demo.example'", [two_step.new_secret()[1]])
    assert require(True) == 204
    h = bearer(sign_in(client))
    assert client.get(f"{V1}/auth/me", headers=h).json()["two_step_needed"]
    assert client.get(f"{V1}/devices", headers=h).status_code == 403
    switch_on(client, h)
    assert client.get(f"{V1}/devices", headers=h).status_code == 200
    assert client.post(f"{V1}/auth/two-step/off", json={"password": "demo-password"}, headers=h).status_code == 409


# People ---------------------------------------------------------------------------------------------------------------


@pytest.fixture
def invited(client, clean, login, mails, conn):
    email = f"new-{uuid.uuid4().hex[:8]}@demo.example"
    r = client.post(f"{V1}/people", json={"name": "Huda", "email": email.upper(), "role": "technician"}, headers=login("admin"))
    assert r.status_code == 201, r.text
    yield r.json()
    # Other tests look for "the" technician.
    for table in ("account_mails", "account_links", "sessions", "user_tenant_roles"):
        conn.execute(f"DELETE FROM {table} WHERE user_id = %s", [r.json()["id"]])
    conn.execute("DELETE FROM audit_events WHERE actor_id = %s", [r.json()["id"]])
    conn.execute("UPDATE rules SET assignee_id = NULL WHERE assignee_id = %s", [r.json()["id"]])
    conn.execute("DELETE FROM users WHERE id = %s", [r.json()["id"]])


def test_inviting_someone(client, login, mails, conn, invited):
    assert invited["invited"] and invited["role"] == "technician"
    assert sign_in(client, invited["email"], "").status_code == 401
    assert send_account_mail(conn)
    text = mails[0].get_content()
    assert "Hello Huda" in text and "مرحبًا Huda" in text and mails[0]["To"] == invited["email"]
    assert client.post(f"{V1}/auth/link/password", json={"token": token_of(mails[0]), "password": GOOD}).status_code == 204
    h = bearer(sign_in(client, invited["email"], GOOD))
    assert client.get(f"{V1}/auth/me", headers=h).json()["role"] == "technician"
    assert client.post(f"{V1}/people", json={"name": "x", "email": invited["email"], "role": "viewer"}, headers=login("admin")).status_code == 409


def test_someone_who_leaves(client, login, mails, conn, invited, database):
    admin, one = login("admin"), f"{V1}/people/{invited['id']}"
    rule = conn.execute("""SELECT r.id FROM rules r JOIN tenants t ON t.id = r.tenant_id WHERE t.slug = 'demo' AND r.assignee_id IS NULL
                           LIMIT 1""").fetchone()["id"]
    conn.execute("UPDATE rules SET assignee_id = %s WHERE id = %s", [invited["id"], rule])
    send_account_mail(conn)
    assert client.patch(one, json={"active": False}, headers=admin).json()["active"] is False
    assert conn.execute("SELECT assignee_id FROM rules WHERE id = %s", [rule]).fetchone()["assignee_id"] is None
    assert client.post(f"{V1}/auth/link", json={"token": token_of(mails[0])}).status_code == 410
    assert client.post(f"{one}/link", headers=admin).status_code == 409


def test_a_changed_role_counts_at_once(client, login, mails, conn, invited):
    send_account_mail(conn)
    client.post(f"{V1}/auth/link/password", json={"token": token_of(mails[0]), "password": GOOD})
    h = bearer(sign_in(client, invited["email"], GOOD))
    assert client.get(f"{V1}/people", headers=h).status_code == 403
    client.patch(f"{V1}/people/{invited['id']}", json={"role": "admin"}, headers=login("admin"))
    assert client.get(f"{V1}/people", headers=h).status_code == 200
    client.patch(f"{V1}/people/{invited['id']}", json={"active": False}, headers=login("admin"))
    assert client.get(f"{V1}/people", headers=h).status_code == 401


def test_admins_cannot_lock_themselves_out_or_reach_others(client, clean, login, conn):
    h = login("admin")
    me = client.get(f"{V1}/auth/me", headers=h).json()["id"]
    assert client.patch(f"{V1}/people/{me}", json={"role": "viewer"}, headers=h).status_code == 409
    assert client.patch(f"{V1}/people/{me}", json={"active": False}, headers=h).status_code == 409
    other = conn.execute("SELECT id FROM users WHERE email = 'admin@farm.example'").fetchone()["id"]
    assert client.patch(f"{V1}/people/{other}", json={"active": False}, headers=h).status_code == 404
    assert client.post(f"{V1}/people/{other}/two-step/off", headers=h).status_code == 404
    assert str(other) not in client.get(f"{V1}/people", headers=h).text
    for who in ("operator", "technician", "viewer"):
        assert client.get(f"{V1}/people", headers=login(who)).status_code == 403
        assert client.get(f"{V1}/audit", headers=login(who)).status_code == 403


def test_the_audit_log(client, clean, login, conn):
    login("admin", "farm")
    sign_in(client, password="wrong")
    rows = client.get(f"{V1}/audit", params={"about": "login"}, headers=login("admin")).json()
    assert {r["action"] for r in rows} <= {"login", "login.failed"} and any(r["action"] == "login.failed" for r in rows)
    ids = [r["id"] for r in rows]
    assert ids == sorted(ids, reverse=True)
    if len(ids) > 1:
        assert client.get(f"{V1}/audit", params={"about": "login", "before": ids[0]}, headers=login("admin")).json()[0]["id"] == ids[1]
    theirs = {r["id"] for r in conn.execute("SELECT id FROM audit_events WHERE tenant_id = (SELECT id FROM tenants WHERE slug = 'farm')")}
    assert theirs and not theirs & set(ids)


# The wall between customers -------------------------------------------------------------------------------------------


def test_every_table_is_behind_the_wall(db):
    """A new table fails here until someone has decided who may see it."""
    open_ = {"device_families", "device_models", "device_profiles", "worker_heartbeat"}
    rows = db.execute("""SELECT relname, relrowsecurity AS wall, has_table_privilege('iot_api', oid, 'SELECT') AS seen FROM pg_class
                         WHERE relnamespace = 'public'::regnamespace AND relkind IN ('r','p')""").fetchall()
    assert {r["relname"] for r in rows if r["seen"] and not r["wall"]} == open_
    hidden = {r["relname"] for r in rows if not r["seen"] and not db.execute(
        "SELECT has_any_column_privilege('iot_api', %s, 'SELECT') AS some", [r["relname"]]).fetchone()["some"]}
    assert hidden == {"alembic_version", "sessions", "sign_in_failures", "recovery_codes", "account_links", "account_mails",
                      "quarantined_messages", "system_problems", "backups"}


def test_a_query_that_forgets_the_customer_still_sees_one(db, login):
    for tenant in ("demo", "farm"):
        login("admin", tenant)
    both = {r["slug"]: r["id"] for r in db.execute("SELECT id, slug FROM tenants").fetchall()}
    everything = {t: db.execute(f"SELECT count(*) AS n FROM {t}").fetchone()["n"] for t in ("devices", "sites", "users", "rules", "audit_events")}
    as_customer(db, both["farm"])
    for table, n in everything.items():
        assert 0 < db.execute(f"SELECT count(*) AS n FROM {table}").fetchone()["n"] < n, table
    assert [r["slug"] for r in db.execute("SELECT slug FROM tenants")] == ["farm"]
    assert db.execute("UPDATE devices SET name_en = 'x' WHERE tenant_id = %s", [both["demo"]]).rowcount == 0
    for bad in ("SELECT password_hash FROM users", "UPDATE user_tenant_roles SET role = 'admin'", "DELETE FROM audit_events",
                f"INSERT INTO sites (tenant_id, name_en, name_ar) VALUES ('{both['demo']}', 'x', 'x')"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege), db.transaction():
            db.execute(bad)
