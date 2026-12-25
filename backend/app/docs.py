"""Writes docs/support-matrix.md and docs/commissioning.md from the profiles, support.yaml and guides.yaml.

    PYTHONPATH=.:backend uv run python -m app.docs
"""

from pathlib import Path

from adapters import support
from adapters.registry import capabilities, metric_dictionary
from app.catalogue import FAMILIES

DOCS = Path(__file__).parents[2] / "docs"
NOTE = "<!-- Written by app.docs. Change adapters/support.yaml or adapters/guides.yaml and run it again. -->\n"
CHECKS = {
    "identity": "Exact model number and firmware identified", "documents": "Manufacturer's documents stored",
    "messages": "Valid and invalid messages tested", "units": "Units, scale, range, quality and time checked",
    "repeats": "Repeated, out-of-order and old messages handled", "comparison": "Values match the device's own display",
    "offline": "Going silent and coming back checked", "control": "Remote control off until tested and approved",
    "linking": "Customer, site and device links and access between customers tested",
    "runbook": "Guide for installing, diagnosing and replacing"}
RESULT = {"done": "Done", "simulated": "On a simulated device only", "blocked": "Waiting for the manufacturer",
          "not_needed": "No remote control"}
CONNECTION = {"lorawan": "LoRaWAN sensors and controllers", "lorawan_gateway": "LoRaWAN gateway", "modbus": "Modbus devices",
              "bacnet": "BACnet controllers and modules", "mqtt": "MQTT gateways and converters",
              "collector": "IoT gateway with the site collector"}
STEPS = {"install": "Install", "check": "Check", "diagnose": "Find a fault", "replace": "Replace"}


def matrix() -> str:
    models = [(family, key, name) for _, family, _, rows in FAMILIES for key, name, _ in rows]
    count = {s: sum(support.status(key) == s for _, key, _ in models) for s in ("certified", "simulated", "awaiting_datasheet")}
    out = [NOTE, "# Support matrix\n",
           (f"{len(models)} catalogue models: {count['certified']} certified, {count['simulated']} working on simulated devices, "
            f"{count['awaiting_datasheet']} without a profile.\n"),
           ("**No simulated model may be sold or installed as supported.** Its data layout was made up for testing. It is blocked "
           "by the documents in the last column, and by a comparison with a real unit.\n"),
           ("A model becomes certified by itself when `adapters/support.yaml` holds proof for every check below. Interfaces are as "
           "printed on the public product pages, read on 2026-12-25.\n")]
    for _, family, _, rows in FAMILIES:
        out += [f"## {family}\n", "| Model | Interfaces listed | Simulated over | Status | Missing |", "|---|---|---|---|---|"]
        for key, name, _ in rows:
            profile = support.newest(key)
            how = f"{support.connection(key).replace('_', ' ')}, v{profile['version']}" if profile else "None"
            out.append(f"| [{name}]({support.page(key)}) | {', '.join(support.entry(key)['interfaces'])} | {how} | "
                       f"{support.status(key).replace('_', ' ')} | {', '.join(support.missing(key)).replace('_', ' ') or 'nothing'} |")
        out.append("")
    out += ["## The ten checks\n", "Section 13 of the master plan. The number of models in each state:\n",
            "| Check | " + " | ".join(RESULT.values()) + " |", "|---|" + "---|" * len(RESULT)]
    for check, title in CHECKS.items():
        found = [support.checks(key)[check] for _, key, _ in models]
        out.append(f"| {title} | " + " | ".join(str(found.count(r)) for r in RESULT) + " |")
    out += ["\n## What the documents are\n"]
    out += [f"- **{key.replace('_', ' ')}**: {text['en']}" for key, text in support.documents().items()]
    out += ["\n## Questions for the manufacturer\n",
            "Where the public page contradicts itself or leaves out something the platform needs.\n"]
    out += [f"- **{name}**: " + " ".join(q["en"] for q in support.entry(key)["questions"])
            for _, key, name in models if support.entry(key).get("questions")]
    out += ["\n## What each model measures\n", "In the simulation. A controller or module without a list is mapped point by point.\n",
            "| Model | Measurements |", "|---|---|"]
    for _, key, name in models:
        names = [metric_dictionary()[m]["en"] for m in sorted(capabilities(support.newest(key) or {"protocol": ""}))]
        out.append(f"| {name} | {', '.join(names) or 'Chosen at each installation'} |")
    return "\n".join(out) + "\n"


def commissioning() -> str:
    out = [NOTE, "# Commissioning guides\n",
           ("Installing, checking, diagnosing and replacing, by how the device is reached. Every model's page in the platform shows the "
           "same steps in English and Arabic. The manufacturer's manual decides on wiring, tools and safety.\n")]
    guides = support._read("guides.yaml")
    for kind, title in CONNECTION.items():
        used = [name for *_, rows in FAMILIES for key, name, _ in rows if support.newest(key) and support.connection(key) == kind]
        out += [f"## {title}\n", f"For: {', '.join(used)}.\n"]
        for part, heading in STEPS.items():
            out += [f"### {heading}\n", *(f"{n}. {s['en']}" for n, s in enumerate(guides["connection"][kind][part], 1)), ""]
    out += ["## What to compare, by family\n"]
    for key, family, *_ in FAMILIES:
        out += [f"### {family}\n", *(f"- {s['en']}" for s in guides["family"][key]), ""]
    return "\n".join(out)


PAGES = {"support-matrix.md": matrix, "commissioning.md": commissioning}

if __name__ == "__main__":
    for name, build in PAGES.items():
        (DOCS / name).write_text(build())
