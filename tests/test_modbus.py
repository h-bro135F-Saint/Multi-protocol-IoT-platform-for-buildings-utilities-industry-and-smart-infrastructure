"""The platform's side of site collectors: access, settings, health and commissioning tests."""

import json
import ssl
import uuid
from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from app import certificates
from app.collectors import Dispatcher
from app.config import settings
from app.ingest import ingest
from cryptography import x509
from psycopg.rows import dict_row

from collector.main import tls
from tests.samples import ACCESS, SAMPLES, collected

V1 = "/api/v1"
METER = "meter-main-01"
TCP = {"name": "New line", "transport": "tcp", "host": "10.0.0.5", "port": 502, "timeout_ms": 500}
SERIAL = {"name": "Serial", "transport": "serial", "serial_port": "/dev/ttyUSB0", "baud": 9600, "parity": "E",
          "stop_bits": 1, "timeout_ms": 1000}


@pytest.fixture
def api(client, login):
    def call(method, path, status=200, who="admin", tenant="demo", **body):
        r = client.request(method, f"{V1}/{path}", json=body or None, headers=login(who, tenant))
        assert r.status_code == status, (method, path, r.status_code, r.text)
        return r.json() if r.content else None
    return call


@pytest.fixture
def ids(api):
    return {d["external_id"]: d["id"] for d in api("GET", "devices")}


@pytest.fixture
def gateway(ids):
    return ids["iot-gw-riyadh-01"]


@pytest.fixture
def conn(database):
    with psycopg.connect(database, row_factory=dict_row, autocommit=True) as c:
        yield c
        c.execute("DELETE FROM device_checks")
        c.execute("DELETE FROM collector_access WHERE id <> %s", [ACCESS])
        c.execute("UPDATE collector_access SET revoked_at = NULL, status_at = NULL, revision = NULL")


@pytest.fixture
def authority(tmp_path, monkeypatch):
    ca, broker = tmp_path / "ca", tmp_path / "broker"
    ca.mkdir()
    broker.mkdir()
    monkeypatch.setattr(settings(), "ca_folder", str(ca))
    certificates.prepare(broker)
    return broker


def status(at, access=ACCESS, revision="r1", **device):
    return f"collector/{access}/status", json.dumps({
        "observed_at": at.isoformat(), "version": "1.0", "revision": revision, "uptime_s": 7200, "waiting": 3,
        "oldest_waiting_at": at.isoformat(), "dropped": 0, "devices": [
            {"id": METER, "ok": 5, "failed": 1, "ok_at": None, "response_ms": None, "problem": None,
             "problem_detail": None, "problem_at": None, **device}]}).encode()


class Broker:
    def __init__(self):
        self.sent = []

    def __call__(self, topic, body, keep):
        self.sent.append((topic, json.loads(body) if body else None, keep))


# Certificates ---------------------------------------------------------------
def test_collector_and_broker_trust_each_other_and_nobody_else(authority, tmp_path):
    def shake(file, server_folder):
        server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        server.load_cert_chain(server_folder / "server.crt", server_folder / "server.key")
        server.load_verify_locations(server_folder / "ca.crt")
        server.verify_mode = ssl.CERT_REQUIRED
        a, b, c, d = (ssl.MemoryBIO() for _ in range(4))
        client, host = tls(file).wrap_bio(a, b, server_hostname="mqtt"), server.wrap_bio(c, d, server_side=True)
        done = set()
        for _ in range(6):
            for side, out, inn in ((client, b, c), (host, d, a)):
                try:
                    side.do_handshake()
                    done.add(side)
                except ssl.SSLWantReadError:
                    pass
                inn.write(out.read())
        assert done == {client, host}
        return host.getpeercert()["subject"][0][0][1]

    file, expires = certificates.issue("abc")
    assert shake(file, authority) == "abc" and expires > datetime.now(UTC) + timedelta(days=700)
    ca = x509.load_pem_x509_certificate(file["ca"].encode())
    # Another platform's authority is refused on both sides.
    other = tmp_path / "other"
    other.mkdir()
    settings().ca_folder = str(other)
    other_broker = tmp_path / "other_broker"
    other_broker.mkdir()
    certificates.prepare(other_broker)
    assert x509.load_pem_x509_certificate((other / "ca.crt").read_bytes()) != ca
    with pytest.raises(ssl.SSLError):
        shake(file, other_broker)
    with pytest.raises(ssl.SSLError):
        shake(certificates.issue("abc")[0] | {"ca": file["ca"]}, authority)


def test_authority_is_made_once(authority):
    before = (authority / "ca.crt").read_bytes(), (authority / "server.crt").read_bytes()
    certificates.prepare(authority)
    assert (authority / "ca.crt").read_bytes() == before[0] and (authority / "server.crt").read_bytes() != before[1]


# Readings and health --------------------------------------------------------
def test_reading_through_the_collector(db, at):
    assert ingest(db, *SAMPLES[METER][1]("e", at(0)), at(0)) == "accepted"
    assert ingest(db, *SAMPLES[METER][1]("e", at(0)), at(1)) == "duplicate"


