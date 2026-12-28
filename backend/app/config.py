from functools import lru_cache
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings

DEV_SECRET = "development-only-secret-change-me-0123456789"


class Settings(BaseSettings):
    environment: str = "development"
    database_url: str = "postgresql://iot:iot@localhost:5432/iot"
    jwt_secret: str = DEV_SECRET
    session_hours: int = 12
    demo_password: str = ""
    # The API plays the simulated devices itself, with no broker, worker or ChirpStack. For a public demo only: see docs/vercel.md.
    demo_live: bool = False
    # Live updates are ended and taken up again by the browser after so long. 0 means never; some hosts cut long answers off.
    stream_seconds: int = 0
    # Shown in people's authenticator apps.
    product_name: str = "IoT platform"
    # Encrypts the secrets of two-step sign-in. Empty means JWT_SECRET does. Without the same key those people cannot sign in until two-step is switched off for them.
    data_key: str = ""
    # How many of our own servers pass requests on to the API, so that the caller's real address is known.
    proxies: int = 0
    # The people who run the platform hear about its own problems here. Empty means the problems are only logged.
    operator_email: str = ""
    # Raw messages older than this are deleted; the readings taken from them stay. 0 keeps them for ever.
    raw_message_days: int = 0
    # The same for the activity log.
    audit_days: int = 0
    # The operator is told when no backup has succeeded for this long. 0 means that no backups are expected.
    backup_hours: int = 0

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

    # Where people open the dashboard. Used in the links of emails.
    public_url: str = "http://localhost:3000"
    # Outgoing mail server. Without a host no email is sent; notifications still appear on the dashboard.
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_security: Literal["starttls", "tls", "none"] = "starttls"
    mail_from: str = "alerts@localhost"
    # Holds the key that signs notifications to phones and browsers. Empty means they cannot be switched on.
    push_folder: str = ""
    # Browsers name the address that messages for them go to. Only the browser makers' own services are accepted.
    push_hosts: tuple[str, ...] = ("fcm.googleapis.com", ".push.services.mozilla.com", ".push.apple.com",
                                   ".notify.windows.com")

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
        if self.environment != "development" and len(self.data_key) < 32:
            raise ValueError("Outside development, DATA_KEY must be at least 32 characters")
        if self.environment != "development" and self.demo_password and not (self.demo_live and len(self.demo_password) >= 12):
            raise ValueError("Outside development, DEMO_PASSWORD must be empty, or at least 12 characters with DEMO_LIVE")
        if self.smtp_password and self.smtp_security == "none":
            raise ValueError("SMTP_SECURITY must be starttls or tls when a password is used")
        return self


@lru_cache
def settings() -> Settings:
    return Settings()
