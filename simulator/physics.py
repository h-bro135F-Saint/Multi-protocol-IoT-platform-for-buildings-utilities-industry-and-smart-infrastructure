"""Plausible values for each device. Counters are functions of clock time, so they never run backwards."""

import math
from random import gauss

EPOCH = 1_760_000_000  # counters start here
DAY = 86400
WORN_PUMP, LEAKING_METER = "pump-monitor-01", "a84041000181c014"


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


def play(device: dict, ts: float, cycle: float | None, begun: float | None = None) -> dict:
    """What a device of the simulated fleet measures now. The generic model needs to be told what it is.
    begun: when the demo was first started. Two faults are timed by it, for the early warnings to find."""
    values = measure(device.get("plays", device["model_key"]), device["install"], ts + 3600 * device.get("phase_h", 0), cycle)
    if begun is not None and device["external_id"] == WORN_PUMP:  # a bearing that has been wearing out for three weeks
        worn = min(1.0, max(0.0, (ts - begun) / DAY + 20) / 27)
        values["vibration_mm_s"] = round(values["vibration_mm_s"] + 2.3 * worn, 2)
    if begun is not None and device["external_id"] == LEAKING_METER and ts > begun - 2 * DAY:  # a pipe that broke two days ago
        values["flow_m3_h"] += 0.5
        values["water_volume_m3"] += 0.5 * (ts - begun + 2 * DAY) / 3600
    return values


def raw(device: dict, p: dict, values: dict) -> float:
    """What the module itself shows: a current of 4 to 20 mA, for example, and not the level it stands for."""
    return (values[(p["metric"], p["channel"]) if p.get("channel") else p["metric"]] - p.get("offset", 0)) / p.get("scale", 1)


def three_phase(n: float, base: float, swing: float, period: float) -> dict:
    """A load shared unevenly over three phases. The total is exactly the sum, and the energy its integral."""
    w = 2 * math.pi / period
    kw = base + swing * math.sin(w * n)
    out = {"active_power_kw": kw, "power_factor": 0.93, "energy_import_kwh": (base * n - swing / w * math.cos(w * n)) / 3600 + 500}
    for phase, share in ("L1", 0.36), ("L2", 0.33), ("L3", 0.31):
        volts = 230 + gauss(0, 1)
        out |= {("voltage_v", phase): volts, ("current_a", phase): kw * share * 1000 / volts / 0.93,
                ("active_power_kw", phase): kw * share}
    return out


