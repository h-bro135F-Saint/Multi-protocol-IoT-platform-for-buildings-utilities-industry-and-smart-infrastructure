"""The simulated devices: who they are and what they measure. Seeding and the simulator both read this."""

import hashlib

SITE_NETWORK = "172.30.47.0/24"  # the same range as in docker-compose.yml

EDGE = "iot-gw-riyadh-01"
# How the plant room gateway's collector reaches the simulated meters.
CONNECTIONS = [
    dict(name="Panel room network", transport="tcp", host="site-meters", port=5020),
    dict(name="Plant room RS-485 converter", transport="rtu_tcp", host="site-meters", port=5021),
    dict(name="HVAC network", transport="bacnet_ip", network=SITE_NETWORK, own_instance=4194000),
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
    dict(external_id="chiller-riyadh-01", model_key="mqtt_device", asset="chiller", via="conv-riyadh-01", topic="chiller-1",
         plays="chiller", name_en="Chiller 1 controller", name_ar="وحدة تحكم المبرد 1", install={}, points=[
             dict(ref="analog-input/7|value", label="CH1-CHWS", metric="chilled_water_supply_temperature_c"),
             dict(ref="analog-input/8|value", label="CH1-CHWR", metric="chilled_water_return_temperature_c"),
             dict(ref="binary-input/1|value", label="CH1-RUN", metric="running")]),
    dict(external_id="conv-bms-01", model_key="converter_mqtt_to_bacnet", asset="plant", via=None,
         name_en="Building system converter", name_ar="محول نظام إدارة المبنى", install={}),
    dict(external_id="rf-gw-riyadh-01", model_key="gateway_rf", asset="plant", via=None,
         name_en="Zigbee gateway", name_ar="بوابة Zigbee", install={}),
    dict(external_id="0x00158d0001a1b201", model_key="mqtt_device", asset="plant", via="rf-gw-riyadh-01",
         topic="plant-room-leak", plays="zigbee_leak", zigbee=("SJCGQ11LM", "Aqara", "Water leak sensor"),
         name_en="Plant room leak sensor", name_ar="حساس تسرب غرفة المعدات", install={}, points=[
             dict(ref="|water_leak", metric="leak_detected"), dict(ref="|battery", metric="battery_pct"),
             dict(ref="|linkquality", metric="link_quality")]),
    dict(external_id="pump-monitor-01", model_key="mqtt_device", asset="plant", via=None, plays="pump_monitor",
         name_en="Booster pump monitor", name_ar="جهاز مراقبة مضخة التعزيز", install={}, points=[
             dict(ref="status|vibration.rms", label="Vibration", metric="vibration_mm_s"),
             dict(ref="status|bearing_f", label="Bearing", metric="bearing_temperature_c", scale=5 / 9, offset=-160 / 9),
             dict(ref="status|running", label="Running", metric="running")]),
    # Its slots: which register each one carries is set in the converter. The simulated meter behind it is a pump panel.
    dict(external_id="a84041000181c006", model_key="converter_modbus_to_lorawan", asset="plant", via=GATEWAY,
         name_en="Pump panel Modbus converter", name_ar="محول Modbus للوحة المضخات", install={}, points=[
             dict(ref="slot,1", label="Pump panel power", metric="active_power_kw", form=4),
             dict(ref="slot,2", label="Pump panel energy", metric="energy_import_kwh", form=2, scale=0.1),
             dict(ref="slot,3", label="Pump panel voltage", metric="voltage_v", form=0, scale=0.1)]),
    dict(external_id="meter-main-01", model_key="energy_single_phase_din", asset="panel", via=EDGE,
         name_en="Main panel meter", name_ar="عداد اللوحة الرئيسية", install={}, wire=("Panel room network", 1)),
    dict(external_id="wmeter-tank-01", model_key="water_meter_12v", asset="tank", via=EDGE,
         name_en="Tank supply water meter", name_ar="عداد مياه تغذية الخزان", install={},
         wire=("Plant room RS-485 converter", 7)),
    dict(external_id="a84041000181c001", model_key="water_level_lorawan", asset="tank", via=GATEWAY,
         name_en="Tank level sensor", name_ar="حساس مستوى الخزان",
         install={"sensor_height_m": 3.2, "full_level_m": 3.0, "capacity_m3": 60}),
    dict(external_id="a84041000181c002", model_key="thermostat_touchscreen", asset="meeting", via=GATEWAY,
         name_en="Meeting room thermostat", name_ar="منظم حرارة غرفة الاجتماعات", install={}),
    dict(external_id="a84041000181c003", model_key="iaq_8in1_indoor", asset="meeting", via=GATEWAY,
         name_en="Meeting room air quality", name_ar="جودة هواء غرفة الاجتماعات", install={}),
    dict(external_id="mai-ahu-01", model_key="hvac_edge_controller_mai_2026", asset="ahu", via=EDGE,
         name_en="AHU-1 controller", name_ar="وحدة تحكم مناولة الهواء 1", install={},
         wire=("HVAC network", 101), points=[
             dict(ref="analog-input,1", label="AHU1-SAT", metric="supply_air_temperature_c"),
             dict(ref="analog-input,2", label="AHU1-RAT", metric="return_air_temperature_c"),
             dict(ref="analog-input,3", label="AHU1-DSP", metric="duct_static_pressure_pa"),
             dict(ref="analog-output,1", label="AHU1-CHWV", metric="valve_position_pct"),
             dict(ref="binary-input,1", label="AHU1-SF-S", metric="fan_running")]),
    dict(external_id="a84041000181c004", model_key="streetlight_double_pole", asset="pole", via=GATEWAY,
         name_en="Car park light controller", name_ar="وحدة تحكم إنارة المواقف", install={}),
    dict(external_id="a84041000181c005", model_key="waste_level", asset="bin", via=GATEWAY,
         name_en="Loading bay bin sensor", name_ar="حساس حاوية منطقة التحميل",
         install={"empty_distance_m": 1.5, "full_distance_m": 0.2}),
    # The rest of the catalogue, so that every one of its 38 models is exercised.
    dict(external_id="a84041000181c011", model_key="energy_three_phase_din", asset="panel", via=GATEWAY,
         name_en="Lighting board meter", name_ar="عداد لوحة الإنارة", install={}),
    dict(external_id="meter-kiosk-01", model_key="energy_single_phase_wall", asset="kiosk", via=EDGE,
         name_en="Kiosk meter", name_ar="عداد الكشك", install={}, wire=("Panel room network", 2)),
    dict(external_id="a84041000181c012", model_key="energy_three_phase_wall", asset="plant", via=GATEWAY,
         name_en="Plant room meter", name_ar="عداد غرفة المعدات", install={}),
    dict(external_id="a84041000181c013", model_key="energy_three_phase_panel", asset="chiller", via=GATEWAY,
         name_en="Chiller power analyser", name_ar="محلل طاقة المبرد", install={}),
    dict(external_id="a84041000181c014", model_key="water_meter_battery", asset="garden", via=GATEWAY,
         name_en="Irrigation water meter", name_ar="عداد مياه الري", install={}),
    dict(external_id="a84041000181c015", model_key="leak_detector", asset="server", via=GATEWAY,
         name_en="Server room leak cable", name_ar="كابل كشف التسرب في غرفة الخوادم", install={}),
    dict(external_id="a84041000181c016", model_key="thermostat_button", asset="server", via=GATEWAY,
         name_en="Server room thermostat", name_ar="منظم حرارة غرفة الخوادم", install={}),
    dict(external_id="a84041000181c017", model_key="iaq_3in1", asset="lobby", via=GATEWAY,
         name_en="Lobby air quality", name_ar="جودة هواء الردهة", install={}),
    dict(external_id="iaq-office-01", model_key="iaq_7in1_indoor", asset="office", via=EDGE,
         name_en="Open office air quality", name_ar="جودة هواء المكتب المفتوح", install={}, wire=("Plant room RS-485 converter", 21)),
    dict(external_id="a84041000181c018", model_key="iaq_7in1_outdoor", asset="roof", via=GATEWAY,
         name_en="Outdoor air station", name_ar="محطة الهواء الخارجي", install={}),
    dict(external_id="valve-ahu-01", model_key="hvac_motorized_valve", asset="ahu", via=EDGE,
         name_en="AHU-1 chilled water valve", name_ar="صمام الماء المبرد لوحدة الهواء 1", install={},
         wire=("Plant room RS-485 converter", 22)),
    dict(external_id="a84041000181c019", model_key="hvac_duct_temp_humidity", asset="ahu", via=GATEWAY,
         name_en="AHU-1 supply duct sensor", name_ar="حساس مجرى التغذية لوحدة الهواء 1", install={}),
    dict(external_id="co2-duct-01", model_key="hvac_duct_co2", asset="ahu", via=EDGE,
         name_en="AHU-1 return duct CO₂", name_ar="ثاني أكسيد الكربون في مجرى الرجوع 1", install={},
         wire=("Plant room RS-485 converter", 23)),
    dict(external_id="dp-filter-01", model_key="hvac_differential_pressure", asset="ahu", via=EDGE,
         name_en="AHU-1 filter pressure", name_ar="ضغط فلتر وحدة الهواء 1", install={}, wire=("Plant room RS-485 converter", 24)),
    dict(external_id="velocity-ahu-01", model_key="hvac_air_velocity", asset="ahu", via=EDGE,
         name_en="AHU-1 supply air speed", name_ar="سرعة هواء التغذية لوحدة الهواء 1", install={},
         wire=("Plant room RS-485 converter", 25)),
    dict(external_id="actuator-ahu-01", model_key="hvac_actuator_control", asset="ahu", via=EDGE,
         name_en="AHU-1 fresh air damper", name_ar="مخمد الهواء النقي لوحدة الهواء 1", install={}, wire=("HVAC network", 211), mac=11,
         points=[dict(ref="analog-output,1", label="AHU1-FAD", metric="damper_position_pct"),
                 dict(ref="binary-input,1", label="AHU1-FAD-FLT", metric="equipment_fault")]),
    dict(external_id="di-pumps-01", model_key="hvac_digital_input", asset="plant", via=EDGE,
         name_en="Pump status inputs", name_ar="مداخل حالة المضخات", install={}, wire=("HVAC network", 212), mac=12,
         points=[dict(ref="binary-input,1", label="P1-RUN", metric="contact_closed", channel="Pump 1 run"),
                 dict(ref="binary-input,2", label="P2-RUN", metric="contact_closed", channel="Pump 2 run"),
                 dict(ref="binary-input,3", label="AHU1-FILTER", metric="filter_dirty")]),
    dict(external_id="do-pumps-01", model_key="hvac_digital_output", asset="plant", via=EDGE,
         name_en="Pump relays", name_ar="مرحّلات المضخات", install={}, wire=("HVAC network", 213), mac=13,
         points=[dict(ref="binary-output,1", label="P1-CMD", metric="relay_on", channel="Pump 1"),
                 dict(ref="binary-output,2", label="P2-CMD", metric="relay_on", channel="Pump 2")]),
    # The level transmitter gives 4 mA at 0 m and 20 mA at 4 m.
    dict(external_id="ai-plant-01", model_key="hvac_analog_input", asset="plant", via=EDGE,
         name_en="Plant room analog inputs", name_ar="المداخل التماثلية لغرفة المعدات", install={}, wire=("HVAC network", 214), mac=14,
         points=[dict(ref="analog-input,1", label="CHWS-PT100", metric="chilled_water_supply_temperature_c"),
                 dict(ref="analog-input,2", label="BASIN-LT", metric="level_m", scale=0.25, offset=-1)]),
    dict(external_id="ao-fans-01", model_key="hvac_analog_output", asset="plant", via=EDGE,
         name_en="Fan speed outputs", name_ar="مخارج سرعة المراوح", install={}, wire=("HVAC network", 215), mac=15,
         points=[dict(ref="analog-output,1", label="EF1-SPD", metric="output_level_pct")]),
    dict(external_id="a84041000181c01a", model_key="streetlight_single_pole", asset="gate", via=GATEWAY,
         name_en="Main gate light", name_ar="إنارة البوابة الرئيسية", install={}),
    # Bins that fill at the same speed but were emptied at different times, for planning a collection round.
    *(dict(external_id=f"a84041000181c0{n}", model_key="waste_level", asset=asset, via=GATEWAY, phase_h=hours,
           name_en=f"{en} sensor", name_ar=f"حساس {ar}", install={"empty_distance_m": 1.5, "full_distance_m": 0.2})
      for n, asset, hours, en, ar in (("1e", "bin_north", 8, "North gate bin", "حاوية البوابة الشمالية"),
                                      ("1f", "bin_market", 15, "Market bin", "حاوية السوق"),
                                      ("20", "bin_park", 28, "Park bin", "حاوية الحديقة العامة"))),
    dict(external_id="a84041000181c01b", model_key="waste_weight", asset="bin", via=GATEWAY,
         name_en="Loading bay bin scale", name_ar="ميزان حاوية منطقة التحميل", install={}),
    dict(external_id="a84041000181c01c", model_key="waste_proxy", asset="bin", via=GATEWAY,
         name_en="Loading bay bin lid", name_ar="غطاء حاوية منطقة التحميل", install={}),
    dict(external_id="a84041000181c01d", model_key="waste_gps", asset="truck", via=GATEWAY,
         name_en="Collection truck tracker", name_ar="جهاز تتبع شاحنة الجمع", install={}),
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
                     wire=("Plant room RS-485 converter", 12))]
