"""Simulated BACnet controllers: real BACnet/IP devices on the site network, with the faults controllers show."""

import asyncio
import ipaddress
import logging
import random
import time

import ifaddr
from bacpypes3.apdu import ReadPropertyMultipleRequest, ReadPropertyRequest
from bacpypes3.app import Application
from bacpypes3.appservice import ApplicationServiceAccessPoint
from bacpypes3.comm import bind
from bacpypes3.errors import RejectException
from bacpypes3.ipv4.app import BBMDApplication, NormalApplication
from bacpypes3.local.analog import AnalogInputObject, AnalogOutputObject, AnalogValueObject
from bacpypes3.local.binary import BinaryInputObject, BinaryOutputObject, BinaryValueObject
from bacpypes3.local.device import DeviceObject
from bacpypes3.netservice import NetworkServiceAccessPoint, NetworkServiceElement
from bacpypes3.pdu import IPv4Address, LocalStation
from bacpypes3.vlan import VirtualNetwork, VirtualNode

from simulator.physics import measure, raw

log = logging.getLogger("bacnet")
KINDS = {"analog-input": AnalogInputObject, "analog-output": AnalogOutputObject, "analog-value": AnalogValueObject,
         "binary-input": BinaryInputObject, "binary-output": BinaryOutputObject, "binary-value": BinaryValueObject}


class Unrecognized(RejectException):
    rejectReason = "unrecognized-service"


class Faults:
    """Loses some requests, and can lack the service that reads many properties at once, as small controllers do."""

    fault_rate = 0.0
    simple = False

    async def do_ReadPropertyMultipleRequest(self, apdu: ReadPropertyMultipleRequest) -> None:
        if self.simple:
            raise Unrecognized()
        if random.random() >= self.fault_rate:
            await super().do_ReadPropertyMultipleRequest(apdu)

    async def do_ReadPropertyRequest(self, apdu: ReadPropertyRequest) -> None:
        if random.random() >= self.fault_rate:
            await super().do_ReadPropertyRequest(apdu)


class Controller(Faults, BBMDApplication):
    """On the IP network. It also passes broadcasts to registered foreign devices, and can route to an MS/TP line."""

    def route_to(self, network: int) -> str:
        own = self.nsap.adapters.pop(None)
        own.adapterNet = 1
        self.nsap.adapters[1] = own
        name = f"line-{id(self)}"
        VirtualNetwork(name)
        self.nsap.bind(VirtualNode(LocalStation(0), name), net=network, address=LocalStation(0))
        return name


class LineController(Faults, NormalApplication):
    """On the simulated MS/TP line."""

    def __init__(self, device: DeviceObject, line: str, mac: int):
        Application.__init__(self)
        self.asap = ApplicationServiceAccessPoint(device, self.device_info_cache)
        self.nsap = NetworkServiceAccessPoint()
        self.nse = NetworkServiceElement()
        bind(self.nse, self.nsap)
        bind(self, self.asap, self.nsap)
        self.nsap.bind(VirtualNode(LocalStation(mac), line), address=LocalStation(mac))
        self.add_object(device)


def device_object(instance: int, name: str) -> DeviceObject:
    return DeviceObject(objectIdentifier=("device", instance), objectName=name, vendorIdentifier=999,
                        vendorName="Simulated", modelName="Simulated controller", firmwareRevision="1.0",
                        maxApduLengthAccepted=1024, segmentationSupported="segmentedBoth")


def add_objects(app, objects: list[dict]) -> dict:
    """objects: ref, name, unit, and value. Returns them by ref."""
    made = {}
    for o in objects:
        kind, number = o["ref"].split(",")
        binary = kind.startswith("binary")
        extra = {} if binary else {"units": o["unit"]}
        if kind == "analog-output":
            extra |= {"relinquishDefault": 0.0}
        if kind == "binary-output":
            extra |= {"relinquishDefault": "inactive"}
        made[o["ref"]] = KINDS[kind](
            objectIdentifier=(kind, int(number)), objectName=o["name"], description=o.get("description", ""),
            presentValue=("active" if o["value"] else "inactive") if binary else float(o["value"]), **extra)
        app.add_object(made[o["ref"]])
    return made


def show(obj, value: float) -> None:
    """A sensor reports a new value."""
    obj.presentValue = ("active" if value else "inactive") if "binary" in str(obj.objectIdentifier) else float(value)


def address_in(network: str, port: int) -> IPv4Address:
    wanted = ipaddress.ip_network(network)
    ip = next(ip.ip for a in ifaddr.get_adapters() for ip in a.ips
              if ip.is_IPv4 and ipaddress.ip_address(ip.ip) in wanted)
    return IPv4Address(f"{ip}/{wanted.prefixlen}:{port}")


AHU_UNITS = {"supply_air_temperature_c": "degreesCelsius", "return_air_temperature_c": "degreesCelsius",
             "duct_static_pressure_pa": "pascals", "valve_position_pct": "percent"}
FCU = [dict(ref="analog-input,1", name="FCU5-ZNT", description="Lobby zone temperature", unit="degreesFahrenheit", value=73),
       dict(ref="analog-value,1", name="FCU5-SP", description="Zone setpoint", unit="degreesFahrenheit", value=72),
       dict(ref="analog-output,1", name="FCU5-VLV", description="Chilled water valve", unit="percent", value=40),
       dict(ref="binary-input,1", name="FCU5-FAN", description="Fan status", unit="", value=1),
       dict(ref="binary-value,3", name="FCU5-FLT", description="Filter alarm", unit="", value=0)]


UNITS = {"damper_position_pct": "percent", "output_level_pct": "percent", "chilled_water_supply_temperature_c": "degreesCelsius",
         "level_m": "milliamperes"}


async def serve_bacnet(network: str, ahu: dict, fcu: dict, modules: list[dict] = (), port: int = 47808) -> None:
    """modules: input, output and actuator modules on the same MS/TP line as the fan coil unit."""
    app = Controller(device_object(ahu["wire"][1], ahu["name_en"]), address_in(network, port))
    app.fault_rate = 0.02
    points = add_objects(app, [dict(ref=p["ref"], name=p["label"], unit=AHU_UNITS.get(p["metric"], ""), value=0)
                               for p in ahu["points"]])
    line, mac = fcu["mstp"]
    line_name = app.route_to(line)
    small = LineController(device_object(fcu["wire"][1], "Lobby fan coil unit"), line_name, mac)
    small.simple = True
    room = add_objects(small, FCU)
    shown = []
    for m in modules:
        module = LineController(device_object(m["wire"][1], m["name_en"]), line_name, m["mac"])
        shown.append((m, add_objects(module, [dict(ref=p["ref"], name=p["label"], unit=UNITS.get(p["metric"], ""), value=0)
                                              for p in m["points"]])))
    while True:
        for m, objects in shown:
            values = measure(m["model_key"], {}, time.time(), None)
            for p in m["points"]:
                show(objects[p["ref"]], raw(m, p, values))
        values = measure(ahu["model_key"], {}, time.time(), None)
        for p in ahu["points"]:
            show(points[p["ref"]], values[p["metric"]])
        show(room["analog-input,1"], 73 + random.gauss(0, 0.2))
        show(room["analog-output,1"], 40 + random.gauss(0, 2))
        await asyncio.sleep(1)
