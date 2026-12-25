"""Hand-worked samples: raw input written out by hand, expected values calculated by hand.

They do not use the simulator's encoder, so a mistake shared by encoder and decoder cannot hide.
"""

import base64
import json


def lorawan(eui, port, hexed, event_id, when, gateway="0016c001ff10a001"):
    return f"application/iot/device/{eui}/event/up", json.dumps({
        "deduplicationId": event_id, "time": when.isoformat(), "deviceInfo": {"devEui": eui}, "fCnt": 7,
        "fPort": port, "data": base64.b64encode(bytes.fromhex(hexed)).decode(),
        "rxInfo": [{"gatewayId": "far", "rssi": -118, "snr": -3}, {"gatewayId": gateway, "rssi": -91, "snr": 6.5}],
    }).encode()


ACCESS = "00000000-0000-4000-8000-0000000000aa"  # the demo gateway's collector, set in conftest


def collected(device, event_id, when, *blocks, access=ACCESS):
    """blocks: (function, start, [registers])"""
    return f"collector/{access}/data/{device}", json.dumps(
        {"event_id": event_id, "observed_at": when.isoformat(), "endpoint": "Panel",
         "blocks": [dict(zip(("function", "start", "registers"), b, strict=True)) for b in blocks]}).encode()


def pointed(device, event_id, when, *points, access=ACCESS):
    return f"collector/{access}/data/{device}", json.dumps(
        {"event_id": event_id, "observed_at": when.isoformat(), "endpoint": "HVAC", "points": list(points)}).encode()


def direct(sender, topic, body, when=None):
    """From the login of `sender`, on a topic of its choice."""
    if when:
        body = body | {"time": when.isoformat()}
    return f"from-device/login-{sender}/{topic}", body if isinstance(body, bytes) else json.dumps(body).encode()


def gateway_stats(gateway, when, received, good, sent):
    return f"eu868/gateway/{gateway}/event/stats", json.dumps(
        {"gatewayId": gateway, "time": when.isoformat(), "rxPacketsReceived": received, "rxPacketsReceivedOk": good,
         "txPacketsReceived": sent, "txPacketsEmitted": sent, "metadata": {"a": "b"}}).encode()


GATEWAY = "0016c001ff10a001"
TANK = "a84041000181c001"


def tank(percent, event_id, when, eui=TANK):
    """Sensor is 3.2 m above the floor, full level is 3.0 m."""
    mm = round((3.2 - percent / 100 * 3.0) * 1000)
    return lorawan(eui, 2, f"{mm:04x}57", event_id, when)


LINK = {"signal_rssi_dbm": -91, "signal_snr_db": 6.5}
VOLTS = "08fd090608f7"
AMPS = "04d203e87530"
PHASES = {("voltage_v", "L1"): 230.1, ("voltage_v", "L2"): 231, ("voltage_v", "L3"): 229.5,
          ("current_a", "L1"): 12.34, ("current_a", "L2"): 10, ("current_a", "L3"): 300}