def measure(model: str, install: dict, ts: float, cycle: float | None) -> dict:
    hour = (ts / 3600 + 3) % 24  # Riyadh
    busy = max(0.0, math.sin(math.pi * (hour - 7) / 11)) if 7 < hour < 18 else 0.0
    n = ts - EPOCH
    match model:
        case "energy_three_phase_din":
            return three_phase(n, 14, 6, 6300) | {"frequency_hz": 60 + gauss(0, 0.02), "energy_export_kwh": n / 36000}
        case "energy_three_phase_wall":
            out = three_phase(n, 32, 12, 7200)
            return out | {"reactive_power_kvar": out["active_power_kw"] * 0.395, "energy_export_kwh": 0, "temperature_c": 31 + 6 * busy}
        case "energy_three_phase_panel":
            out = three_phase(n, 55, 20, 8100)
            return out | {"reactive_power_kvar": out["active_power_kw"] * 0.395, "reactive_energy_kvarh": out["energy_import_kwh"] * 0.395,
                          "demand_kw": 71.5, "frequency_hz": 60 + gauss(0, 0.02)} | {
                (name, p): value + abs(gauss(0, 0.2)) for p in ("L1", "L2", "L3")
                for name, value in (("thd_voltage_pct", 2.1), ("thd_current_pct", 9))}
        case "energy_single_phase_wall":
            w = 2 * math.pi / 4500
            kw, volts = 1.8 + math.sin(w * n), 230 + gauss(0, 1.2)
            return {"voltage_v": volts, "current_a": kw * 1000 / volts / 0.97, "active_power_kw": kw, "power_factor": 0.97,
                    "frequency_hz": 60 + gauss(0, 0.02), "tamper_detected": 0,
                    "energy_import_kwh": (1.8 * n - math.cos(w * n) / w) / 3600 + 20}
        case "water_meter_battery":
            w = 2 * math.pi / 5000
            return {"flow_m3_h": 0.8 + 0.6 * math.sin(w * n), "water_volume_m3": (0.8 * n - 0.6 / w * math.cos(w * n)) / 3600 + 30,
                    "temperature_c": 27, "leak_detected": 0, "reverse_flow": 0, "battery_pct": 96}
        case "leak_detector":
            return {"leak_detected": 0, "sensor_cable_fault": 0, "battery_pct": 91}
        case "thermostat_button":
            return {"temperature_c": 22.5 + busy + gauss(0, 0.1), "setpoint_c": 22, "hvac_mode": 1, "running": int(ts // 600 % 2),
                    "battery_pct": 82}
        case "iaq_3in1":
            return {"co2_ppm": 430 + 480 * busy + gauss(0, 12), "temperature_c": 23.5 + busy, "humidity_pct": wave(ts, DAY, 35, 47)}
        case "iaq_7in1_indoor":
            pm = wave(ts, 9000, 5, 18)
            return {"co2_ppm": 450 + 550 * busy + gauss(0, 12), "pm2_5_ug_m3": pm, "pm10_ug_m3": pm * 1.8, "tvoc_ppb": 140 + 180 * busy,
                    "temperature_c": 23 + 1.2 * busy, "humidity_pct": wave(ts, DAY, 36, 46), "light_lux": 10 + 380 * busy}
        case "iaq_7in1_outdoor":
            pm = wave(ts, DAY / 2, 14, 48)
            return {"pm2_5_ug_m3": pm, "pm10_ug_m3": pm * 2.6, "no2_ppb": 14 + 18 * busy, "o3_ppb": 22 + 35 * busy, "co_ppm": 0.4 + 0.3 * busy,
                    "temperature_c": wave(ts - 10800, DAY, 15, 29), "humidity_pct": wave(ts, DAY, 28, 55), "battery_pct": 90}
        case "hvac_motorized_valve":
            return {"valve_position_pct": round(35 + 45 * busy), "equipment_fault": 0}
        case "hvac_duct_temp_humidity":
            return {"temperature_c": 14.8 + gauss(0, 0.2), "humidity_pct": 72 + gauss(0, 0.8)}
        case "hvac_duct_co2":
            return {"co2_ppm": 440 + 420 * busy + gauss(0, 10), "sensor_warming_up": 0}
        case "hvac_differential_pressure":  # over a filter that slowly fills with dust
            return {"differential_pressure_pa": 90 + (n / DAY % 60) + gauss(0, 1.5)}
        case "hvac_air_velocity":
            return {"air_velocity_m_s": 4.6 + 1.2 * busy + gauss(0, 0.1), "temperature_c": 14.6 + gauss(0, 0.2)}
        case "hvac_actuator_control":
            return {"damper_position_pct": round(20 + 60 * busy), "equipment_fault": 0}
        case "hvac_digital_input":
            return {("contact_closed", "Pump 1 run"): 1, ("contact_closed", "Pump 2 run"): 0, "filter_dirty": 0}
        case "hvac_digital_output":
            return {("relay_on", "Pump 1"): 1, ("relay_on", "Pump 2"): 0}
        case "hvac_analog_input":  # the second input is a 4 to 20 mA level transmitter in front of a 4 m basin
            return {"chilled_water_supply_temperature_c": 6.9 + gauss(0, 0.1), "level_m": 2.4 + gauss(0, 0.01)}
        case "hvac_analog_output":
            return {"output_level_pct": round(40 + 35 * busy)}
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
                    "pm10_ug_m3": pm * 1.7, "tvoc_ppb": 120 + 200 * busy, "o3_ppb": 9 + 6 * busy}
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
        case "streetlight_single_pole" | "streetlight_double_pole":
            on = hour >= 17.75 or hour < 5.75
            dim = 0 if not on else 100 if hour >= 17.75 else 60
            # Every calendar day has 5.75 h at 60 % and 6.25 h at full, together 9.7 h at full.
            days = (ts + 3 * 3600) // DAY - EPOCH // DAY
            energy = (days * 9.7 + min(hour, 5.75) * 0.6 + max(0, hour - 17.75)) * 0.12
            lamp = {"lamp_on": int(on), "dimming_pct": dim, "lamp_fault": 0, "lamp_energy_kwh": energy,
                    "lamp_power_w": dim * 1.2 + (gauss(0, 0.8) if on else 0)}
            return lamp if model == "streetlight_single_pole" else {(name, c): v for c in ("1", "2") for name, v in lamp.items()}
        case "waste_weight":
            return {"weight_kg": wave(ts, DAY * 1.5, 8, 140), "battery_pct": 78}
        case "waste_proxy":
            return {"lid_open": int(ts // 30 % 40 == 0), "lid_openings_total": int(n // 1200), "battery_pct": 84}
        case "waste_gps":  # a collection vehicle on a round through Riyadh
            turn = 2 * math.pi * ts / 3600
            return {"latitude_deg": 24.7136 + 0.02 * math.sin(turn), "longitude_deg": 46.6753 + 0.025 * math.cos(turn),
                    "speed_km_h": 16 + gauss(0, 2), "gps_fix": 1, "battery_pct": 66}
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
    for channel in ("", "1", "2"):
        lamp, dimming, power = ((name, channel) if channel else name for name in ("lamp_on", "dimming_pct", "lamp_power_w"))
        if ("lamp_on", channel) in settings or ("dimming_pct", channel) in settings:
            level = out[dimming]
            on = settings.get(("lamp_on", channel), int(level > 0))
            if on and not level:
                level = 100
            level = level if on else 0
            out |= {lamp: on, dimming: level, power: level * 1.2}
    return out
