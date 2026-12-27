"""Sunrise and sunset, by the equations of NOAA's solar calculator. Good to about a minute at these latitudes."""

import math
from datetime import UTC, date, datetime, timedelta

HORIZON = 90.833  # degrees from straight up: the sun's upper edge on the horizon, with ordinary refraction


def _position(minutes: float, day: date) -> tuple[float, float]:
    """The sun's declination in degrees and the equation of time in minutes, `minutes` after midnight UTC."""
    century = ((day - date(2000, 1, 1)).days - 0.5 + minutes / 1440) / 36525
    longitude = (280.46646 + century * (36000.76983 + century * 0.0003032)) % 360
    anomaly = math.radians(357.52911 + century * (35999.05029 - 0.0001537 * century))
    eccentricity = 0.016708634 - century * (0.000042037 + 0.0000001267 * century)
    centre = (math.sin(anomaly) * (1.914602 - century * (0.004817 + 0.000014 * century))
              + math.sin(2 * anomaly) * (0.019993 - 0.000101 * century) + math.sin(3 * anomaly) * 0.000289)
    node = math.radians(125.04 - 1934.136 * century)
    apparent = math.radians(longitude + centre - 0.00569 - 0.00478 * math.sin(node))
    tilt = math.radians(23.439291 - century * 0.0130042 + 0.00256 * math.cos(node))
    y, twice = math.tan(tilt / 2) ** 2, 2 * math.radians(longitude)
    equation = 4 * math.degrees(
        y * math.sin(twice) - 2 * eccentricity * math.sin(anomaly)
        + 4 * eccentricity * y * math.sin(anomaly) * math.cos(twice)
        - 0.5 * y * y * math.sin(2 * twice) - 1.25 * eccentricity ** 2 * math.sin(2 * anomaly))
    return math.degrees(math.asin(math.sin(tilt) * math.sin(apparent))), equation


def sun(day: date, latitude: float, longitude: float) -> tuple[datetime, datetime] | None:
    """Sunrise and sunset belonging to this date at the place. None where the sun does not rise or set that day."""
    out = []
    for side in (1, -1):
        minutes = 720.0 - 4 * longitude
        for _ in range(3):
            declination, equation = _position(minutes, day)
            lat, dec = math.radians(latitude), math.radians(declination)
            cosine = math.cos(math.radians(HORIZON)) / (math.cos(lat) * math.cos(dec)) - math.tan(lat) * math.tan(dec)
            if not -1 <= cosine <= 1:
                return None
            minutes = 720 - 4 * (longitude + side * math.degrees(math.acos(cosine))) - equation
        out.append(datetime(day.year, day.month, day.day, tzinfo=UTC) + timedelta(minutes=minutes))
    return out[0], out[1]
