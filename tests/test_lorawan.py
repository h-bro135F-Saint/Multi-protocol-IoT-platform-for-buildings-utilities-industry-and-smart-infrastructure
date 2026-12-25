"""LoRaWAN: the simulated radio, registration with join keys, link news, and the command queue."""

import json
import uuid
from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from app.commands import close_overdue, dispatch_next
from app.ingest import ingest
from chirpstack_api import gw
from psycopg.rows import dict_row

from adapters.registry import CommandError, encode_command, profiles
from connectors.parse import DecodeError, parse
from simulator.encode import profile_of, read_command
from simulator.lorawan import LorawanDevice, Session, aes, mic
from simulator.run import Gateway
from tests.samples import GATEWAY, lorawan

V1 = "/api/v1"
THERMOSTAT, LIGHT = "a84041000181c002", "a84041000181c004"
KEY = "0f" * 16


def link_event(eui, kind, when, **body):
    return f"application/x/device/{eui}/event/{kind}", json.dumps(
        {"time": when.isoformat(), "deviceInfo": {"devEui": eui}, **body}).encode()


@pytest.fixture
def api(client, login):
    def call(method, path, status=200, who="admin", tenant="demo", **body):
        r = client.request(method, f"{V1}/{path}", json=body or None, headers=login(who, tenant))
        assert r.status_code == status, (method, path, r.status_code, r.text)
        return r.json() if r.content else None
    return call


@pytest.fixture
def conn(database):
    with psycopg.connect(database, row_factory=dict_row, autocommit=True) as c:
        yield c
        c.execute("DELETE FROM device_commands")
        c.execute("UPDATE devices SET control_enabled = true WHERE external_id = ANY(%s)", [[THERMOSTAT, LIGHT]])


@pytest.fixture
def ids(api):
    return {d["external_id"]: d["id"] for d in api("GET", "devices")}


# Radio ----------------------------------------------------------------------
def test_cipher_and_mic_match_published_vectors():
    key = bytes.fromhex("2b7e151628aed2a6abf7158809cf4f3c")  # FIPS-197 / RFC 4493
    block = bytes.fromhex("6bc1bee22e409f96e93d7e117393172a")
    assert aes(key, block).hex() == "3ad77bb40d7a3660a89ecaf32466ef97"
    assert mic(key, block).hex() == "070a16b4"


def test_device_ignores_forged_and_repeated_downlinks():
    device = LorawanDevice("00" * 8, "00" * 8, bytes(16))
    device.session = Session(b"\x01\x02\x03\x04", b"n" * 16, b"a" * 16)
    body = b"\xa0\x01\x02\x03\x04\x00\x00\x00\x03"
    body += device._crypt(3, b"\x01\x00\xd7", 1, 0)
    frame = body + device._mic(body, 1, 0)
    assert device.downlink(frame[:-1] + bytes([frame[-1] ^ 1])) is None
    assert device.downlink(frame) == (3, b"\x01\x00\xd7") and device.ack
    assert device.downlink(frame) is None


def test_simulated_gateway_reads_both_downlink_formats():
    sent = []
    gateway = Gateway(GATEWAY, type("Client", (), {"publish": lambda self, topic, body, qos: sent.append(json.loads(body))})())
    frame = gw.DownlinkFrame(downlink_id=7, gateway_id=GATEWAY, items=[gw.DownlinkFrameItem(phy_payload=b"\x60")])
    gateway.down(frame.SerializeToString())
    gateway.down(b'{"downlinkId": 7, "items": [{"phyPayload": "YA=="}]}')
    assert sent[0] == sent[1] and sent[0]["downlinkId"] == 7


# Gateway reports ------------------------------------------------------------
def test_gateway_report_in_protobuf_equals_json(at):
    stats = gw.GatewayStats(gateway_id=GATEWAY, rx_packets_received=9, rx_packets_received_ok=7, tx_packets_emitted=2)
    stats.time.FromDatetime(at(0))
    native = parse(f"eu868/gateway/{GATEWAY}/event/stats", stats.SerializeToString())
    assert native.payload == {"rx_good": 7, "rx_damaged": 2, "tx": 2} and native.observed_at == at(0)


@pytest.mark.parametrize("payload", [b"", b"{", b"\xff\xff", b'{"gatewayId": "ffffffffffffffff"}',
                                     json.dumps({"gatewayId": GATEWAY}).encode()])
def test_bad_gateway_report_is_refused(payload):
    with pytest.raises(DecodeError):
        parse(f"eu868/gateway/{GATEWAY}/event/stats", payload)


# Registration ---------------------------------------------------------------
def new_device(api, status=201, **changes):
    site = api("GET", "sites")[0]["id"]
    body = {"site_id": site, "model_key": "iaq_8in1_indoor", "external_id": uuid.uuid4().hex[:16].upper(),
            "name_en": "x", "name_ar": "x", "expected_interval_s": 600, "app_key": KEY.upper()} | changes
    return api("POST", "devices", status, **{k: v for k, v in body.items() if v is not None}), body