# A BACnet controller on an MS/TP line behind the AHU controller, which is also a router. It reports in Fahrenheit.
SPARE_BACNET = dict(external_id="fcu-lobby-01", model_key="hvac_edge_controller_mai_2026", install={},
                    wire=("HVAC network", 205), mstp=(2001, 5))
# Sending through a registered converter or gateway, but not registered themselves.
SPARE_MQTT = [
    dict(external_id="chiller-riyadh-02", model_key="mqtt_device", via="conv-riyadh-01", topic="chiller-2", plays="chiller",
         install={}, points=[dict(ref="analog-input/7|value", metric="chilled_water_supply_temperature_c"),
                             dict(ref="analog-input/8|value", metric="chilled_water_return_temperature_c")]),
    dict(external_id="0x00158d0001a1b202", model_key="mqtt_device", via="rf-gw-riyadh-01", topic="store room/climate",
         plays="zigbee_climate", zigbee=("WSDCGQ11LM", "Aqara", "Temperature and humidity sensor"), install={},
         points=[dict(ref="|temperature", metric="temperature_c"), dict(ref="|humidity", metric="humidity_pct"),
                 dict(ref="|battery", metric="battery_pct"), dict(ref="|linkquality", metric="link_quality")]),
    dict(external_id="0x00158d0001a1b203", model_key="mqtt_device", via="rf-gw-riyadh-01", topic="corridor-motion",
         plays="zigbee_motion", zigbee=("RTCGQ11LM", "Aqara", "Motion sensor"), install={},
         points=[dict(ref="|occupancy", metric="motion_detected"), dict(ref="|illuminance", metric="light_lux"),
                 dict(ref="|battery", metric="battery_pct"), dict(ref="|linkquality", metric="link_quality")]),
]
# What the demo's building system converter shows: (name, device, metric).
SHARED = [("tank/level", "a84041000181c001", "level_pct"), ("main-panel/power", "meter-main-01", "active_power_kw")]
BMS_INSTANCE = 310  # the BACnet device that converter is on the site network
# A second customer with its own gateway, so tenant separation can be seen and tested.
OTHER_FLEET = [
    dict(external_id=FARM_GATEWAY, model_key="gateway_lorawan_outdoor", asset="roof", via=None,
         name_en="Farm LoRaWAN gateway", name_ar="بوابة LoRaWAN في المزرعة", install={}),
    dict(external_id="a84041000181d001", model_key="water_level_lorawan", asset="tank", via=FARM_GATEWAY,
         name_en="Farm tank sensor", name_ar="حساس خزان المزرعة",
         install={"sensor_height_m": 4.2, "full_level_m": 4.0, "capacity_m3": 100}),
]
