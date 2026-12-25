"""The simulated devices: who they are and what they measure. Seeding and the simulator both read this."""

import hashlib

EDGE = "iot-gw-riyadh-01"
# How the plant room gateway's collector reaches the simulated meters.
CONNECTIONS = [
    dict(name="Panel room network", transport="tcp", host="site-meters", port=5020),
    dict(name="Plant room RS-485 converter", transport="rtu_tcp", host="site-meters", port=5021),
]
GATEWAY = "0016c001ff10a001"
FARM_GATEWAY = "0016c001ff10d001"
JOIN_EUI = "a840410000000101"


def app_key(eui: str) -> str:
    """Join key of a simulated device. Published here on purpose: it protects nothing real."""
    return hashlib.sha256(f"simulated {eui}".encode()).hexdigest()[:32]


FLEET = [
    dict(external_id=GATEWAY, model_key="gateway_lorawan_outdoor", asset="roof", via=None,
         name_en="Roof LoRaWAN gateway", name_ar="بوابة LoRaWAN على السطح", install={}),
    dict(external_id=EDGE, model_key="gateway_iot_industrial", asset="plant", via=None,
         name_en="Plant room IoT gateway", name_ar="بوابة إنترنت الأشياء في غرفة المعدات", install={}),
    dict(external_id="conv-riyadh-01", model_key="converter_bacnet_to_mqtt", asset="chiller", via=None,
         name_en="Chiller BACnet converter", name_ar="محول BACnet للمبرد", install={}),
    dict(external_id="meter-main-01", model_key="energy_single_phase_din", asset="panel", via=EDGE,
         name_en="Main panel meter", name_ar="عداد اللوحة الرئيسية", install={}, modbus=("Panel room network", 1)),
    dict(external_id="wmeter-tank-01", model_key="water_meter_12v", asset="tank", via=EDGE,
         name_en="Tank supply water meter", name_ar="عداد مياه تغذية الخزان", install={},
         modbus=("Plant room RS-485 converter", 7)),
    dict(external_id="a84041000181c001", model_key="water_level_lorawan", asset="tank", via=GATEWAY,
         name_en="Tank level sensor", name_ar="حساس مستوى الخزان",
         install={"sensor_height_m": 3.2, "full_level_m": 3.0, "capacity_m3": 60}),
    dict(external_id="a84041000181c002", model_key="thermostat_touchscreen", asset="meeting", via=GATEWAY,
         name_en="Meeting room thermostat", name_ar="منظم حرارة غرفة الاجتماعات", install={}),
    dict(external_id="a84041000181c003", model_key="iaq_8in1_indoor", asset="meeting", via=GATEWAY,
         name_en="Meeting room air quality", name_ar="جودة هواء غرفة الاجتماعات", install={}),
    dict(external_id="mai-ahu-01", model_key="hvac_edge_controller_mai_2026", asset="ahu", via=EDGE,
         name_en="AHU-1 controller", name_ar="وحدة تحكم مناولة الهواء 1", install={}),
    dict(external_id="a84041000181c004", model_key="streetlight_double_pole", asset="pole", via=GATEWAY,
         name_en="Car park light controller", name_ar="وحدة تحكم إنارة المواقف", install={}),
    dict(external_id="a84041000181c005", model_key="waste_level", asset="bin", via=GATEWAY,
         name_en="Loading bay bin sensor", name_ar="حساس حاوية منطقة التحميل",
         install={"empty_distance_m": 1.5, "full_distance_m": 0.2}),
]
# Already trying to join but not registered, so they can be added on screen. The README lists their join keys.
SPARE = [
    dict(external_id="a84041000181c101", model_key="water_level_lorawan",
         install={"sensor_height_m": 2.5, "full_level_m": 2.0, "capacity_m3": 20}),
    dict(external_id="a84041000181c102", model_key="waste_level",
         install={"empty_distance_m": 1.2, "full_distance_m": 0.2}),
    dict(external_id="a84041000181c103", model_key="iaq_8in1_indoor", install={}),
]
# Wired up but not registered: its connection and unit number are in the README.
SPARE_MODBUS = [dict(external_id="meter-chiller-01", model_key="energy_single_phase_din", install={},
                     modbus=("Plant room RS-485 converter", 12))]
# A second customer with its own gateway, so tenant separation can be seen and tested.
OTHER_FLEET = [
    dict(external_id=FARM_GATEWAY, model_key="gateway_lorawan_outdoor", asset="roof", via=None,
         name_en="Farm LoRaWAN gateway", name_ar="بوابة LoRaWAN في المزرعة", install={}),
    dict(external_id="a84041000181d001", model_key="water_level_lorawan", asset="tank", via=FARM_GATEWAY,
         name_en="Farm tank sensor", name_ar="حساس خزان المزرعة",
         install={"sensor_height_m": 4.2, "full_level_m": 4.0, "capacity_m3": 100}),
]
