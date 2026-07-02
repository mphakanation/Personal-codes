"""
A.C.E Weather Client
Fetches current conditions and today's forecast from Open-Meteo
(https://open-meteo.com) -- completely free, no API key, no account.
Geocoding is also handled by Open-Meteo's geocoding API so the user
just sets a city name in config.yaml and everything resolves from there.

External API is used only for data (weather), not for intelligence --
exactly as the original spec permits.
"""
import logging
from dataclasses import dataclass
from typing import Optional

import requests

logger = logging.getLogger("ace.weather_client")

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"

# WMO Weather Interpretation Codes -> human-readable descriptions
WMO_CODES = {
    0: "clear sky", 1: "mainly clear", 2: "partly cloudy", 3: "overcast",
    45: "foggy", 48: "depositing rime fog",
    51: "light drizzle", 53: "moderate drizzle", 55: "heavy drizzle",
    61: "slight rain", 63: "moderate rain", 65: "heavy rain",
    71: "slight snow", 73: "moderate snow", 75: "heavy snow",
    77: "snow grains",
    80: "slight showers", 81: "moderate showers", 82: "violent showers",
    85: "slight snow showers", 86: "heavy snow showers",
    95: "thunderstorm", 96: "thunderstorm with slight hail",
    99: "thunderstorm with heavy hail",
}


@dataclass
class WeatherReport:
    city: str
    temperature_c: float
    feels_like_c: float
    condition: str
    wind_kph: float
    humidity_percent: float
    rain_chance_percent: int
    temp_max_c: float
    temp_min_c: float
    rain_total_mm: float

    def summary(self) -> str:
        return (
            f"{self.temperature_c:.0f}°C, {self.condition} "
            f"(feels like {self.feels_like_c:.0f}°C). "
            f"High {self.temp_max_c:.0f}°C / Low {self.temp_min_c:.0f}°C. "
            f"Rain chance: {self.rain_chance_percent}%. "
            f"Wind: {self.wind_kph:.0f} km/h. "
            f"Humidity: {self.humidity_percent:.0f}%."
        )


class WeatherError(Exception):
    pass


class WeatherClient:
    def __init__(self, city: str, timeout: int = 10):
        self.city = city
        self.timeout = timeout
        self._lat: Optional[float] = None
        self._lon: Optional[float] = None

    def _geocode(self) -> None:
        if self._lat is not None:
            return  # already resolved
        try:
            resp = requests.get(
                GEOCODE_URL,
                params={"name": self.city, "count": 1, "language": "en", "format": "json"},
                timeout=self.timeout,
            )
            resp.raise_for_status()
            results = resp.json().get("results")
            if not results:
                raise WeatherError(f"City '{self.city}' not found by Open-Meteo geocoding.")
            self._lat = results[0]["latitude"]
            self._lon = results[0]["longitude"]
            logger.debug("Geocoded '%s' -> (%.4f, %.4f)", self.city, self._lat, self._lon)
        except requests.RequestException as e:
            raise WeatherError(f"Geocoding request failed: {e}") from e

    def fetch(self) -> WeatherReport:
        self._geocode()
        try:
            resp = requests.get(
                FORECAST_URL,
                params={
                    "latitude": self._lat,
                    "longitude": self._lon,
                    "current": ",".join([
                        "temperature_2m",
                        "relative_humidity_2m",
                        "apparent_temperature",
                        "weather_code",
                        "wind_speed_10m",
                    ]),
                    "daily": ",".join([
                        "temperature_2m_max",
                        "temperature_2m_min",
                        "precipitation_sum",
                        "precipitation_probability_max",
                    ]),
                    "timezone": "auto",
                    "forecast_days": 1,
                },
                timeout=self.timeout,
            )
            resp.raise_for_status()
        except requests.RequestException as e:
            raise WeatherError(f"Forecast request failed: {e}") from e

        data = resp.json()
        cur  = data["current"]
        day  = data["daily"]

        return WeatherReport(
            city               = self.city,
            temperature_c      = cur["temperature_2m"],
            feels_like_c       = cur["apparent_temperature"],
            condition          = WMO_CODES.get(cur["weather_code"], "unknown"),
            wind_kph           = cur["wind_speed_10m"],
            humidity_percent   = cur["relative_humidity_2m"],
            rain_chance_percent= day["precipitation_probability_max"][0] or 0,
            temp_max_c         = day["temperature_2m_max"][0],
            temp_min_c         = day["temperature_2m_min"][0],
            rain_total_mm      = day["precipitation_sum"][0] or 0.0,
        )
