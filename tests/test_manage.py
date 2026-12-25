"""Managing devices, assets and rules, and what that does to alarms already open."""

import uuid
from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from app.ingest import ingest
from psycopg.rows import dict_row

from tests.samples import tank

V1 = "/api/v1"
NAMES = {"name_en": "x", "name_ar": "x"}
GEOMETRY = {"sensor_height_m": 3.2, "full_level_m": 3}


@pytest.fixture
def ctx(client, login):
    h = login()

    def call(method, path, status=200, headers=h, **body):
        if (method, path) == ("POST", "devices"):
            body.setdefault("app_key", "00" * 16)
        r = client.request(method, f"{V1}/{path}", json=body or None, headers=headers)
        assert r.status_code == status, (method, path, r.status_code, r.text)
        return r.json() if r.content else None
    call.site = call("GET", "sites")[0]["id"]
    call.gateway = next(d for d in call("GET", "devices") if d["family_key"] == "gateway")["id"]
    return call


@pytest.fixture
def low_tank(ctx, database):
    """A new tank and sensor with a rule on the asset, already 80 seconds into a low level."""
    eui = uuid.uuid4().hex[:16]
    asset = ctx("POST", "assets", 201, site_id=ctx.site, asset_type="tank", **NAMES)["id"]
    device = ctx("POST", "devices", 201, site_id=ctx.site, asset_id=asset, model_key="water_level_lorawan",
                 external_id=eui, install=GEOMETRY, expected_interval_s=10, **NAMES)["id"]
    rule = {**NAMES, "kind": "threshold", "asset_id": asset, "metric": "level_pct", "comparator": "lt",
            "threshold": 20, "clear_threshold": 25, "duration_s": 30, "severity": "warning"}
    rule_id = ctx("POST", "rules", 201, **rule)["id"]
    clock = {"t": datetime.now(UTC) - timedelta(seconds=300)}

    def low(seconds):
        with psycopg.connect(database, row_factory=dict_row) as conn:
            for _ in range(0, seconds, 10):
                clock["t"] += timedelta(seconds=10)
                ingest(conn, *tank(15, uuid.uuid4().hex, clock["t"], eui))

    def alarms():
        return [a for a in ctx("GET", "alarms") if a["device_id"] == device]
    low(80)
    assert [a["status"] for a in alarms()] == ["active"]
    return {"asset": asset, "device": device, "rule": rule, "rule_id": rule_id, "low": low, "alarms": alarms}


def test_disabling_a_rule_ends_its_alarm(ctx, low_tank):
    ctx("PATCH", f"rules/{low_tank['rule_id']}", enabled=False)
    low_tank["low"](60)
    assert [a["status"] for a in low_tank["alarms"]()] == ["cleared"]


def test_edited_rule_is_judged_afresh_and_keeps_one_job(ctx, low_tank):
    changed = ctx("PUT", f"rules/{low_tank['rule_id']}", **{**low_tank["rule"], "threshold": 18})
    assert changed["threshold"] == 18
    assert [a["status"] for a in low_tank["alarms"]()] == ["cleared"]
    low_tank["low"](60)
    alarms = low_tank["alarms"]()
    assert [a["status"] for a in alarms] == ["active", "cleared"]
    assert len({a["work_order_id"] for a in alarms}) == 1


def test_moving_a_device_ends_the_old_assets_alarm(ctx, low_tank):
    other = ctx("POST", "assets", 201, site_id=ctx.site, asset_type="tank", **NAMES)["id"]
    ctx("PATCH", f"devices/{low_tank['device']}", asset_id=other)
    low_tank["low"](60)
    assert [a["status"] for a in low_tank["alarms"]()] == ["cleared"]


def test_only_unused_things_can_be_deleted(ctx, low_tank):
    ctx("DELETE", f"devices/{low_tank['device']}", 409)
    ctx("DELETE", f"assets/{low_tank['asset']}", 409)
    d = ctx("POST", "devices", 201, site_id=ctx.site, model_key="waste_level", external_id="a84041000181e003",
            expected_interval_s=60, **NAMES)["id"]
    ctx("DELETE", f"devices/{d}", 204)
    ctx("GET", f"devices/{d}", 404)


@pytest.mark.parametrize("model,install", [
    ("water_level_lorawan", {"sensor_height_m": 2, "full_level_m": 3}),
    ("water_level_lorawan", {"sensor_height_m": 3}),
    ("water_level_lorawan", {"sensor_height_m": 3, "full_level_m": 0}),
    ("waste_level", {"empty_distance_m": 0.2, "full_distance_m": 1}),
    ("waste_level", GEOMETRY),
])
def test_impossible_measurements_are_refused(ctx, model, install):
    ctx("POST", "devices", 422, site_id=ctx.site, model_key=model, external_id="geo", install=install,
        expected_interval_s=60, **NAMES)


def test_wired_device_needs_a_real_gateway(ctx):
    controller = {**NAMES, "site_id": ctx.site, "model_key": "hvac_edge_controller_mai_2026",
                  "external_id": f"m-{uuid.uuid4()}", "expected_interval_s": 60}
    ctx("POST", "devices", 422, **controller)
    not_gateway = next(d for d in ctx("GET", "devices") if d["family_key"] != "gateway")["id"]
    ctx("POST", "devices", 422, **controller, gateway_device_id=not_gateway)
    made = ctx("POST", "devices", 201, **controller, gateway_device_id=ctx.gateway)["id"]
    ctx("PATCH", f"devices/{made}", 422, gateway_device_id=None)
    ctx("PATCH", f"devices/{ctx.gateway}", 422, gateway_device_id=ctx.gateway)


def test_other_tenant_and_lower_roles_cannot_manage(ctx, login, low_tank):
    paths = [("DELETE", f"devices/{low_tank['device']}", {}), ("DELETE", f"assets/{low_tank['asset']}", {}),
             ("PUT", f"rules/{low_tank['rule_id']}", low_tank["rule"])]
    for method, path, body in paths:
        ctx(method, path, 404, headers=login("admin", "farm"), **body)
        ctx(method, path, 403, headers=login("operator"), **body)


def test_models_say_what_the_form_must_ask(ctx):
    models = {m["key"]: m for m in ctx("GET", "device-models")}
    assert models["water_level_lorawan"]["install_fields"]["required"] == ["sensor_height_m", "full_level_m"]
    assert models["energy_single_phase_din"]["protocol"] == "modbus"
    assert models["waste_gps"]["profile_version"] is None
