"""What each catalogue model can do, what is missing before it can be called supported, and how to commission it."""

from functools import lru_cache
from pathlib import Path

import yaml

from adapters.registry import profiles, uses_join

HERE = Path(__file__).parent
# The definition of done in the master plan, in its order.
CHECKS = ("identity", "documents", "messages", "units", "repeats", "comparison", "offline", "control", "linking", "runbook")
SIMULATED = {"messages", "units", "repeats", "offline"}  # tested in tests/test_models.py on the simulated device
PLATFORM = {"linking", "runbook"}  # the same for every model, and finished


@lru_cache
def _read(name: str) -> dict:
    return yaml.safe_load((HERE / name).read_text())


def documents() -> dict:
    return _read("support.yaml")["documents"]


def entry(model: str) -> dict:
    return _read("support.yaml")["models"].get(model, {})


def newest(model: str) -> dict | None:
    return max((p for (key, _), p in profiles().items() if key == model), key=lambda p: p["version"], default=None)


def page(model: str) -> str:
    return _read("support.yaml")["site"] + entry(model)["page"]


def missing(model: str) -> list[str]:
    if "documents" in entry(model).get("evidence", {}):
        return []
    return ["manual", *entry(model)["needs"], "test_device"]


def checks(model: str) -> dict[str, str]:
    """done, simulated (passes on a simulated device only), blocked (waits for the maker), or not_needed."""
    evidence, profile, out = entry(model).get("evidence", {}), newest(model) or {}, {}
    for check in CHECKS:
        if check in evidence or check in PLATFORM:
            out[check] = "done"
        elif check == "control" and not profile.get("commands"):
            out[check] = "not_needed"
        elif profile and (check in SIMULATED or check == "control"):
            out[check] = "simulated"
        else:
            out[check] = "blocked"
    return out


def status(model: str) -> str:
    if model.startswith("own_"):
        return "prototype"  # ours: described in docs/own-device.md, no vendor to ask
    if not entry(model):
        return "generic"
    if set(checks(model).values()) <= {"done", "not_needed"}:
        return "certified"
    return "simulated" if newest(model) else "awaiting_datasheet"


def connection(model: str) -> str:
    p = newest(model)
    if p.get("collector"):
        return "collector"
    if p["protocol"] == "lorawan" and not uses_join(p):
        return "lorawan_gateway"
    return p["protocol"]


def guide(model: str, family: str) -> dict[str, list[dict]]:
    steps = _read("guides.yaml")["connection"][connection(model)]
    return {**steps, "check": steps["check"] + _read("guides.yaml")["family"].get(family, [])}
