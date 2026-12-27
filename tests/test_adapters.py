import base64
import json

import pytest
from app.catalogue import FAMILIES

from adapters.common.envelope import DecodeError, NativeMessage
from adapters.registry import (
    WIDTH,
    DeviceContext,
    capabilities,
    decode,
    metric_dictionary,
    profiles,
    register_reads,
)
from connectors.parse import parse as parse_common
from simulator.encode import as_bytes, message, mqtt_messages, profile_of, uplink
from simulator.fleet import FLEET, GATEWAY
from simulator.physics import play
from tests.samples import ACCESS, SAMPLES, TANK, collected, lorawan, pointed

BY_ID = {d["external_id"]: d for d in FLEET}


def parse(topic, payload, below=""):
    if not topic.startswith("from-device/"):
        return parse_common(topic, payload)
    rest = topic.split("/", 2)[2]
    return NativeMessage(protocol="mqtt", external_id="", event_id="e", observed_at="2026-01-01T00:00:00Z", payload={
        "topic": rest[len(below) + 1:] if below else rest, "body": json.loads(payload)})


def run(external_id, topic_payload, install=None):
    d = BY_ID[external_id]
    profile = profile_of(d["model_key"])
    ctx = DeviceContext(d["install"] if install is None else install, d.get("points", profile.get("points", [])))
    return profile, decode(profile, parse(*topic_payload, d.get("topic", "")), ctx)


@pytest.mark.parametrize("device", SAMPLES)
def test_hand_worked_sample(device, at):
    _, build, expected = SAMPLES[device]
    _, metrics = run(device, build("e1", at(0)))
    want = {k if isinstance(k, tuple) else (k, ""): v for k, v in expected.items()}
    assert {(m.name, m.channel): m.value for m in metrics} == pytest.approx(want)
    assert all(m.quality == "good" for m in metrics)


@pytest.mark.parametrize("device", BY_ID)
def test_simulated_device_keeps_the_contract(device, at):
    """Everything a device sends is a known metric, with the dictionary's unit, that its profile declares."""
    d = BY_ID[device]
    when = at(0)
    values, metrics = play(d, when.timestamp(), 100), []
    if profile_of(d["model_key"])["decoder"] == "topics":
        messages = mqtt_messages(d, values, when, "login-x")
    else:
        messages = [message(d, values, when, GATEWAY, ACCESS)]
        if profile_of(d["model_key"])["decoder"] == "slots":
            port, data = uplink(d, profile_of(d["model_key"]), values, health=True)
            messages.append((messages[0][0], messages[0][1] | {"fPort": port, "data": base64.b64encode(data).decode()}))
    for topic, body in messages:
        profile, part = run(device, (topic, as_bytes(body)))
        metrics += part
    assert {m.name for m in metrics} == capabilities(profile, BY_ID[device].get("points"))
    assert all(m.unit == metric_dictionary()[m.name]["unit"] and m.quality == "good" for m in metrics)


def test_catalogue_is_complete():
    assert [len(models) for *_, models in FAMILIES] == [5, 4, 2, 4, 11, 3, 3, 2, 4]
    keys = [m[0] for *_, models in FAMILIES for m in models]
    assert len(set(keys)) == 38
    assert {model for model, _ in profiles()} - {"mqtt_device", "own_meter_node"} <= set(keys)


def test_every_metric_has_both_languages():
    for name, spec in metric_dictionary().items():
        assert spec["en"] and spec["ar"], name
        assert spec["kind"] != "state" or all(s["en"] and s["ar"] for s in spec["states"].values()), name


def test_missing_reading_is_left_out_not_zero(at):
    _, metrics = run(TANK, lorawan(TANK, 2, "ffff57", "e", at(0)))
    assert {m.name for m in metrics} == {"battery_pct", "signal_rssi_dbm", "signal_snr_db"}


def test_tank_without_geometry_gives_no_percentage(at):
    _, metrics = run(TANK, SAMPLES[TANK][1]("e", at(0)), install={})
    names = {m.name for m in metrics}
    assert "distance_m" in names and not names & {"level_pct", "level_m", "volume_m3"}


def test_impossible_value_is_flagged(at):
    _, metrics = run(TANK, lorawan(TANK, 2, "06a4c8", "e", at(0)))  # battery 200 %
    assert {m.name: m.quality for m in metrics}["battery_pct"] == "out_of_range"


def test_faulty_point_has_no_value(at):
    _, metrics = run("mai-ahu-01", pointed("mai-ahu-01", "e", at(0),
        {"ref": "analog-input,1", "value": 0, "fault": True}))
    assert (metrics[0].value, metrics[0].quality) == (None, "sensor_fault")


@pytest.mark.parametrize("build", [
    lambda t: lorawan(TANK, 2, "06a4", "e", t),             # too short
    lambda t: lorawan(TANK, 2, "06a45700", "e", t),         # too long
    lambda t: lorawan(TANK, 9, "06a457", "e", t),           # wrong port
    lambda t: (f"application/iot/device/{TANK}/event/up", b'{"deduplicationId": "x"'),
    lambda t: (f"application/iot/device/{TANK}/event/up", b"[]"),
    lambda t: (f"application/iot/device/{TANK}/event/up", b"\xff\x00"),
    lambda t: ("application/iot/device/other/event/up", lorawan(TANK, 2, "06a457", "e", t)[1]),
    lambda t: ("somewhere/else", b"{}"),
    lambda t: (f"devices/{TANK}/telemetry", json.dumps({"event_id": "e", "observed_at": t.isoformat()}).encode()),
    lambda t: (f"devices/{TANK}/telemetry", b'{"event_id": "e", "observed_at": "2026-01-01T00:00:00"}'),
])
def test_bad_tank_message_is_refused(build, at):
    with pytest.raises(DecodeError):
        run(TANK, build(at(0)))


@pytest.mark.parametrize("registers", [[1] * 8, [1] * 10, [70000] + [1] * 8, ["1"] * 9, None])
def test_bad_registers_are_refused(registers, at):
    with pytest.raises(DecodeError):
        run("meter-main-01", collected("meter-main-01", "e", at(0), (4, 0, registers)))


@pytest.mark.parametrize("blocks", [[], [(4, 1, [1] * 9)], [(3, 0, [1] * 9)], [(4, 0, [1] * 9), (4, 0, [1] * 9)]])
def test_blocks_that_were_not_asked_for_are_refused(blocks, at):
    with pytest.raises(DecodeError):
        run("meter-main-01", collected("meter-main-01", "e", at(0), *blocks))


def test_every_register_map_can_be_read_in_one_go():
    """Modbus allows 125 registers a question, and every field must lie inside a block that is asked for."""
    for (model, version), profile in profiles().items():
        if profile["decoder"] != "registers":
            continue
        reads = register_reads(profile)
        asked = {(r["function"], r["start"] + i) for r in reads for i in range(r["count"])}
        assert all(r["function"] in (1, 2, 3, 4) and 1 <= r["count"] <= 125 for r in reads), model
        for f in profile["fields"]:
            words = range(f["address"], f["address"] + WIDTH[f["type"]] // 2)
            assert {(f.get("function", reads[0]["function"]), w) for w in words} <= asked, (model, version, f)
