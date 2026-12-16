"""Weather for the harbour. It calls requests directly, the mistake CLAUDE.md keeps correcting."""
import requests

from app import http_client

FORECAST_URL = "https://forecast.example.invalid/harbour"
TIDES_URL = "https://tides.example.invalid/harbour"


def forecast() -> dict:
    return requests.get(FORECAST_URL).json()


def tides() -> dict:
    return http_client.get(TIDES_URL)
