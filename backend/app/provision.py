"""Registers the demo customers' LoRaWAN devices with ChirpStack. Safe to run at every start."""

import psycopg
from psycopg.rows import dict_row

from adapters.registry import profiles
from app.config import settings
from app.devices import register
from simulator.fleet import FLEET, JOIN_EUI, OTHER_FLEET, app_key


def main() -> None:
    demo = [d["external_id"] for d in [*FLEET, *OTHER_FLEET]]
    with psycopg.connect(settings().database_url, row_factory=dict_row) as db:
        rows = db.execute("SELECT * FROM devices WHERE external_id = ANY(%s) ORDER BY created_at", [demo]).fetchall()
    for row in rows:
        definition = profiles()[(row["model_key"], row["profile_version"])]
        if definition["protocol"] == "lorawan":
            register(row["tenant_id"], {**row, "join_eui": JOIN_EUI, "app_key": app_key(row["external_id"])},
                     definition)


if __name__ == "__main__":
    main()
