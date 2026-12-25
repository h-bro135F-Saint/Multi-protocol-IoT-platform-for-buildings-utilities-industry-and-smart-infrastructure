"""BACnet: reading over real UDP packets, searches, point lists, and points that belong to other assets."""

import asyncio
import json
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
from app.collectors import Dispatcher
from app.ingest import ingest

from collector.bacnet import BacnetBus
from collector.bus import ReadError
from collector.poller import Poller
from simulator.bacnet import FCU, Controller, LineController, add_objects, device_object
from tests.samples import ACCESS, pointed
from tests.test_modbus import Broker, api, conn, gateway, ids  # noqa: F401  (fixtures)

AHU = "mai-ahu-01"
OBJECTS = [dict(ref="analog-input,1", name="SAT", unit="degreesCelsius", value=14.5, description="Supply air"),
           dict(ref="binary-input,1", name="FAN", unit="", value=1)]
LINE = {"id": "c1", "name": "HVAC", "transport": "bacnet_ip", "network": "127.0.0.0/8", "own_instance": 4194000,
        "timeout_ms": 300, "devices": []}
PORT = iter(range(47900, 48000, 2))


def on_network(work):
    """One IP controller (101) that routes to an MS/TP line with a small controller (205), and a collector's bus.

    Everything has the address of this computer, where broadcasts do not work, so the collector registers with the
    controller for broadcasts, as it does across network segments at a real site.
    """
    async def go():
        from bacpypes3.pdu import IPv4Address
        port = next(PORT)
        ahu = Controller(device_object(101, "AHU"), IPv4Address(f"127.0.0.2/8:{port + 1}"))
        await ahu.server.ready()
        ahu.points = add_objects(ahu, OBJECTS)
        fcu = LineController(device_object(205, "FCU"), ahu.route_to(2001), 5)
        fcu.simple = True
        fcu.points = add_objects(fcu, FCU)
        c = LINE | {"port": port, "bbmd": f"127.0.0.2:{port + 1}"}
        bus = BacnetBus(c)
        try:
            return await work(bus, ahu, fcu, c)
        finally:
            bus.close()
            ahu.close()
    return asyncio.run(go())


def fails(code):
    return pytest.raises(ReadError, check=lambda e: e.code == code)


def test_reads_points_directly_and_through_a_router():
    async def work(bus, ahu, fcu, c):
        got = await bus.read({"unit": 101, "points": ["analog-input,1", "binary-input,1", "analog-input,9"]})
        assert got == {"points": [{"ref": "analog-input,1", "value": 14.5, "fault": False},
                                  {"ref": "binary-input,1", "value": 1, "fault": False}], "missing": ["analog-input,9"]}
        # This one lacks the service that reads several properties at once.
        got = await bus.read({"unit": 205, "points": ["analog-value,1", "binary-value,3"]})
        assert [p["value"] for p in got["points"]] == [72, 0] and got["missing"] == []
        with fails("no_answer"):
            await bus.read({"unit": 777, "points": ["analog-input,1"]})
        with fails("refused"):
            await bus.read({"unit": 101, "points": ["analog-input,8"]})
        assert bus.single == {205}  # one wrong point does not slow the others down for ever
        ahu.points["analog-input,1"].outOfService = True
        assert (await bus.read({"unit": 101, "points": ["analog-input,1"]}))["points"][0]["fault"] is True
        ahu.fault_rate = 1
        with fails("no_answer"):
            await bus.read({"unit": 101, "points": ["analog-input,1"]})
        ahu.fault_rate = 0
        assert await bus.read({"unit": 101, "points": ["analog-input,1"]})
    on_network(work)


def test_finds_controllers_and_their_points():
    async def work(bus, ahu, fcu, c):
        found = await bus.find_devices()
        assert [(d["instance"], d["name"], d["model"]) for d in found] == [
            (101, "AHU", "Simulated controller"), (205, "FCU", "Simulated controller")]
        assert found[1]["address"] == "2001:5"
        first, *_ = (await bus.find_points(101))["points"]
        assert first == {"ref": "analog-input,1", "name": "SAT", "description": "Supply air", "unit": "degrees-celsius",
                         "value": 14.5, "fault": False}
        got = await bus.find_points(205)
        assert [p["ref"] for p in got["points"]] == [p["ref"] for p in FCU] and got["left_out"] == 0
        assert got["points"][0]["unit"] == "degrees-fahrenheit"
    on_network(work)