@pytest.mark.parametrize("access", [str(uuid.uuid4()), "iot-gw-riyadh-01"])
def test_unknown_collector_is_not_believed(db, at, access):
    topic, payload = collected(METER, "e", at(0), (4, 0, [1] * 9), access=access)
    assert ingest(db, topic, payload, at(0)) == ingest(db, topic, b"{", at(0)) == "quarantined"
    assert ingest(db, *status(at(0), access), at(0)) == "quarantined"


def test_collector_cannot_speak_for_a_device_elsewhere(db, at):
    db.execute("UPDATE devices SET gateway_device_id = NULL WHERE external_id = %s", [METER])
    assert ingest(db, *collected(METER, "e", at(0), (4, 0, [1] * 9)), at(0)) == "quarantined"


def test_damaged_reading_is_shown_on_its_device(db, at):
    assert ingest(db, f"collector/{ACCESS}/data/{METER}", b"{", at(0)) == "rejected"


def test_status_updates_gateway_and_devices(db, at):
    def meter():
        return db.execute("""SELECT m.* FROM modbus_devices m JOIN devices d ON d.id = m.device_id
                             WHERE d.external_id = %s""", [METER]).fetchone()
    ok = dict(ok_at=at(8).isoformat(), response_ms=12)
    assert ingest(db, *status(at(10), **ok), at(10)) == "accepted"
    assert (meter()["ok_at"], meter()["response_ms"], meter()["read_ok"]) == (at(8), 12, 5)
    waiting = db.execute("SELECT value FROM latest_device_state WHERE metric = 'readings_waiting'").fetchone()
    assert waiting["value"] == 3
    bad = dict(problem="no_answer", problem_detail="x", problem_at=at(5).isoformat(), ok=9)
    ingest(db, *status(at(9), **bad), at(11))  # an older report arriving late
    assert meter()["problem_code"] is None and meter()["read_ok"] == 5
    ingest(db, *status(at(20), **bad), at(20))
    assert (meter()["problem_code"], meter()["ok_at"]) == ("no_answer", at(8))


# Settings -------------------------------------------------------------------
def test_settings_are_sent_until_the_collector_reports_them(conn, api, gateway):
    broker = Broker()
    dispatcher = Dispatcher(broker)
    dispatcher.run(conn)
    dispatcher.run(conn)
    [(topic, body, keep)] = broker.sent
    assert topic == f"collector/{ACCESS}/config" and keep
    [meter] = [d for c in body["connections"] for d in c["devices"] if d["id"] == METER]
    assert meter == {"id": METER, "unit": 1, "interval_s": 10, "reads": [{"function": 4, "start": 0, "count": 9}]}
    assert api("GET", f"devices/{gateway}/collector")["access"]["settings_applied"] is False
    ingest(conn, *status(datetime.now(UTC), revision=body["revision"]))
    Dispatcher(broker).run(conn)
    assert len(broker.sent) == 1 and api("GET", f"devices/{gateway}/collector")["access"]["settings_applied"] is True
    made = api("POST", f"devices/{gateway}/connections", 201, **TCP)
    dispatcher.run(conn)
    assert len(broker.sent) == 2 and broker.sent[1][1]["revision"] != body["revision"]
    api("DELETE", f"modbus-connections/{made['id']}", 204)


def test_new_access_replaces_the_old(conn, api, gateway, authority, at):
    file = api("POST", f"devices/{gateway}/collector/access", 201)
    subject = x509.load_pem_x509_certificate(file["certificate"].encode()).subject.rfc4514_string()
    assert subject == f"CN={file['id']}" and file["id"] != ACCESS
    stored = conn.execute("SELECT a::text AS t FROM collector_access a").fetchall()
    stored += conn.execute("SELECT detail::text AS t FROM audit_events").fetchall()
    assert not any("PRIVATE" in row["t"] for row in stored)
    now = datetime.now(UTC)
    assert ingest(conn, *collected(METER, "old", now, (4, 0, [1] * 9))) == "quarantined"
    broker = Broker()
    dispatcher = Dispatcher(broker)
    dispatcher.run(conn)
    dispatcher.run(conn)
    assert [(topic, body is None) for topic, body, _ in broker.sent] == [
        (f"collector/{file['id']}/config", False), (f"collector/{ACCESS}/config", True)]


def test_who_may_manage_collectors(api, gateway, ids, authority):
    [line, *_] = api("GET", f"devices/{gateway}/collector")["connections"]
    for who, tenant, code in (("operator", "demo", 403), ("admin", "farm", 404)):
        api("POST", f"devices/{gateway}/collector/access", code, who, tenant)
        api("POST", f"devices/{gateway}/connections", code, who, tenant, **TCP)
        api("PUT", f"modbus-connections/{line['id']}", code, who, tenant, **TCP)
        api("DELETE", f"modbus-connections/{line['id']}", code, who, tenant)
    api("GET", f"devices/{gateway}/collector", 404, tenant="farm")
    assert api("GET", "modbus-connections", tenant="farm") == []
    api("POST", f"devices/{ids[METER]}/collector/access", 422)
    api("DELETE", f"modbus-connections/{line['id']}", 409)


