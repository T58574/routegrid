"""Weather tool — current conditions and forecast."""

import logging

import httpx

logger = logging.getLogger(__name__)

GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"

CURRENT_PARAMS = (
    "temperature_2m,relative_humidity_2m,apparent_temperature,"
    "precipitation,rain,snowfall,weather_code,cloud_cover,"
    "wind_speed_10m,wind_direction_10m,wind_gusts_10m,is_day"
)
DAILY_PARAMS = (
    "weather_code,temperature_2m_max,temperature_2m_min,"
    "apparent_temperature_max,apparent_temperature_min,"
    "precipitation_sum,rain_sum,snowfall_sum,"
    "uv_index_max,wind_speed_10m_max,wind_gusts_10m_max,"
    "wind_direction_10m_dominant,sunrise,sunset"
)

# WMO Weather interpretation codes
WMO_CODES = {
    0: "Clear sky",
    1: "Mainly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Foggy",
    48: "Depositing rime fog",
    51: "Light drizzle",
    53: "Moderate drizzle",
    55: "Dense drizzle",
    56: "Light freezing drizzle",
    57: "Dense freezing drizzle",
    61: "Slight rain",
    63: "Moderate rain",
    65: "Heavy rain",
    66: "Light freezing rain",
    67: "Heavy freezing rain",
    71: "Slight snowfall",
    73: "Moderate snowfall",
    75: "Heavy snowfall",
    77: "Snow grains",
    80: "Slight rain showers",
    81: "Moderate rain showers",
    82: "Violent rain showers",
    85: "Slight snow showers",
    86: "Heavy snow showers",
    95: "Thunderstorm",
    96: "Thunderstorm with slight hail",
    99: "Thunderstorm with heavy hail",
}


def _wind_direction(deg: float | int | None) -> str:
    if deg is None:
        return "?"
    dirs = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
            "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]
    return dirs[round(deg / 22.5) % 16]


def _wmo_desc(code: int | None) -> str:
    if code is None:
        return "Unknown"
    return WMO_CODES.get(code, f"Code {code}")


def _has_cyrillic(text: str) -> bool:
    return any("\u0400" <= ch <= "\u04ff" for ch in text)


async def _geocode(client: httpx.AsyncClient, city: str) -> tuple[float, float, str]:
    """Resolve city name to (lat, lon, display_name). Picks largest city by population."""
    lang = "ru" if _has_cyrillic(city) else "en"
    resp = await client.get(GEOCODING_URL, params={
        "name": city, "count": 5, "language": lang, "format": "json",
    })
    resp.raise_for_status()
    results = resp.json().get("results")
    if not results:
        raise ValueError(f"City '{city}' not found")
    # Pick largest city by population
    results.sort(key=lambda x: x.get("population", 0), reverse=True)
    r = results[0]
    name = r.get("name", city)
    country = r.get("country", "")
    display = f"{name}, {country}" if country else name
    return r["latitude"], r["longitude"], display


async def get_weather(city: str) -> str:
    """Get current weather and 3-day forecast for a city."""
    try:
        return await _fetch_weather(city)
    except httpx.HTTPStatusError as e:
        return f"Weather request error: HTTP {e.response.status_code}"
    except ValueError as e:
        return str(e)
    except Exception as e:
        return f"Failed to get weather for '{city}': {e}"


async def _fetch_weather(city: str) -> str:
    async with httpx.AsyncClient(timeout=15) as client:
        lat, lon, display_name = await _geocode(client, city)

        resp = await client.get(FORECAST_URL, params={
            "latitude": lat,
            "longitude": lon,
            "current": CURRENT_PARAMS,
            "daily": DAILY_PARAMS,
            "timezone": "auto",
            "forecast_days": 3,
            "wind_speed_unit": "ms",
        })
        resp.raise_for_status()
        data = resp.json()

    cur = data["current"]
    daily = data["daily"]

    temp = cur["temperature_2m"]
    feels = cur["apparent_temperature"]
    humidity = cur["relative_humidity_2m"]
    wind = cur["wind_speed_10m"]
    wind_dir = _wind_direction(cur["wind_direction_10m"])
    gusts = cur["wind_gusts_10m"]
    cloud = cur["cloud_cover"]
    rain = cur["rain"]
    snow = cur["snowfall"]
    desc = _wmo_desc(cur["weather_code"])

    # Build precipitation detail
    precip_parts = []
    if rain and rain > 0:
        precip_parts.append(f"rain {rain} mm")
    if snow and snow > 0:
        precip_parts.append(f"snow {snow} cm")
    precip_str = f"  Precipitation: {', '.join(precip_parts)}\n" if precip_parts else ""

    lines = [
        f"Weather in {display_name}:",
        f"  {desc}, cloud cover {cloud}%",
        f"  Temperature: {temp}°C (feels like {feels}°C)",
        f"  Humidity: {humidity}%",
        f"  Wind: {wind} m/s {wind_dir}, gusts {gusts} m/s",
    ]
    if precip_str:
        lines.append(precip_str.rstrip())
    lines.append("")
    lines.append("3-day forecast:")

    for i in range(len(daily.get("time", []))):
        date = daily["time"][i]
        d_desc = _wmo_desc(daily["weather_code"][i])
        t_max = daily["temperature_2m_max"][i]
        t_min = daily["temperature_2m_min"][i]
        d_precip = daily["precipitation_sum"][i] or 0
        d_snow = daily["snowfall_sum"][i] or 0
        d_uv = daily["uv_index_max"][i]
        d_wind = daily["wind_speed_10m_max"][i]
        d_wind_dir = _wind_direction(daily["wind_direction_10m_dominant"][i])
        sunrise = daily["sunrise"][i][11:16] if daily["sunrise"][i] else ""
        sunset = daily["sunset"][i][11:16] if daily["sunset"][i] else ""

        extras = []
        if d_precip > 0:
            extras.append(f"precip {d_precip:.1f}mm")
        if d_snow > 0:
            extras.append(f"snow {d_snow:.1f}cm")
        if d_uv is not None and d_uv >= 3:
            extras.append(f"UV {d_uv:.0f}")
        extras_str = f" | {', '.join(extras)}" if extras else ""

        lines.append(
            f"  {date}: {t_min}..{t_max}°C, {d_desc}, "
            f"wind {d_wind} m/s {d_wind_dir}{extras_str} "
            f"(sun {sunrise}-{sunset})"
        )

    return "\n".join(lines)


def get_tool_definitions() -> list[dict]:
    """Return tool definitions for registration."""
    return [
        {
            "name": "get_weather",
            "description": (
                "Get current weather and 3-day forecast for a city. "
                "Returns temperature, feels like, humidity, wind, cloud cover, "
                "precipitation, UV index, sunrise/sunset. "
                "Supports city names in any language (e.g. 'Moscow', 'Москва', 'Tokyo')."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "city": {
                        "type": "string",
                        "description": "City name (e.g. 'Moscow', 'Москва', 'London')",
                    },
                },
                "required": ["city"],
            },
            "func": get_weather,
        },
    ]