def test_poller_serves_controllers(tmp_path):
    from collector.buffer import Buffer

    async def work(bus, ahu, fcu, c):
        buffer = Buffer(str(tmp_path / "b.sqlite3"))
        poller = Poller(buffer)
        await poller.apply({"revision": "1", "connections": [c | {"devices": [
            {"id": "ahu", "unit": 101, "interval_s": 0.2, "points": ["analog-input,1", "analog-input,9"]},
            {"id": "unmapped", "unit": 205, "interval_s": 0.2, "points": []}]}]})
        found = await poller.scan("c1", None)
        assert len(found["result"]["devices"]) == 2
        assert (await poller.scan("nothing", None))["error"] == "not_configured"
        health = {h["id"]: h for h in poller.health()}
        await poller.stop()
        rows = buffer.after(0, 100)
        assert {r[1] for r in rows} == {"ahu"} and len(rows) > 5
        assert json.loads(rows[0][2])["points"][0]["value"] == 14.5 and "missing" not in json.loads(rows[0][2])
        assert (health["ahu"]["problem"], health["ahu"]["problem_detail"], health["ahu"]["failed"]) == (
            "missing_points", "analog-input,9", 0)
        assert (health["unmapped"]["ok"], health["unmapped"]["failed"]) == (0, 0)
    on_network(work)


def test_no_address_in_the_range():
    async def go():
        with fails("no_connection"):
            await BacnetBus(LINE | {"network": "203.0.113.0/24", "port": 47808}).read({"unit": 1, "points": ["x,1"]})
    asyncio.run(go())


def test_collector_contains_no_writing_service():
    code = "".join(p.read_text() for p in Path("collector").glob("*.py")).lower()
    assert "write_property" not in code and "writeproperty" not in code and "write_register" not in code


# The platform's side ---------------------------------------------------------
@pytest.fixture
def network(api):  # noqa: F811
    return next(c for c in api("GET", "connections") if c["transport"] == "bacnet_ip")


@pytest.fixture
def controller(api, network, conn):  # noqa: F811
    made = api("POST", "devices", 201, site_id=api("GET", "sites")[0]["id"], model_key="hvac_edge_controller_mai_2026",
               name_en="x", name_ar="x", expected_interval_s=10, external_id=f"b-{uuid.uuid4()}",
               wire={"connection_id": network["id"], "address": 205})
    yield made
    for table in ("alarm_events", "alarms", "work_order_notes", "work_orders", "telemetry_readings", "raw_events", "device_checks"):
        conn.execute(f"DELETE FROM {table}")
    conn.execute("DELETE FROM rules WHERE name_en = 'point rule'")
    conn.execute("DELETE FROM devices WHERE id = %s", [made["id"]])


def config(conn):  # noqa: F811
    broker = Broker()
    Dispatcher(broker).run(conn)
    return broker, next(b for t, b, _ in broker.sent if t == f"collector/{ACCESS}/config")


def test_controller_from_mapping_to_reading(conn, api, controller):  # noqa: F811
    device, path = controller["id"], f"devices/{controller['id']}"
    assert controller["mappable"] and controller["points"] == [] and controller["capabilities"] == []
    api("POST", f"{path}/checks", 422)
    room = next(a for a in api("GET", "assets") if a["name_en"] == "Meeting room")
    points = [{"ref": "analog-input,1", "label": "ZNT", "metric": "temperature_c", "scale": 5 / 9, "offset": -160 / 9,
               "asset_id": room["id"]},
              {"ref": "binary-input,1", "metric": "fan_running", "channel": "Lobby"}]
    saved = api("PUT", f"{path}/points", points=points)
    assert saved["capabilities"] == ["fan_running", "temperature_c"]
    _, body = config(conn)
    [sent] = [d for c in body["connections"] for d in c["devices"] if d["id"] == controller["external_id"]]
    assert sent == {"id": controller["external_id"], "unit": 205, "interval_s": 10,
                    "points": ["analog-input,1", "binary-input,1"]}

    rule = {"name_en": "point rule", "name_ar": "x", "kind": "threshold", "asset_id": room["id"], "metric": "temperature_c",
            "comparator": "gt", "threshold": 22, "clear_threshold": 21, "duration_s": 0, "severity": "warning"}
    api("POST", "rules", 201, **rule)
    now = datetime.now(UTC)
    # 73 F is 22.78 C
    message = pointed(controller["external_id"], "e", now, {"ref": "analog-input,1", "value": 73},
                      {"ref": "binary-input,1", "value": 1})
    assert ingest(conn, *message) == "accepted"
    latest = {(r["metric"], r["channel"]): r["value"] for r in api("GET", path)["latest"]}
    assert latest == {("temperature_c", ""): pytest.approx(22.777778), ("fan_running", "Lobby"): 1}
    homes = conn.execute("SELECT metric, asset_id FROM telemetry_readings WHERE device_id = %s", [device]).fetchall()
    assert {h["metric"]: h["asset_id"] and str(h["asset_id"]) for h in homes} == {
        "temperature_c": room["id"], "fan_running": None}
    [alarm] = [a for a in api("GET", "alarms") if a["device_id"] == device]
    assert (alarm["status"], alarm["asset_en"]) == ("active", "Meeting room")

    # The point moves to another place, so what was known about it there ends.
    api("PUT", f"{path}/points", points=points[1:])
    assert [r["metric"] for r in api("GET", path)["latest"]] == ["fan_running"]
    assert [a["status"] for a in api("GET", "alarms") if a["device_id"] == device] == ["cleared"]