def test_registering_gives_the_key_to_the_network_server_only(api, conn, lorawan_network):
    made, body = new_device(api)
    assert made["external_id"] == body["external_id"].lower() and made["joins"] and made["link"] is None
    [(name, args)] = lorawan_network.calls
    assert name == "ensure_device" and args[2:5] == (made["external_id"], "0" * 16, KEY)
    stored = conn.execute("SELECT d::text AS row FROM devices d WHERE id = %s", [made["id"]]).fetchone()["row"]
    audit = conn.execute("SELECT detail::text AS row FROM audit_events WHERE subject = %s", [made["id"]]).fetchone()
    assert KEY not in stored + audit["row"] + json.dumps(made)
    api("DELETE", f"devices/{made['id']}", 204)
    assert lorawan_network.calls[-1] == ("remove", (made["external_id"], False))


def test_nothing_is_saved_while_the_network_server_is_down(api, lorawan_network):
    lorawan_network.down = True
    _, body = new_device(api, 503)
    assert body["external_id"].lower() not in {d["external_id"] for d in api("GET", "devices")}


@pytest.mark.parametrize("changes", [{"app_key": None}, {"app_key": "12"}, {"external_id": "sensor-1"},
                                     {"join_eui": "xyz"}])
def test_registration_mistakes(api, changes):
    new_device(api, 422, **changes)


def test_gateway_needs_no_key(api, lorawan_network):
    made, _ = new_device(api, model_key="gateway_lorawan_outdoor", app_key=None)
    assert lorawan_network.calls[0][0] == "ensure_gateway" and not made["joins"]
    api("PUT", f"devices/{made['id']}/join-key", 422, app_key=KEY)
    api("DELETE", f"devices/{made['id']}", 204)


def test_join_key_can_be_corrected_by_managers_of_that_customer(api, ids, lorawan_network):
    api("PUT", f"devices/{ids[LIGHT]}/join-key", 204, app_key=KEY)
    assert lorawan_network.calls[0][1][4] == KEY
    api("PUT", f"devices/{ids[LIGHT]}/join-key", 403, who="operator", app_key=KEY)
    api("PUT", f"devices/{ids[LIGHT]}/join-key", 404, tenant="farm", app_key=KEY)


# Link news ------------------------------------------------------------------
def test_link_news_keeps_the_newest_facts(db, at):
    for kind, s, body in [("join", 10, {"devAddr": "01"}), ("join", 5, {"devAddr": "00"}),
                          ("status", 20, {"margin": 8, "batteryLevel": 55.1}),
                          ("log", 30, {"level": "ERROR", "code": "UPLINK_MIC", "description": "bad key"}),
                          ("log", 40, {"level": "INFO", "code": "OTAA", "description": "fine"}),
                          ("log", 45, {"level": "ERROR", "code": "EXPIRED", "description": "old command"})]:
        assert ingest(db, *link_event(LIGHT, kind, at(s), **body), at(s)) == "accepted"
    k = db.execute("SELECT * FROM lorawan_links").fetchone()
    assert (k["dev_addr"], k["joined_at"], k["margin_db"], k["battery_pct"]) == ("01", at(10), 8, 55.1)
    assert (k["problem_code"], k["problem_at"]) == ("UPLINK_MIC", at(30))
    ingest(db, *link_event(LIGHT, "status", at(50), margin=3, externalPowerSource=True), at(50))
    k = db.execute("SELECT * FROM lorawan_links").fetchone()
    assert k["external_power"] and k["battery_pct"] is None
    assert ingest(db, *link_event("ffffffffffffffff", "join", at(0)), at(0)) == "quarantined"


# Commands -------------------------------------------------------------------
@pytest.mark.parametrize(("model", "kind", "channel", "value", "raw"), [
    ("thermostat_touchscreen", "setpoint", "", 21.5, "0100d7"), ("thermostat_touchscreen", "mode", "", 2, "0202"),
    ("streetlight_double_pole", "lamp", "2", 1, "010201"), ("streetlight_double_pole", "dimming", "1", 40, "020128")])
def test_command_bytes(model, kind, channel, value, raw):
    command, payload = encode_command(profile_of(model), kind, channel, value)
    assert payload.hex() == raw
    assert read_command(profile_of(model), payload) == ((command["metric"], channel), pytest.approx(value))


@pytest.mark.parametrize(("model", "kind", "channel", "value"), [
    ("thermostat_touchscreen", "setpoint", "", 31), ("thermostat_touchscreen", "setpoint", "", 21.53),
    ("thermostat_touchscreen", "mode", "", 7), ("thermostat_touchscreen", "reboot", "", 1),
    ("thermostat_touchscreen", "setpoint", "1", 20), ("streetlight_double_pole", "lamp", "3", 1),
    ("streetlight_double_pole", "lamp", "", 1), ("water_level_lorawan", "setpoint", "", 20)])
