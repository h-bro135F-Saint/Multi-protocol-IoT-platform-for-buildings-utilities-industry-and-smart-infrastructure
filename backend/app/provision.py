"""Connects the demo customers' simulated site: LoRaWAN devices in ChirpStack, and the site collector's file.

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
from simulator.fleet import EDGE, FLEET, JOIN_EUI, OTHER_FLEET, app_key


def main() -> None:
    demo = [d["external_id"] for d in [*FLEET, *OTHER_FLEET]]
    with psycopg.connect(settings().database_url, row_factory=dict_row) as db:
        access = db.execute("""SELECT a.id FROM collector_access a JOIN devices d ON d.id = a.gateway_device_id
                               WHERE d.external_id = %s AND a.revoked_at IS NULL""", [EDGE]).fetchone()
        file = Path("/demo-collector/collector.json")
        # When someone replaces the demo collector's access on screen, this is what installs the new file.
        if access and (not file.exists() or json.loads(file.read_text())["id"] != str(access["id"])):
            file.write_text(json.dumps(issue(db, str(access["id"]))))
        rows = db.execute("SELECT * FROM devices WHERE external_id = ANY(%s) ORDER BY created_at", [demo]).fetchall()
    for row in rows:
        definition = profiles()[(row["model_key"], row["profile_version"])]
        if definition["protocol"] == "lorawan":
            register(row["tenant_id"], {**row, "join_eui": JOIN_EUI, "app_key": app_key(row["external_id"])},
                     definition)


if __name__ == "__main__":
    main()