# device -> (family, build(event_id, when), expected {(metric, channel): value})
SAMPLES = {
    "meter-main-01": ("energy", lambda i, t: collected(
        # 230.1 V, 26.001 A, -1.5 kW, PF -0.94, 60.01 Hz, 70000.25 kWh
        "meter-main-01", i, t, (4, 0, [2301, 0, 26001, 0xFFFF, 0xFA24, 0xFC54, 6001, 0x006A, 0xCFD9])),
        {"voltage_v": 230.1, "current_a": 26.001, "active_power_kw": -1.5, "power_factor": -0.94,
         "frequency_hz": 60.01, "energy_import_kwh": 70000.25}),
    "wmeter-tank-01": ("water", lambda i, t: collected(
        # -2.5 m3/h is 0xC0200000 as a float, 70000.01 m3 is 0x042C1D8A litres, both low word first
        "wmeter-tank-01", i, t, (3, 100, [0x0000, 0xC020, 0x1D8A, 0x042C, 0xFFCE, 1207]), (2, 10, [0, 1])),
        {"flow_m3_h": -2.5, "water_volume_m3": 70000.01, "temperature_c": -5, "supply_voltage_v": 12.07,
         "leak_detected": 0, "reverse_flow": 1}),
    TANK: ("water", lambda i, t: lorawan(TANK, 2, "06a457", i, t),  # 1700 mm, 87 %
           {"distance_m": 1.7, "battery_pct": 87, "level_m": 1.5, "level_pct": 50, "volume_m3": 30, **LINK}),
    "a84041000181c002": ("thermostat", lambda i, t: lorawan("a84041000181c002", 3, "ffce00e601", i, t),
                         {"temperature_c": -5, "setpoint_c": 23, "hvac_mode": 1, **LINK}),
    "a84041000181c003": ("air_quality", lambda i, t: lorawan(
        "a84041000181c003", 4, "02d0" "00f6" "01e2" "0032" "007b" "00c8" "0096" "0019", i, t),
        {"co2_ppm": 720, "temperature_c": 24.6, "humidity_pct": 48.2, "pm1_ug_m3": 5, "pm2_5_ug_m3": 12.3,
         "pm10_ug_m3": 20, "tvoc_ppb": 150, "o3_ppb": 25, **LINK}),
    "mai-ahu-01": ("hvac", lambda i, t: pointed("mai-ahu-01", i, t,
        {"ref": "analog-input,1", "value": 14.2}, {"ref": "analog-input,2", "value": 24},
        {"ref": "analog-input,3", "value": 248.5}, {"ref": "analog-output,1", "value": 55},
        {"ref": "binary-input,1", "value": True}, {"ref": "analog-input,99", "value": 1}),
        {"supply_air_temperature_c": 14.2, "return_air_temperature_c": 24, "duct_static_pressure_pa": 248.5,
         "valve_position_pct": 55, "fan_running": 1}),
    "conv-riyadh-01": ("converter", lambda i, t: direct(
        "conv-riyadh-01", "health", {"queue": 2, "errors": 9, "last_poll_s": 3.5}, t),
        {"bridge_queue_depth": 2, "bridge_errors_total": 9, "bridge_last_poll_age_s": 3.5}),
    "chiller-riyadh-01": ("other", lambda i, t: direct(
        "conv-riyadh-01", "chiller-1/analog-input/7", {"value": "6.7", "units": "degreesCelsius"}, t),
        {"chilled_water_supply_temperature_c": 6.7}),
    "conv-bms-01": ("converter", lambda i, t: direct(
        "conv-bms-01", "health", {"queue": 0, "errors": 3, "last_update_s": 12}, t),
        {"bridge_queue_depth": 0, "bridge_errors_total": 3, "bridge_last_update_age_s": 12}),
    "rf-gw-riyadh-01": ("gateway", lambda i, t: direct(
        "rf-gw-riyadh-01", "bridge/health", {"response_time": round(t.timestamp() * 1000), "process": {"uptime_sec": 7200},
                                             "mqtt": {"connected": True, "queued": 4}}),
        {"gateway_uptime_h": 2, "bridge_queue_depth": 4}),
    "0x00158d0001a1b201": ("other", lambda i, t: direct(
        "rf-gw-riyadh-01", "plant-room-leak",
        {"water_leak": True, "battery": 93, "linkquality": 120, "voltage": 2995, "last_seen": t.isoformat()}),
        {"leak_detected": 1, "battery_pct": 93, "link_quality": 120}),
    "pump-monitor-01": ("other", lambda i, t: direct(  # 113 °F is 45 °C
        "pump-monitor-01", "status", {"vibration": {"rms": 2.25}, "bearing_f": 113, "running": "ON", "ts": t.timestamp()}),
        {"vibration_mm_s": 2.25, "bearing_temperature_c": 45, "running": 1}),
    "a84041000181c006": ("converter", lambda i, t: lorawan(
        # slot 1 5.5 kW as f32, slot 2 700000.1 kWh as tenths in u32, slot 3 229.8 V, slot 9 not read and not mapped
        "a84041000181c006", 10, "0140" "40b00000" "0220" "006acfc1" "0300" "000008fa" "0902" "00000000", i, t),
        {"active_power_kw": 5.5, "energy_import_kwh": 700000.1, "voltage_v": 229.8, **LINK}),
    GATEWAY: ("gateway", lambda i, t: gateway_stats(GATEWAY, t, received=9, good=7, sent=2),
              {"gateway_rx_good": 7, "gateway_rx_damaged": 2, "gateway_tx_sent": 2}),
    "a84041000181c004": ("streetlight", lambda i, t: lorawan(
        "a84041000181c004", 6, "01" "50" "03c4" "00" "00011170" "00" "00" "0000" "01" "000004d2", i, t),
        {("lamp_on", "1"): 1, ("dimming_pct", "1"): 80, ("lamp_power_w", "1"): 96.4, ("lamp_fault", "1"): 0,
         ("lamp_energy_kwh", "1"): 70, ("lamp_energy_kwh", "2"): 1.234,
         ("lamp_on", "2"): 0, ("dimming_pct", "2"): 0, ("lamp_power_w", "2"): 0, ("lamp_fault", "2"): 1, **LINK}),
    "a84041000181c005": ("waste", lambda i, t: lorawan("a84041000181c005", 5, "0352" "fb" "47", i, t),
                         # 850 mm between 1.5 m empty and 0.2 m full is half full
                         {"distance_m": 0.85, "temperature_c": -5, "battery_pct": 71, "fill_pct": 50, **LINK}),
    # Phases: 230.1, 231.0, 229.5 V and 12.34, 10.00, 300.00 A wherever a three-phase meter is below.
    "a84041000181c011": ("energy", lambda i, t: lorawan(  # 2.5, -1 and 0.5 kW, together 2 kW
        "a84041000181c011", 10, VOLTS + AMPS + "00fa" "ff9c" "0032" "000007d0" "03a2" "1771" "006acfd9" "00000096", i, t),
        {**PHASES, ("active_power_kw", "L1"): 2.5, ("active_power_kw", "L2"): -1, ("active_power_kw", "L3"): 0.5,
         "active_power_kw": 2, "power_factor": 0.93, "frequency_hz": 60.01, "energy_import_kwh": 70000.25,
         "energy_export_kwh": 1.5, **LINK}),
    "meter-kiosk-01": ("energy", lambda i, t: collected(  # 70000.25 kWh, low word first
        "meter-kiosk-01", i, t, (3, 256, [0xCFD9, 0x006A, 2301, 1234, 0xFA24, 970, 6001, 1])),
        {"energy_import_kwh": 70000.25, "voltage_v": 230.1, "current_a": 12.34, "active_power_kw": -1.5, "power_factor": 0.97,
         "frequency_hz": 60.01, "tamper_detected": 1}),
    "a84041000181c012": ("energy", lambda i, t: lorawan(
        "a84041000181c012", 11, "006acfd9" "00000096" "0000afc8" "fffff448" + VOLTS + AMPS + "03a2" "fb", i, t),
        {**PHASES, "energy_import_kwh": 70000.25, "energy_export_kwh": 1.5, "active_power_kw": 45, "reactive_power_kvar": -3,
         "power_factor": 0.93, "temperature_c": -5, **LINK}),
    "a84041000181c013": ("energy", lambda i, t: lorawan(
        "a84041000181c013", 12, "006acfd9" "00000096" "0000afc8" "fffff448" "0001174c" + VOLTS + AMPS
        + "03a2" "1771" "05" "06" "07" "18" "19" "1a", i, t),
        {**PHASES, "energy_import_kwh": 70000.25, "reactive_energy_kvarh": 1.5, "active_power_kw": 45, "reactive_power_kvar": -3,
         "demand_kw": 71.5, "power_factor": 0.93, "frequency_hz": 60.01, ("thd_voltage_pct", "L1"): 2.5,
         ("thd_voltage_pct", "L2"): 3, ("thd_voltage_pct", "L3"): 3.5, ("thd_current_pct", "L1"): 12,
         ("thd_current_pct", "L2"): 12.5, ("thd_current_pct", "L3"): 13, **LINK}),
    "a84041000181c014": ("water", lambda i, t: lorawan("a84041000181c014", 13, "042c1d8a" "ff06" "fb" "01" "00" "60", i, t),
        {"water_volume_m3": 70000.01, "flow_m3_h": -0.25, "temperature_c": -5, "leak_detected": 1, "reverse_flow": 0,
         "battery_pct": 96, **LINK}),
    "a84041000181c015": ("water", lambda i, t: lorawan("a84041000181c015", 14, "01" "00" "5b", i, t),
        {"leak_detected": 1, "sensor_cable_fault": 0, "battery_pct": 91, **LINK}),
    "a84041000181c016": ("thermostat", lambda i, t: lorawan("a84041000181c016", 15, "00e1" "2c" "01" "01" "52", i, t),
        {"temperature_c": 22.5, "setpoint_c": 22, "hvac_mode": 1, "running": 1, "battery_pct": 82, **LINK}),
    "a84041000181c017": ("air_quality", lambda i, t: lorawan("a84041000181c017", 16, "02d0" "00f6" "5f", i, t),
        {"co2_ppm": 720, "temperature_c": 24.6, "humidity_pct": 47.5, **LINK}),
    "iaq-office-01": ("air_quality", lambda i, t: collected(
        "iaq-office-01", i, t, (4, 0, [720, 123, 200, 150, 0xFFCE, 482, 500])),
        {"co2_ppm": 720, "pm2_5_ug_m3": 12.3, "pm10_ug_m3": 20, "tvoc_ppb": 150, "temperature_c": -5, "humidity_pct": 48.2,
         "light_lux": 500}),
    "a84041000181c018": ("air_quality", lambda i, t: lorawan(
        "a84041000181c018", 17, "01c2" "04b5" "0018" "0039" "0048" "ffce" "01e2" "5a", i, t),
        {"pm2_5_ug_m3": 45, "pm10_ug_m3": 120.5, "no2_ppb": 24, "o3_ppb": 57, "co_ppm": 0.72, "temperature_c": -5,
         "humidity_pct": 48.2, "battery_pct": 90, **LINK}),
    "valve-ahu-01": ("hvac", lambda i, t: collected("valve-ahu-01", i, t, (3, 0, [455, 1])),
        {"valve_position_pct": 45.5, "equipment_fault": 1}),
    "a84041000181c019": ("hvac", lambda i, t: lorawan("a84041000181c019", 18, "05cd" "1c2a", i, t),
        {"temperature_c": 14.85, "humidity_pct": 72.1, **LINK}),
    "co2-duct-01": ("hvac", lambda i, t: collected("co2-duct-01", i, t, (4, 10, [720, 1])),
        {"co2_ppm": 720, "sensor_warming_up": 1}),
    "dp-filter-01": ("hvac", lambda i, t: collected("dp-filter-01", i, t, (4, 1, [0xFFCE])),
        {"differential_pressure_pa": -5}),
    "velocity-ahu-01": ("hvac", lambda i, t: collected("velocity-ahu-01", i, t, (4, 20, [465, 146])),
        {"air_velocity_m_s": 4.65, "temperature_c": 14.6}),
    "actuator-ahu-01": ("hvac", lambda i, t: pointed("actuator-ahu-01", i, t,
        {"ref": "analog-output,1", "value": 55}, {"ref": "binary-input,1", "value": True}),
        {"damper_position_pct": 55, "equipment_fault": 1}),
    "di-pumps-01": ("hvac", lambda i, t: pointed("di-pumps-01", i, t,
        {"ref": "binary-input,1", "value": True}, {"ref": "binary-input,2", "value": False},
        {"ref": "binary-input,3", "value": True}, {"ref": "binary-input,8", "value": True}),
        {("contact_closed", "Pump 1 run"): 1, ("contact_closed", "Pump 2 run"): 0, "filter_dirty": 1}),
    "do-pumps-01": ("hvac", lambda i, t: pointed("do-pumps-01", i, t,
        {"ref": "binary-output,1", "value": False}, {"ref": "binary-output,2", "value": True}),
        {("relay_on", "Pump 1"): 0, ("relay_on", "Pump 2"): 1}),
    "ai-plant-01": ("hvac", lambda i, t: pointed("ai-plant-01", i, t,  # 12 mA is half of 4 to 20 mA, and half of 4 m
        {"ref": "analog-input,1", "value": 6.9}, {"ref": "analog-input,2", "value": 12}),
        {"chilled_water_supply_temperature_c": 6.9, "level_m": 2}),
    "ao-fans-01": ("hvac", lambda i, t: pointed("ao-fans-01", i, t, {"ref": "analog-output,1", "value": 75}),
        {"output_level_pct": 75}),
    "a84041000181c01a": ("streetlight", lambda i, t: lorawan("a84041000181c01a", 6, "01" "50" "03c4" "00" "00011170", i, t),
        {"lamp_on": 1, "dimming_pct": 80, "lamp_power_w": 96.4, "lamp_fault": 0, "lamp_energy_kwh": 70, **LINK}),
    "a84041000181c01b": ("waste", lambda i, t: lorawan("a84041000181c01b", 19, "1b71" "4e", i, t),
        {"weight_kg": 140.5, "battery_pct": 78, **LINK}),
    "a84041000181c01c": ("waste", lambda i, t: lorawan("a84041000181c01c", 20, "01" "00011170" "54", i, t),
        {"lid_open": 1, "lid_openings_total": 70000, "battery_pct": 84, **LINK}),
    "a84041000181c01d": ("waste", lambda i, t: lorawan(  # Riyadh, 32 km/h
        "a84041000181c01d", 21, "01791980" "02c83564" "20" "01" "42", i, t),
        {"latitude_deg": 24.7136, "longitude_deg": 46.6753, "speed_km_h": 32, "gps_fix": 1, "battery_pct": 66, **LINK}),
}