def test_command_outside_the_profile_is_refused(model, kind, channel, value):
    with pytest.raises(CommandError):
        encode_command(profile_of(model), kind, channel, value)


def test_old_profile_version_has_no_commands():
    assert "commands" not in profiles()[("thermostat_touchscreen", 1)]


SETPOINT = {"kind": "setpoint", "value": 21.5, "reason": "Too cold"}


def test_command_from_request_to_confirmed_reading(api, ids, conn, lorawan_network):
    path, now = f"devices/{ids[THERMOSTAT]}/commands", datetime.now(UTC)
    made = api("POST", path, 201, who="operator", **SETPOINT)
    assert made["status"] == "pending" and made["requested_by"] == "Demo operator"
    with conn.transaction():
        assert dispatch_next(conn) and not dispatch_next(conn)
    [(name, args)] = lorawan_network.calls
    assert name == "enqueue" and args[:4] == (THERMOSTAT, made["id"], 3, bytes.fromhex("0100d7"))

    def news(kind, seconds, **body):
        ingest(conn, *link_event(THERMOSTAT, kind, now + timedelta(seconds=seconds), queueItemId=made["id"], **body))
        return api("GET", path)[0]
    assert news("txack", 2)["status"] == "sent"
    assert news("ack", 4, acknowledged=True)["status"] == "acknowledged"
    # A repeated or late event does not undo the result.
    assert news("txack", 5)["status"] == news("ack", 6, acknowledged=False)["status"] == "acknowledged"
    ingest(conn, *lorawan(THERMOSTAT, 3, "00e600d701", uuid.uuid4().hex, now + timedelta(seconds=9)))
    done = api("GET", path)[0]
    assert done["reported_value"] == 21.5 and done["sent_at"]


def test_commands_that_do_not_arrive(api, ids, conn, lorawan_network):
    now = datetime.now(UTC)
    path = f"devices/{ids[LIGHT]}/commands"
    lamp = {"kind": "lamp", "value": 1, "reason": "Test"}
    lorawan_network.down = True
    waiting = api("POST", path, 201, channel="1", **lamp)
    assert not dispatch_next(conn)
    lorawan_network.down = False
    refused = api("POST", path, 201, channel="2", **lamp)
    assert dispatch_next(conn) and dispatch_next(conn)
    ingest(conn, *link_event(LIGHT, "ack", now, queueItemId=refused["id"], acknowledged=False))
    close_overdue(conn, now + timedelta(hours=2))
    rows = {c["id"]: (c["status"], c["error"]) for c in api("GET", path)}
    assert rows == {waiting["id"]: ("expired", None), refused["id"]: ("failed", "not_confirmed")}
    # The device's own confirmation, arriving late, is the truth.
    ingest(conn, *link_event(LIGHT, "ack", now, queueItemId=waiting["id"], acknowledged=True))
    assert {c["id"]: c["status"] for c in api("GET", path)}[waiting["id"]] == "acknowledged"
    silent = api("POST", path, 201, channel="1", **lamp)
    ingest(conn, *link_event(LIGHT, "txack", now, queueItemId=silent["id"]))
    close_overdue(conn, now + timedelta(hours=2))
    assert (api("GET", path)[0]["status"], api("GET", path)[0]["error"]) == ("failed", "no_answer")


def test_who_may_command_what(api, ids, conn):
    device = f"devices/{ids[THERMOSTAT]}"
    for who in ("technician", "viewer"):
        api("POST", f"{device}/commands", 403, who=who, **SETPOINT)
    api("POST", f"{device}/commands", 404, tenant="farm", **SETPOINT)
    api("GET", f"{device}/commands", 404, tenant="farm")
    api("PUT", f"{device}/control", 403, who="operator", enabled=False)
    api("PUT", f"{device}/control", enabled=False)
    api("POST", f"{device}/commands", 409, **SETPOINT)
    api("PUT", f"{device}/control", enabled=True)
    api("POST", f"{device}/commands", 422, **SETPOINT | {"value": 99})
    api("POST", f"{device}/commands", 422, **SETPOINT | {"reason": ""})
    api("POST", f"{device}/commands", 201, **SETPOINT)
    api("POST", f"{device}/commands", 409, **SETPOINT)
    api("PUT", f"devices/{ids['a84041000181c001']}/control", 422, enabled=True)
    made, _ = new_device(api, model_key="thermostat_touchscreen")
    assert made["control_enabled"] is False and made["commands"]


def test_hourly_limit(api, ids, conn):
    path = f"devices/{ids[THERMOSTAT]}/commands"
    for _ in range(20):
        api("POST", path, 201, **SETPOINT)
        conn.execute("UPDATE device_commands SET status = 'failed'")
    api("POST", path, 429, **SETPOINT)
