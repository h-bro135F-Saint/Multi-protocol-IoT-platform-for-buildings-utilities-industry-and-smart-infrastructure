"""Plausible values for each device. Counters are functions of clock time, so they never run backwards."""

import math
from random import gauss

EPOCH = 1_760_000_000  # counters start here
DAY = 86400


def wave(ts: float, period: float, low: float, high: float) -> float:
    return low + (high - low) * (0.5 - 0.5 * math.cos(2 * math.pi * ts / period))


def tank_percent(ts: float, cycle: float | None) -> float:
    """History drifts gently. Live, a 12-minute demo cycle empties the tank, holds it low, then refills it."""
    if cycle is None:
        return wave(ts, DAY / 2, 48, 82)
    if cycle < 240:
        return 45 - 31 * cycle / 240
    if cycle < 400:
        return 14
    if cycle < 520:
        return 14 + 66 * (cycle - 400) / 120
    return 80 - 35 * (cycle - 520) / 200


def play(device: dict, ts: float, cycle: float | None) -> dict:
    """What a device of the simulated fleet measures now. The generic model needs to be told what it is."""
    return measure(device.get("plays", device["model_key"]), device["install"], ts, cycle)


def measure(model: str, install: dict, ts: float, cycle: float | None) -> dict:
    hour = (ts / 3600 + 3) % 24  # Riyadh
    busy = max(0.0, math.sin(math.pi * (hour - 7) / 11)) if 7 < hour < 18 else 0.0
    n = ts - EPOCH
    match model:
        case "energy_single_phase_din":
            w = 2 * math.pi / 5400
            kw, volts, pf = 6 + 3 * math.sin(w * n), 230 + gauss(0, 1.2), 0.94
            return {"voltage_v": volts, "current_a": kw * 1000 / volts / pf, "active_power_kw": kw,
                    "power_factor": pf, "frequency_hz": 60 + gauss(0, 0.02),
                    "energy_import_kwh": (6 * n - 3 / w * math.cos(w * n)) / 3600 + 100}
        case "water_meter_12v":
            w = 2 * math.pi / 3600
            return {"flow_m3_h": 1.2 + math.sin(w * n), "temperature_c": 26 + gauss(0, 0.1),
                    "water_volume_m3": (1.2 * n - math.cos(w * n) / w) / 3600 + 50,
                    "supply_voltage_v": 12.1 + gauss(0, 0.03), "leak_detected": 0, "reverse_flow": 0}
        case "water_level_lorawan":
            level = tank_percent(ts, cycle) / 100 * install["full_level_m"]
            return {"distance_m": install["sensor_height_m"] - level + gauss(0, 0.002), "battery_pct": 87}
        case "thermostat_touchscreen":
            return {"temperature_c": 23 + 1.5 * busy + gauss(0, 0.1), "setpoint_c": 23,
                    "hvac_mode": 1 if busy else 3}
        case "iaq_8in1_indoor":
            pm = wave(ts, 7200, 6, 22)
            return {"co2_ppm": 440 + 620 * busy + gauss(0, 12), "temperature_c": 23.2 + 1.4 * busy,
                    "humidity_pct": wave(ts, DAY, 34, 48), "pm1_ug_m3": pm * 0.6, "pm2_5_ug_m3": pm,
                    "pm10_ug_m3": pm * 1.7, "tvoc_ppb": 120 + 200 * busy, "light_lux": 15 + 420 * busy}
        case "hvac_edge_controller_mai_2026":
            return {"supply_air_temperature_c": round(14.5 + gauss(0, 0.2), 2),
                    "return_air_temperature_c": round(23.5 + busy, 2),
                    "duct_static_pressure_pa": round(250 + gauss(0, 5), 1),
                    "valve_position_pct": round(30 + 50 * busy, 1), "fan_running": 1}
        case "converter_bacnet_to_mqtt":
            return {"bridge_queue_depth": max(0, round(gauss(1, 1))), "bridge_errors_total": int(n // 20000),
                    "bridge_last_poll_age_s": round(abs(gauss(3, 1)), 1)}
        case "converter_mqtt_to_bacnet":  # live, the simulated converter reports its real state
            return {"bridge_queue_depth": 0, "bridge_errors_total": 0, "bridge_last_update_age_s": round(abs(gauss(5, 2)), 1)}
        case "converter_modbus_to_lorawan":
            w = 2 * math.pi / 2700
            return {"active_power_kw": 4 + 2 * math.sin(w * n), "voltage_v": 229 + gauss(0, 1),
                    "energy_import_kwh": (4 * n - 2 / w * math.cos(w * n)) / 3600 + 100,
                    "bridge_errors_total": int(n // 40000) % 65000, "bridge_last_poll_age_s": round(abs(gauss(5, 2))),
                    "bridge_queue_depth": 0}
        case "gateway_rf":
            return {"bridge_running": 1, "gateway_uptime_h": n / 3600, "bridge_queue_depth": 0}
        case "chiller":
            supply = 6.8 + gauss(0, 0.15)
            return {"chilled_water_supply_temperature_c": round(supply, 2),
                    "chilled_water_return_temperature_c": round(supply + 3 + 2.5 * busy, 2), "running": 1}
        case "pump_monitor":
            return {"vibration_mm_s": round(2.1 + abs(gauss(0, 0.3)), 2),
                    "bearing_temperature_c": 44 + 6 * busy + gauss(0, 0.3), "running": 1}
        case "zigbee_leak":
            return {"leak_detected": 0, "battery_pct": 93, "link_quality": round(gauss(120, 8))}
        case "zigbee_climate":
            return {"temperature_c": round(24 + 2 * busy + gauss(0, 0.1), 2), "humidity_pct": round(wave(ts, DAY, 30, 45), 2),
                    "battery_pct": 88, "link_quality": round(gauss(90, 8))}
        case "zigbee_motion":
            return {"motion_detected": int(ts // 60 % 3 == 0), "light_lux": round(20 + 300 * busy), "battery_pct": 76,
                    "link_quality": round(gauss(75, 8))}
        case "gateway_lorawan_outdoor":  # history only; live, the simulated gateway counts its real traffic
            return {"gateway_rx_good": max(0, round(gauss(6, 1))), "gateway_rx_damaged": 0, "gateway_tx_sent": 0}
        case "gateway_iot_industrial":
            return {"gateway_uptime_h": n / 3600, "readings_waiting": 0, "readings_dropped": 0}
        case "streetlight_double_pole":
            on = hour >= 17.75 or hour < 5.75
            dim = 0 if not on else 100 if hour >= 17.75 else 60
            out = {}
            for channel in ("1", "2"):
                out |= {("lamp_on", channel): int(on), ("dimming_pct", channel): dim, ("lamp_fault", channel): 0,
                        ("lamp_power_w", channel): dim * 1.2 + (gauss(0, 0.8) if on else 0)}
            return out
        case "waste_level":
            fill = wave(ts, DAY * 1.5, 12, 78) / 100
            empty, full = install["empty_distance_m"], install["full_distance_m"]
            return {"distance_m": empty - fill * (empty - full), "temperature_c": wave(ts - 10800, DAY, 14, 27),
                    "battery_pct": 71}
    raise KeyError(model)


def obey(values: dict, settings: dict) -> dict:
    """Readings after commands: `settings` is keyed by (metric, channel)."""
    out = dict(values)
    for (metric, channel), value in settings.items():
        out[(metric, channel) if channel else metric] = value
    for channel in ("1", "2"):
        if (("lamp_on", channel) in settings) or (("dimming_pct", channel) in settings):
            level = out[("dimming_pct", channel)]
            on = settings.get(("lamp_on", channel), int(level > 0))
            if on and not level:
                level = 100
            level = level if on else 0
            out |= {("lamp_on", channel): on, ("dimming_pct", channel): level,
                    ("lamp_power_w", channel): level * 1.2}
    return out