@pytest.mark.parametrize("change", [
    {"host": None}, {"host": "http://x"}, {"host": "a b"}, {"port": 0}, {"transport": "udp"}, {"timeout_ms": 5},
    {**SERIAL, "serial_port": "/etc/passwd"}, {**SERIAL, "baud": 1234}, {**SERIAL, "parity": None}])
def test_connection_mistakes(api, gateway, change):
    api("POST", f"devices/{gateway}/connections", 422, **{**TCP, **change})


def test_registering_a_modbus_device(api, gateway, ids):
    line = api("POST", f"devices/{gateway}/connections", 201, **SERIAL)
    body = {"site_id": api("GET", "sites")[0]["id"], "model_key": "energy_single_phase_din", "name_en": "x", "name_ar": "x",
            "expected_interval_s": 60, "external_id": f"m-{uuid.uuid4()}"}
    address = {"connection_id": line["id"], "unit_id": 4}
    api("POST", "devices", 422, **body)
    api("POST", "devices", 422, **body, modbus={**address, "unit_id": 250})
    api("POST", "devices", 404, **body, modbus={**address, "connection_id": str(uuid.uuid4())})
    made = api("POST", "devices", 201, **body, modbus=address)
    assert made["gateway_device_id"] == gateway and (made["modbus"]["connection"], made["modbus"]["unit_id"]) == ("Serial", 4)
    taken = api("POST", "devices", 409, **{**body, "external_id": "other"}, modbus=address)
    assert "unit number" in taken["detail"]
    moved = api("PATCH", f"devices/{made['id']}", modbus={**address, "unit_id": 5}, gateway_device_id=None)
    assert moved["modbus"]["unit_id"] == 5 and moved["gateway_device_id"] == gateway
    api("PATCH", f"devices/{ids['a84041000181c001']}", 422, modbus=address)
    api("DELETE", f"devices/{made['id']}", 204)
    api("DELETE", f"modbus-connections/{line['id']}", 204)


# Commissioning tests --------------------------------------------------------
def test_commissioning_test_from_request_to_comparison(conn, api, ids):
    path, broker = f"devices/{ids[METER]}/checks", Broker()
    api("POST", path, 403, who="viewer")
    api("POST", path, 404, tenant="farm")
    api("POST", f"devices/{ids['a84041000181c001']}/checks", 422)
    made = api("POST", path, 201, who="technician")
    api("POST", path, 409)
    Dispatcher(broker).run(conn)
    Dispatcher(broker).run(conn)
    requests = [(t, b) for t, b, _ in broker.sent if t.endswith("/request")]
    assert requests == [(f"collector/{ACCESS}/request", {"check_id": made["id"], "device": METER})]

    blocks = json.loads(SAMPLES[METER][1]("e", datetime.now(UTC))[1])["blocks"]
    reply = json.dumps({"check_id": made["id"], "observed_at": datetime.now(UTC).isoformat(), "blocks": blocks}).encode()
    before = conn.execute("SELECT count(*) AS n FROM telemetry_readings").fetchone()
    assert ingest(conn, f"collector/{ACCESS}/check", reply) == "accepted"
    [done] = api("GET", path)
    assert done["status"] == "done" and done["readings"][0] == {
        "name": "voltage_v", "channel": "", "value": 230.1, "unit": "V", "quality": "good"}
    assert conn.execute("SELECT count(*) AS n FROM telemetry_readings").fetchone() == before

    compare = f"device-checks/{done['id']}/comparison"
    api("PUT", compare, 404, tenant="farm", displayed={"0": 230})
    api("PUT", compare, 422, displayed={"99": 230})
    seen = api("PUT", compare, who="technician", displayed={"0": 230.0}, note="Display flickers")
    assert (seen["readings"][0]["displayed"], seen["compared_by"], seen["note"]) == (230, "Demo technician", "Display flickers")
    api("PUT", compare, 409, displayed={"0": 1})


@pytest.mark.parametrize(("answer", "error"), [
    ({"error": "no_answer", "detail": "x"}, "no_answer"),
    ({"blocks": [{"function": 4, "start": 0, "registers": [1]}]}, "unexpected"), (None, "no_collector")])
def test_commissioning_test_that_fails(conn, api, ids, answer, error):
    path = f"devices/{ids[METER]}/checks"
    made = api("POST", path, 201)
    if answer:
        ingest(conn, f"collector/{ACCESS}/check", json.dumps({"check_id": made["id"], **answer}).encode())
    else:
        conn.execute("UPDATE device_checks SET created_at = now() - interval '1 minute'")
        Dispatcher(Broker()).run(conn)
    [done] = api("GET", path)
    assert (done["status"], done["error"]) == ("failed", error)
    api("PUT", f"device-checks/{made['id']}/comparison", 409, displayed={"0": 1})
