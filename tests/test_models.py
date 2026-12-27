"""The parts of the definition of done that can be shown without hardware, for every one of the 38 catalogue models."""

import base64
import json
from datetime import timedelta

import pytest
from app.catalogue import FAMILIES
from app.docs import CHECKS, DOCS, PAGES
from app.engine import check_offline
from app.ingest import ingest

from adapters import support
from adapters.registry import metric_dictionary, uses_join
from simulator.encode import as_bytes, message, mqtt_messages, profile_of, uplink
from simulator.fleet import FLEET, GATEWAY
from simulator.physics import play
from tests.samples import ACCESS, SAMPLES

MODELS = [key for *_, rows in FAMILIES for key, *_ in rows]
UNIT = {d["model_key"]: d for d in reversed(FLEET)}  # the first unit of each model


def sample(model: str, event: str, when) -> tuple[str, bytes]:
    d = UNIT[model]
    if d["external_id"] in SAMPLES:
        return SAMPLES[d["external_id"]][1](event, when)
    values = play(d, when.timestamp(), 100)
    if profile_of(model)["decoder"] == "topics":
        topic, body = next(m for m in mqtt_messages(d, values, when, f"login-{d['external_id']}") if "bridge" not in m[0])
    else:
        topic, body = message(d, values, when, GATEWAY, ACCESS)
    return topic, as_bytes(body)


def state(db, model: str) -> dict:
    return db.execute("SELECT * FROM devices WHERE external_id = %s", [UNIT[model]["external_id"]]).fetchone()


def test_every_model_is_described_and_exercised():
    assert set(support._read("support.yaml")["models"]) == set(MODELS) == set(UNIT) - {"mqtt_device", "own_meter_node"}
    assert len(MODELS) == 38
    for key in MODELS:
        assert set(support.entry(key)["needs"]) <= set(support.documents())
        assert all(q["en"] and q["ar"] for q in support.entry(key).get("questions", []))
    guides = support._read("guides.yaml")
    assert set(guides["family"]) == {key for key, *_ in FAMILIES}
    for part in [*(p for g in guides["connection"].values() for p in g.values()), *guides["family"].values()]:
        assert part and all(s["en"] and s["ar"] for s in part)


def test_nothing_is_called_supported_without_proof(monkeypatch):
    assert {support.status(m) for m in MODELS} == {"simulated"}
    assert all(support.checks(m)["comparison"] == "blocked" and support.missing(m) for m in MODELS)
    proven = {**support.entry("leak_detector"), "evidence": {c: "proof" for c in support.CHECKS if c not in ("control", "comparison")}}
    monkeypatch.setattr(support, "entry", lambda model: proven)
    assert support.status("leak_detector") == "simulated"  # one check short
    proven["evidence"]["comparison"] = "proof"
    assert support.status("leak_detector") == "certified"
    proven["evidence"].pop("documents")
    assert support.status("leak_detector") == "simulated"


@pytest.mark.parametrize("name", PAGES)
def test_written_pages_are_current(name):
    assert (DOCS / name).read_text() == PAGES[name](), "Run: PYTHONPATH=.:backend uv run python -m app.docs"
    assert list(CHECKS) == list(support.CHECKS)


@pytest.mark.parametrize("model", MODELS)
def test_repeats_and_late_messages(db, at, model):
    first = sample(model, "a", at(0))
    assert ingest(db, *first, at(0)) == "accepted"
    before = state(db, model)
    kept = db.execute("SELECT count(*) AS n FROM telemetry_readings").fetchone()["n"]
    assert before["last_seen_at"] == at(0) and kept
    if profile_of(model)["decoder"] != "topics":  # an MQTT device that keeps its own format numbers nothing
        assert ingest(db, *first, at(5)) == "duplicate"
        assert ingest(db, *sample(model, "old", at(-600)), at(6)) == "accepted"
    assert state(db, model)["last_seen_at"] == at(0)
    newest = db.execute("SELECT DISTINCT observed_at FROM latest_device_state WHERE device_id = %s", [before["id"]]).fetchall()
    assert [r["observed_at"] for r in newest] == [at(0)]


