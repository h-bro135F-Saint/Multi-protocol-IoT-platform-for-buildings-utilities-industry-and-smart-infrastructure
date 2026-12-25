"""One BACnet/IP network. Reads only; there is no code here that writes to a controller.

Controllers on an MS/TP line are reached through their BACnet router, which the library finds by itself.
"""

import asyncio
import ipaddress
import math

import ifaddr
from bacpypes3.apdu import AbortPDU, ErrorPDU, ErrorRejectAbortNack, RejectPDU
from bacpypes3.basetypes import ErrorType
from bacpypes3.ipv4.app import ForeignApplication, NormalApplication
from bacpypes3.local.device import DeviceObject
from bacpypes3.pdu import Address, IPv4Address
from bacpypes3.primitivedata import ObjectIdentifier

from collector.bus import ReadError

LISTEN_S = 3
# The objects that carry a value a person would call a reading or a setting.
KINDS = {"analog-input", "analog-output", "analog-value", "binary-input", "binary-output", "binary-value",
         "multi-state-input", "multi-state-output", "multi-state-value", "large-analog-value", "integer-value",
         "positive-integer-value", "accumulator", "pulse-converter"}
MAX_OBJECTS = 1000
FOREIGN_TTL_S = 300
ABSENT = {"unknown-object", "unknown-property"}


def own_address(network: str) -> str:
    """This computer's address in the given range."""
    wanted = ipaddress.ip_network(network)
    for adapter in ifaddr.get_adapters():
        for ip in adapter.ips:
            if ip.is_IPv4 and ipaddress.ip_address(ip.ip) in wanted:
                return str(ip.ip)
    raise ReadError("no_connection", f"this computer has no address in {network}")


