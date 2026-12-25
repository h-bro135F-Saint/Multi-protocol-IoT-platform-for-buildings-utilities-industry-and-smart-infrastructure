import uuid

import psycopg
import pytest
from app.ingest import ingest
from app.main import app
from psycopg.rows import dict_row

from tests.samples import TANK, tank

V1 = "/api/v1"


@pytest.fixture(scope="module")
def incident(database, client):
    """One committed low-tank incident in the demo tenant."""
    from datetime import UTC, datetime, timedelta
    start = datetime.now(UTC) - timedelta(seconds=80)
    with psycopg.connect(database, row_factory=dict_row) as conn:
        for s in range(0, 80, 10):
            ingest(conn, *tank(15, f"api{s}", start + timedelta(seconds=s)))
        return conn.execute("SELECT id AS alarm_id, work_order_id, device_id, asset_id, rule_id FROM alarms").fetchone()


def test_wrong_password_and_no_session(client):
    for email in ("admin@demo.example", "nobody@demo.example"):
        r = client.post(f"{V1}/auth/login", json={"email": email, "password": "wrong"})
        assert (r.status_code, r.json()["detail"]) == (401, "Wrong email or password")
    assert client.get(f"{V1}/devices", headers={"Authorization": "Bearer nonsense"}).status_code == 401


def test_every_route_needs_a_session(client):
    """Walks the real route list, so a new route without a login check fails here."""
    paths = client.get("/openapi.json").json()["paths"]
    checked = 0
    for path, methods in paths.items():
        if path in ("/health", f"{V1}/auth/login", f"{V1}/auth/logout"):
            continue
        for method in methods:
            url = path
            while "{" in url:
                url = url[:url.index("{")] + str(uuid.uuid4()) + url[url.index("}") + 1:]
            assert client.request(method, url, json={}).status_code == 401, (method, path)
            checked += 1
    assert checked >= 25


def test_dashboard_data(client, login, incident):
    h = login("viewer")
    devices = client.get(f"{V1}/devices", headers=h).json()
    assert len({d["family_key"] for d in devices}) == 10
    sensor = next(d for d in devices if d["external_id"] == TANK)
    assert sensor["online"] and sensor["timezone"] == "Asia/Riyadh"
    assert client.get(f"{V1}/overview", headers=h).json()["alarms"] == {"open": 1, "critical": 1}
    assert len(client.get(f"{V1}/device-models", headers=h).json()) == 39
    q = client.get(f"{V1}/telemetry/query", headers=h,
                   params={"device_id": sensor["id"], "metric": "level_pct"}).json()
    values = [p["avg"] for p in q["series"][0]["points"]]
    assert None in values and 0 not in values
    assert [v for v in values if v is not None] == pytest.approx([15] * sum(v is not None for v in values))


def test_other_tenant_sees_and_changes_nothing(client, login, incident):
    farm = login("admin", "farm")
    ids = {k: str(v) for k, v in incident.items()}
    for path in ("devices", "assets", "sites", "rules", "alarms", "work-orders", "technicians", "telemetry/latest"):
        mine = client.get(f"{V1}/{path}", headers=login()).json()
        theirs = client.get(f"{V1}/{path}", headers=farm).json()
        key = "device_id" if path == "telemetry/latest" else "id"
        assert mine and not {r[key] for r in mine} & {r[key] for r in theirs}, path
    overview = client.get(f"{V1}/overview", headers=farm).json()
    assert overview["alarms"]["open"] == 0 and overview["messages_24h"]["accepted"] == 0

    d, a, w = ids["device_id"], ids["alarm_id"], ids["work_order_id"]
    site = client.get(f"{V1}/sites", headers=farm).json()[0]["id"]
    demo_site = client.get(f"{V1}/sites", headers=login()).json()[0]["id"]
    demo_tech = client.get(f"{V1}/technicians", headers=login()).json()[0]["id"]
    names = {"name_en": "x", "name_ar": "x"}
    new_device = {**names, "model_key": "waste_level", "external_id": "a84041000181e001", "expected_interval_s": 60}
    threshold = {**names, "kind": "threshold", "metric": "level_pct", "comparator": "lt", "threshold": 1,
                 "clear_threshold": 2, "severity": "info"}
    attempts = [
        ("GET", f"devices/{d}", None), ("GET", f"devices/{d}/raw-events", None),
        ("PATCH", f"devices/{d}", {"name_en": "stolen"}),
        ("GET", f"telemetry/query?device_id={d}&metric=level_pct", None),
        ("POST", f"alarms/{a}/acknowledge", None), ("PATCH", f"rules/{ids['rule_id']}", {"enabled": False}),
        ("POST", f"work-orders/{w}/status", {"status": "in_progress"}),
        ("POST", f"work-orders/{w}/notes", {"body": "hi"}), ("POST", f"work-orders/{w}/assign", {"assignee_id": demo_tech}),
        ("POST", "assets", {**names, "site_id": demo_site, "asset_type": "tank"}),
        ("POST", "assets", {**names, "site_id": site, "parent_id": ids["asset_id"], "asset_type": "tank"}),
        ("POST", "devices", {**new_device, "site_id": demo_site}),
        ("POST", "devices", {**new_device, "site_id": site, "asset_id": ids["asset_id"]}),
        ("POST", "devices", {**new_device, "site_id": site, "gateway_device_id": d}),
        ("POST", "rules", {**threshold, "asset_id": ids["asset_id"]}), ("POST", "rules", {**threshold, "device_id": d}),
    ]
    for method, path, body in attempts:
        r = client.request(method, f"{V1}/{path}", json=body, headers=farm)
        assert r.status_code == 404, (method, path, r.text)


