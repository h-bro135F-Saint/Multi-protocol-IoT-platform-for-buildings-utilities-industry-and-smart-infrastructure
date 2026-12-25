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
        "a84041000181c003", 4, "02d0" "00f6" "01e2" "0032" "007b" "00c8" "0096" "01f4", i, t),
        {"co2_ppm": 720, "temperature_c": 24.6, "humidity_pct": 48.2, "pm1_ug_m3": 5, "pm2_5_ug_m3": 12.3,
         "pm10_ug_m3": 20, "tvoc_ppb": 150, "light_lux": 500, **LINK}),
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
        "a84041000181c004", 6, "01" "50" "03c4" "00" "00" "00" "0000" "01", i, t),
        {("lamp_on", "1"): 1, ("dimming_pct", "1"): 80, ("lamp_power_w", "1"): 96.4, ("lamp_fault", "1"): 0,
         ("lamp_on", "2"): 0, ("dimming_pct", "2"): 0, ("lamp_power_w", "2"): 0, ("lamp_fault", "2"): 1, **LINK}),
    "a84041000181c005": ("waste", lambda i, t: lorawan("a84041000181c005", 5, "0352" "fb" "47", i, t),
                         # 850 mm between 1.5 m empty and 0.2 m full is half full
                         {"distance_m": 0.85, "temperature_c": -5, "battery_pct": 71, "fill_pct": 50, **LINK}),
}
