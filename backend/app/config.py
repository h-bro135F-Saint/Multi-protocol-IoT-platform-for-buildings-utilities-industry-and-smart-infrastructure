from functools import lru_cache

from pydantic import model_validator
from pydantic_settings import BaseSettings

DEV_SECRET = "development-only-secret-change-me-0123456789"


class Settings(BaseSettings):
    environment: str = "development"
    database_url: str = "postgresql://iot:iot@localhost:5432/iot"
    jwt_secret: str = DEV_SECRET
    session_hours: int = 12
    demo_password: str = ""

    mqtt_host: str = "localhost"
    mqtt_port: int = 1883
    mqtt_username: str = ""
    mqtt_password: str = ""

    # ChirpStack, the LoRaWAN network server. Empty means LoRaWAN devices cannot be registered or commanded.
    chirpstack_url: str = ""
    chirpstack_key_file: str = ""
    lorawan_region: str = "EU868"
    lorawan_region_config: str = "eu868"
    demo_history_hours: int = 0

    # Site collectors connect here. The address must be reachable from the sites, and is written into the
    # broker's certificate.
    collector_host: str = "localhost"
    collector_port: int = 8883
    # MQTT devices, gateways and converters connect to the same host on this port, with a password over TLS.
    device_port: int = 8884
    # The broker reads the devices' logins from this file. Empty means the worker does not write it.
    logins_file: str = ""
    # Holds the authority that signs collector certificates. Empty means no collector can be connected.
    ca_folder: str = ""

    # Readings older than this are stored as history but do not raise alarms.
    live_window_s: int = 900
    # Device clocks may run slightly ahead; anything further ahead is rejected.
    max_clock_ahead_s: int = 300

    @model_validator(mode="after")
    def safe_secret(self):
        if len(self.jwt_secret) < 32:
            raise ValueError("JWT_SECRET must be at least 32 characters")
        if self.environment != "development" and self.jwt_secret == DEV_SECRET:
            raise ValueError("Set your own JWT_SECRET outside development")
        return self


@lru_cache
def settings() -> Settings:
    return Settings()