class BacnetBus:
    def __init__(self, c: dict):
        self.c = c
        self.app = None
        self.addresses: dict[int, Address] = {}
        self.single: set[int] = set()  # controllers that cannot answer about several properties at once
        self.opening = asyncio.Lock()

    async def _open(self):
        async with self.opening:
            if self.app:
                return self.app
            c = self.c
            prefix = ipaddress.ip_network(c["network"]).prefixlen
            device = DeviceObject(objectIdentifier=("device", c["own_instance"]), objectName=f"collector-{c['own_instance']}",
                                  vendorIdentifier=999, maxApduLengthAccepted=1476,
                                  segmentationSupported="segmentedBoth", apduTimeout=c["timeout_ms"], numberOfApduRetries=1)
            here = IPv4Address(f"{own_address(c['network'])}/{prefix}:{c['port']}")
            app = (ForeignApplication if c.get("bbmd") else NormalApplication)(device, here)
            server = app.server if c.get("bbmd") else app.normal.server
            try:
                await asyncio.wait_for(server.ready(), 3)
            except (OSError, TimeoutError) as exc:
                app.close()
                raise ReadError("no_connection", f"UDP port {c['port']} cannot be opened on this computer") from exc
            if c.get("bbmd"):
                app.register(IPv4Address(c["bbmd"]), FOREIGN_TTL_S)
                await asyncio.sleep(1)
            self.app = app
            return app

    async def _ask(self, request):
        """The library repeats a request once. The limit here is for a controller whose router never answers."""
        try:
            answer = await asyncio.wait_for(request, self.c["timeout_ms"] / 1000 * 2 + 2)
        except ErrorRejectAbortNack as exc:
            answer = exc
        except TimeoutError as exc:
            raise ReadError("no_answer") from exc
        if isinstance(answer, AbortPDU) and str(answer.apduAbortRejectReason) in ("no-response", "tsm-timeout"):
            raise ReadError("no_answer")
        if answer is None:
            raise ReadError("bad_reply", "the answer could not be read")
        return answer

    async def _find(self, instance: int) -> Address:
        app = await self._open()
        if instance not in self.addresses:
            found = await app.who_is(instance, instance, timeout=LISTEN_S)
            if not found:
                raise ReadError("no_answer", f"no device number {instance} on this network")
            if len({str(f.pduSource) for f in found}) > 1:
                raise ReadError("refused", f"more than one controller uses device number {instance}")
            self.addresses[instance] = found[0].pduSource
        return self.addresses[instance]

    async def read(self, spec: dict) -> dict:
        """All points of one controller. A point that is missing there is reported beside the others."""
        instance = spec["unit"]
        address = await self._find(instance)
        try:
            values = await self._properties(address, instance, spec["points"], ["present-value", "status-flags"], 15)
        except ReadError as exc:
            if exc.code == "no_answer":
                self.addresses.pop(instance, None)  # it may have a new address
            raise
        points, missing = [], []
        for ref in spec["points"]:
            value = _number(values.get((ref, "present-value")))
            if value is None:
                missing.append(ref)
                continue
            flags = values.get((ref, "status-flags"))
            # in-alarm, fault, overridden, out-of-service. Out of service means the value no longer follows the input.
            bad = isinstance(flags, list) and (flags[1] or flags[3])
            points.append({"ref": ref, "value": value if math.isfinite(value) else 0,
                           "fault": bool(bad) or not math.isfinite(value)})
        if not points:
            raise ReadError("refused", "none of the mapped points exist: " + ", ".join(missing[:5]))
        return {"points": points, "missing": missing}

    async def _properties(self, address, instance: int, refs: list[str], names: list[str], at_once: int) -> dict:
        found = {}
        for i in range(0, len(refs), at_once):
            part = refs[i:i + at_once]
            if instance not in self.single:
                answer = await self._ask(self.app.read_property_multiple(address, [(ref, names) for ref in part]))
                if isinstance(answer, list):
                    for obj, prop, _, value in answer:
                        if not isinstance(value, ErrorType):
                            found[str(obj), str(prop)] = _plain(value)
                    continue
                if not isinstance(answer, (RejectPDU, AbortPDU, ErrorPDU)):
                    raise ReadError("refused", str(answer)[:200])
                if not isinstance(answer, ErrorPDU):
                    self.single.add(instance)  # an error is about these objects, not about the service
            for ref in part:
                for name in names:
                    answer = await self._ask(self.app.read_property(address, ref, name))
                    if not isinstance(answer, ErrorRejectAbortNack):
                        found[ref, name] = _plain(answer)
                    elif name == "present-value" and str(getattr(answer, "errorCode", "")) not in ABSENT:
                        raise ReadError("refused", f"{ref}: {answer}"[:200])
        return found

    # Finding out what is there ---------------------------------------------------
    async def find_devices(self) -> list[dict]:
        app = await self._open()
        found = {}
        for i_am in await app.who_is(timeout=LISTEN_S):
            instance = i_am.iAmDeviceIdentifier[1]
            if instance != self.c["own_instance"]:
                found[instance, str(i_am.pduSource)] = i_am
        out = []
        for (instance, address), i_am in sorted(found.items())[:200]:
            ref, row = f"device,{instance}", {"instance": instance, "address": address}
            try:
                names = ["object-name", "vendor-name", "model-name", "firmware-revision"]
                values = await self._properties(i_am.pduSource, instance, [ref], names, 1)
                row |= {key: str(values[ref, name])[:100] for key, name in
                        zip(("name", "vendor", "model", "firmware"), names, strict=True) if (ref, name) in values}
            except ReadError as exc:
                row["error"] = exc.code
            out.append(row)
        return out

    async def find_points(self, instance: int) -> dict:
        address = await self._find(instance)
        refs = await self._object_list(address, instance)
        wanted = [r for r in refs if r.split(",")[0] in KINDS]
        listed = wanted[:MAX_OBJECTS]
        names = ["object-name", "description", "units", "present-value", "status-flags"]
        values = await self._properties(address, instance, listed, names, 5)
        points = []
        for ref in listed:
            value, flags = _number(values.get((ref, "present-value"))), values.get((ref, "status-flags"))
            points.append({"ref": ref, "name": str(values.get((ref, "object-name"), ""))[:80],
                           "description": str(values.get((ref, "description"), ""))[:80],
                           "unit": str(values.get((ref, "units"), ""))[:40],
                           "value": value if value is not None and math.isfinite(value) else None,
                           "fault": bool(isinstance(flags, list) and (flags[1] or flags[3]))})
        return {"points": points, "left_out": len(wanted) - len(listed)}

    async def _object_list(self, address, instance: int) -> list[str]:
        """In one answer if the controller can send it, otherwise one entry at a time."""
        ref = f"device,{instance}"
        answer = await self._ask(self.app.read_property(address, ref, "object-list"))
        if not isinstance(answer, ErrorRejectAbortNack):
            return [str(o) for o in answer]
        count = await self._ask(self.app.read_property(address, ref, "object-list", 0))
        if isinstance(count, ErrorRejectAbortNack):
            raise ReadError("refused", f"the object list cannot be read: {count}"[:200])
        out = []
        for i in range(1, int(count) + 1):
            entry = await self._ask(self.app.read_property(address, ref, "object-list", i))
            if not isinstance(entry, ErrorRejectAbortNack):
                out.append(str(entry))
        return out

    def close(self) -> None:
        if self.app:
            self.app.close()
            self.app = None


def _plain(value):
    if isinstance(value, ObjectIdentifier):
        return str(value)
    if type(value).__name__ == "StatusFlags":
        return [bool(b) for b in list(value)]
    return value


def _number(value) -> float | int | None:
    """Binary points become 0 and 1."""
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return None if not isinstance(value, bool) else int(value)
    try:
        return float(value) if isinstance(value, float) else int(value)
    except (TypeError, ValueError):
        return None