@pytest.mark.parametrize("model", MODELS)
def test_damaged_messages_store_nothing(db, at, model):
    topic, payload = sample(model, "a", at(0))
    broken = [payload[:-3], b"\xff\x00", b"[]"]
    if uses_join(profile_of(model)):
        d, profile = UNIT[model], profile_of(model)
        port, data = uplink(d, profile, play(d, at(0).timestamp(), 100))
        body = json.loads(payload)
        for wrong in ({"data": base64.b64encode(data[:-1]).decode()}, {"data": base64.b64encode(data + b"\0").decode()},
                      {"data": ""}, {"fPort": port + 100}):
            broken.append(json.dumps(body | {"deduplicationId": f"w{len(broken)}"} | wrong).encode())
    for body in broken:
        assert ingest(db, topic, body, at(1)) in ("rejected", "quarantined", None), body
    assert not db.execute("SELECT 1 FROM telemetry_readings").fetchone()
    if profile_of(model)["decoder"] != "topics":  # an MQTT gateway that sends anything at all is alive
        assert state(db, model)["last_seen_at"] is None


@pytest.mark.parametrize("model", MODELS)
def test_going_silent_and_coming_back(db, at, model):
    """The demo rule waits 60 seconds after a device counts as offline."""
    d = state(db, model)
    ingest(db, *sample(model, "a", at(0)), at(0))
    silent = at(0) + timedelta(seconds=3 * d["expected_interval_s"] + 120)
    mine = "SELECT a.status FROM alarms a JOIN rules r ON r.id = a.rule_id WHERE a.device_id = %s AND r.kind = 'offline'"
    check_offline(db, silent)
    check_offline(db, silent + timedelta(seconds=120))
    assert [a["status"] for a in db.execute(mine, [d["id"]]).fetchall()] == ["active"]
    back = silent + timedelta(seconds=180)
    assert ingest(db, *sample(model, "b", back), back) == "accepted"
    check_offline(db, back + timedelta(seconds=1))
    assert [a["status"] for a in db.execute(mine, [d["id"]]).fetchall()] == ["cleared"]


@pytest.mark.parametrize("model", MODELS)
def test_one_customer_never_sees_anothers_unit(client, login, model):
    unit = UNIT[model]["external_id"]
    own = {d["external_id"]: d["id"] for d in client.get("/api/v1/devices", headers=login()).json()}
    other = login(tenant="farm")
    assert unit in own and unit not in {d["external_id"] for d in client.get("/api/v1/devices", headers=other).json()}
    for path in ("", "/raw-events"):
        assert client.get(f"/api/v1/devices/{own[unit]}{path}", headers=other).status_code == 404


def test_longest_messages_fit_the_slowest_data_rate(at):
    """51 bytes is the most a LoRaWAN device may send at the lowest data rate in EU868."""
    for model in MODELS:
        if uses_join(profile_of(model)):
            _, data = uplink(UNIT[model], profile_of(model), play(UNIT[model], at(0).timestamp(), 100))
            assert len(data) <= 51, model


def test_every_unit_has_something_to_show_on_the_dashboard(client, login):
    for d in client.get("/api/v1/devices", headers=login()).json():
        assert set(d["headline"]) & set(d["capabilities"]), d["name_en"]


def test_simulated_counters_never_run_backwards():
    for d in FLEET:
        counters = {}
        for hour in range(24 * 12):
            for key, value in play(d, 1_790_000_000 + hour * 1800, None).items():
                name = key[0] if isinstance(key, tuple) else key
                if name in metric_dictionary() and metric_dictionary()[name]["kind"] == "counter":
                    assert value >= counters.get(key, 0), (d["external_id"], key, hour)
                    counters[key] = value


def test_model_page(client, login):
    def get(key):
        return client.get(f"/api/v1/device-models/{key}", headers=login("viewer"))

    lamp = get("streetlight_single_pole").json()
    assert lamp["status"] == "simulated" and lamp["checks"]["comparison"] == "blocked"
    assert [c["kind"] for c in lamp["commands"]] == ["lamp", "dimming"] and "lamp_energy_kwh" in lamp["measures"]
    assert set(lamp["guide"]) == {"install", "check", "diagnose", "replace"} and lamp["questions"][0]["ar"]
    assert get("hvac_digital_input").json()["mapped"]
    assert "checks" not in get("mqtt_device").json() and get("nothing").status_code == 404
    for model in MODELS:
        assert get(model).status_code == 200
