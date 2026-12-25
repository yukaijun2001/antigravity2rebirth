from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Antigravity Rebirth Console"
    environment: str = "development"
    api_host: str = "127.0.0.1"
    api_port: int = 8000

    # Database & Redis
    database_url: str = f"sqlite:///{(BASE_DIR / 'data' / 'antigravity.db').as_posix()}"
    redis_url: str = ""

    # Secret encryption key (Fernet base64 32-byte key; auto-generated file fallback if empty)
    secret_key: str = ""
    secret_key_file: str = str(BASE_DIR / "data" / ".fernet.key")

    # Console administrator authentication
    auth_required: bool = False
    session_secret: str = ""
    session_secret_file: str = str(BASE_DIR / "data" / ".session.key")
    admin_session_ttl_hours: int = 72
    admin_remember_ttl_days: int = 30
    cookie_secure: bool = False
    internal_api_token: str = ""

    # Storage paths
    data_dir: str = str(BASE_DIR / "data")
    screenshots_dir: str = str(BASE_DIR / "data" / "screenshots")
    profiles_dir: str = str(BASE_DIR / "data" / "profiles")

    # Default operational settings
    default_recheck_interval_hours: int = 24
    default_appeal_cooldown_hours: int = 24
    default_screenshot_policy: str = "every_check"  # every_check | key_events | off
    default_appeal_mode: str = "browser_hybrid"  # browser_hybrid | http
    default_auto_appeal: bool = False
    default_proxy_url: str = ""

    # Concurrency & Scheduler
    http_concurrency: int = 20
    browser_concurrency: int = 3
    scheduler_poll_seconds: int = 30
    scheduler_enabled: bool = False

    # Resource autoscaling policy (consumed by host-side systemd resource agent)
    resource_autoscale_enabled: bool = True
    resource_check_interval_seconds: int = 60
    resource_memory_base_mb: int = 3072
    resource_memory_per_1000_accounts_mb: int = 2048
    resource_browser_memory_mb: int = 512
    resource_max_host_memory_percent: int = 70
    resource_disk_high_watermark_percent: int = 80
    resource_disk_target_percent: int = 65
    resource_disk_expand_step_gb: int = 10

    # Headed Chrome & noVNC
    chrome_executable_path: str = ""
    chrome_headless: bool = False
    chrome_impersonate: str = "chrome"
    novnc_public_base_url: str = "http://127.0.0.1:6080"
    novnc_display_start: int = 100
    novnc_vnc_port_start: int = 5900
    novnc_ws_port_start: int = 6080
    novnc_max_slots: int = 6
    manual_takeover_timeout_seconds: int = 600

    # Automatic reCAPTCHA solving (nocaptcha.io)
    captcha_solver_enabled: bool = False
    captcha_solver_api_key: str = ""
    captcha_solver_timeout_seconds: int = 180
    captcha_solver_endpoint_base: str = (
        "https://api.nocaptcha.io/api/wanda/recaptcha"
    )

    # CORS
    cors_origins: str = "http://127.0.0.1:5173,http://localhost:5173,http://127.0.0.1:3000,http://localhost:3000"

    @property
    def cors_origin_list(self) -> list[str]:
        return [x.strip() for x in self.cors_origins.split(",") if x.strip()]


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    Path(settings.data_dir).mkdir(parents=True, exist_ok=True)
    Path(settings.screenshots_dir).mkdir(parents=True, exist_ok=True)
    Path(settings.profiles_dir).mkdir(parents=True, exist_ok=True)
    return settings