@pytest.mark.parametrize("points", [
    [{"ref": "analog-input,1", "metric": "nothing"}], [{"ref": "analog-input", "metric": "temperature_c"}],
    [{"ref": "analog-input,1", "metric": "temperature_c", "scale": 0}],
    [{"ref": "analog-input,1", "metric": "temperature_c"}, {"ref": "analog-input,1", "metric": "humidity_pct"}],
    [{"ref": "analog-input,1", "metric": "temperature_c"}, {"ref": "analog-input,2", "metric": "temperature_c"}]])
def test_point_list_mistakes(api, controller, points):  # noqa: F811
    api("PUT", f"devices/{controller['id']}/points", 422, points=points)


def test_who_may_change_points_and_search(api, ids, controller, network):  # noqa: F811
    body = {"points": [{"ref": "analog-input,1", "metric": "temperature_c"}]}
    scans = f"connections/{network['id']}/scans"
    for who, tenant, code in (("operator", "demo", 403), ("admin", "farm", 404)):
        api("PUT", f"devices/{controller['id']}/points", code, who, tenant, **body)
        api("POST", scans, code, who, tenant, instance=1)
        api("GET", scans, code, who, tenant)
    farm_asset = api("GET", "assets", tenant="farm")[0]["id"]
    api("PUT", f"devices/{controller['id']}/points", 404, points=[body["points"][0] | {"asset_id": farm_asset}])
    api("PUT", f"devices/{ids['meter-main-01']}/points", 422, **body)


def test_wiring_must_fit_the_protocol(api, network, controller):  # noqa: F811
    modbus = next(c for c in api("GET", "connections") if c["transport"] == "tcp")
    path = f"devices/{controller['id']}"
    api("PATCH", path, 422, wire={"connection_id": modbus["id"], "address": 5})
    api("PATCH", path, 422, wire={"connection_id": network["id"], "address": network["own_instance"]})
    api("PATCH", path, 409, wire={"connection_id": network["id"], "address": 101})
    api("PUT", f"connections/{network['id']}", 409, name="x", transport="tcp", host="10.0.0.1", port=502)
    api("POST", f"connections/{modbus['id']}/scans", 422, instance=1)


@pytest.mark.parametrize("change", [{"network": None}, {"network": "10.0.0.0/31"}, {"network": "x"}, {"own_instance": None},
                                    {"own_instance": 4194303}, {"bbmd": "host"}, {"bbmd": "10.0.0.1:99999"}])
def test_network_mistakes(api, gateway, change):  # noqa: F811
    good = {"name": "n", "transport": "bacnet_ip", "network": "10.1.2.3/24", "own_instance": 4000000, "bbmd": "10.9.0.1"}
    api("POST", f"devices/{gateway}/connections", 422, **{**good, **change})


def test_network_is_tidied(api, gateway):  # noqa: F811
    made = api("POST", f"devices/{gateway}/connections", 201, name="n", transport="bacnet_ip", network="10.1.2.3/24",
               own_instance=4000000, bbmd="10.9.0.1")
    assert (made["network"], made["port"], made["bbmd"]) == ("10.1.2.0/24", 47808, "10.9.0.1:47808")
    api("DELETE", f"connections/{made['id']}", 204)


def test_search_from_request_to_result(conn, api, network):  # noqa: F811
    path = f"connections/{network['id']}/scans"
    made = api("POST", path, 201)
    api("POST", path, 409, instance=5)
    assert "scan_id" not in str(config(conn)[0].sent)  # the collector has not been heard from
    conn.execute("UPDATE collector_access SET status_at = now()")
    broker, _ = config(conn)
    assert {"scan_id": made["id"], "connection": network["id"], "instance": None} in [b for _, b, _ in broker.sent]
    result = {"devices": [{"instance": 7, "address": "10.0.0.7", "name": "n" * 100}] * 500}  # larger than a reading may be
    ingest(conn, f"collector/{ACCESS}/check", json.dumps({"scan_id": made["id"], "result": result}).encode())
    [got] = api("GET", path)
    assert got["status"] == "done" and got["result"] == result and api("GET", path + "?instance=7") == []
    second = api("POST", path, 201)
    conn.execute("UPDATE site_scans SET created_at = now() - interval '1 minute' WHERE status = 'pending'")
    conn.execute("UPDATE collector_access SET status_at = NULL")
    config(conn)
    failed = conn.execute("SELECT status, error FROM site_scans WHERE id = %s", [second["id"]]).fetchone()
    assert failed == {"status": "failed", "error": "no_collector"}
    conn.execute("DELETE FROM site_scans")