def test_database_itself_refuses_a_cross_tenant_link(db, incident):
    farm = db.execute("SELECT id FROM tenants WHERE slug='farm'").fetchone()["id"]
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        db.execute("""INSERT INTO rules (tenant_id, name_en, name_ar, kind, device_id, severity)
                      VALUES (%s,'x','x','offline',%s,'info')""", [farm, incident["device_id"]])


def test_roles(client, login, incident):
    w, a = incident["work_order_id"], incident["alarm_id"]
    viewer, tech, operator = login("viewer"), login("technician"), login("operator")
    assert client.post(f"{V1}/alarms/{a}/acknowledge", headers=viewer).status_code == 403
    assert client.post(f"{V1}/work-orders/{w}/notes", json={"body": "x"}, headers=viewer).status_code == 403
    person = client.get(f"{V1}/technicians", headers=operator).json()[0]
    assert client.post(f"{V1}/work-orders/{w}/assign", json={"assignee_id": person["id"]}, headers=tech).status_code == 403
    assert client.post(f"{V1}/devices", json={}, headers=operator).status_code == 403


def test_job_from_alarm_to_close_out(client, login, incident):
    w, a = incident["work_order_id"], incident["alarm_id"]
    operator, tech = login("operator"), login("technician")
    assert client.post(f"{V1}/alarms/{a}/acknowledge", headers=operator).json()["status"] == "acknowledged"
    assert client.post(f"{V1}/alarms/{a}/acknowledge", headers=operator).status_code == 409
    person = client.get(f"{V1}/technicians", headers=operator).json()[0]
    assert client.post(f"{V1}/work-orders/{w}/assign", json={"assignee_id": person["id"]},
                       headers=operator).json()["assignee"] == "Demo technician"

    def move(**body):
        return client.post(f"{V1}/work-orders/{w}/status", json=body, headers=tech)
    assert move(status="closed", note="x").status_code == 409
    assert move(status="in_progress").status_code == 200
    assert move(status="closed").status_code == 422
    done = move(status="closed", note="Refilled the tank").json()
    assert done["status"] == "closed" and done["closed_at"]
    assert [(n["kind"], n["body"]) for n in done["notes"]] == [
        ("assignment", "Demo technician"), ("status", "in_progress"), ("status", "closed"), ("note", "Refilled the tank")]
    assert client.post(f"{V1}/work-orders/{w}/notes", json={"body": "late"}, headers=tech).status_code == 409


def test_register_device_and_link_asset(client, login):
    h = login()
    site = client.get(f"{V1}/sites", headers=h).json()[0]["id"]
    asset = client.post(f"{V1}/assets", headers=h, json={
        "site_id": site, "asset_type": "bin", "name_en": "Bin 2", "name_ar": "حاوية 2"}).json()["id"]
    body = {"site_id": site, "model_key": "waste_level", "external_id": "a84041000181e002", "app_key": "00" * 16, "name_en": "Bin 2", "name_ar": "حاوية 2",
            "install": {"empty_distance_m": 1, "full_distance_m": 0.1}, "expected_interval_s": 3600}
    created = client.post(f"{V1}/devices", json=body, headers=h)
    assert created.status_code == 201 and created.json()["online"] is False
    assert client.post(f"{V1}/devices", json=body, headers=h).status_code == 409
    assert client.post(f"{V1}/devices", json={**body, "external_id": "b3", "model_key": "waste_gps"},
                       headers=h).status_code == 422
    r = client.patch(f"{V1}/devices/{created.json()['id']}", json={"asset_id": asset}, headers=h)
    assert r.json()["asset_en"] == "Bin 2"


def test_rule_validation(client, login):
    r = client.post(f"{V1}/rules", headers=login(), json={
        "name_en": "x", "name_ar": "x", "kind": "threshold", "device_id": str(uuid.uuid4()), "metric": "level_pct",
        "comparator": "lt", "threshold": 20, "clear_threshold": 10, "severity": "info"})
    assert r.status_code == 422


def test_health_needs_no_login(client):
    assert client.get("/health").json()["database"] == "ok"
    assert app.version
