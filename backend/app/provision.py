"""Connects the demo customers' simulated site: LoRaWAN devices in ChirpStack, the site
collector's file, and the logins of the simulated MQTT devices.

Safe to run at every start.
"""

import json
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

from adapters.registry import profiles
from app.collectors import issue
from app.config import settings
from app.devices import register
from app.external import new_login
from simulator.fleet import EDGE, FLEET, JOIN_EUI, OTHER_FLEET, app_key
from simulator.physics import WORN_PUMP


def _logins(db, demo: list[str]) -> None:
    file = Path("/demo-logins/logins.json")
    known = json.loads(file.read_text()) if file.exists() else {}
    now = {r["external_id"]: r for r in db.execute(
        """SELECT d.external_id, d.id, d.tenant_id, l.username FROM mqtt_logins l JOIN devices d ON d.id = l.device_id
           WHERE l.revoked_at IS NULL AND d.external_id = ANY(%s)""", [demo]).fetchall()}
    # As above: a login replaced on screen reaches the simulated device here.
    logins = {ext: known[ext] if known.get(ext, {}).get("username") == r["username"]
              else new_login(db, r["tenant_id"], r["id"]) for ext, r in now.items()}
    ca = (Path(settings().ca_folder) / "ca.crt").read_text()
    # The simulated faults go on from where the invented history left them. A demo that was started without them stays without.
    begun = db.execute("""SELECT extract(epoch FROM d.created_at)::float AS at FROM devices d JOIN rules r ON r.device_id = d.id
                          WHERE d.external_id = %s AND r.metric = 'vibration_mm_s'""", [WORN_PUMP]).fetchone()
    file.write_text(json.dumps({ext: {**login, "ca": ca} for ext, login in logins.items()} | {"begun": known.get("begun") or (begun and begun["at"])}))


def main() -> None:
    demo = [d["external_id"] for d in [*FLEET, *OTHER_FLEET]]
    with psycopg.connect(settings().database_url, row_factory=dict_row) as db:
        access = db.execute("""SELECT a.id FROM collector_access a JOIN devices d ON d.id = a.gateway_device_id
                               WHERE d.external_id = %s AND a.revoked_at IS NULL""", [EDGE]).fetchone()
        file = Path("/demo-collector/collector.json")
        # When someone replaces the demo collector's access on screen, this is what installs the new file.
        if access and (not file.exists() or json.loads(file.read_text())["id"] != str(access["id"])):
            file.write_text(json.dumps(issue(db, str(access["id"]))))
        _logins(db, demo)
        rows = db.execute("SELECT * FROM devices WHERE external_id = ANY(%s) AND retired_at IS NULL ORDER BY created_at", [demo]).fetchall()
    for row in rows:
        definition = profiles()[(row["model_key"], row["profile_version"])]
        if definition["protocol"] == "lorawan":
            register(row["tenant_id"], {**row, "join_eui": JOIN_EUI, "app_key": app_key(row["external_id"])},
                     definition)


if __name__ == "__main__":
    main()
