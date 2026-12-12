"""
Configurare globală a aplicației, citită din variabile de mediu / .env.

Vezi .env.example pentru lista completă de variabile și valorile lor implicite.
"""

from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    anthropic_api_key: str = ""
    claude_model: str = "claude-sonnet-5-5"

    hf_token: str = ""

    whisper_model: str = "large-v3"
    whisper_device: str = "cuda"
    whisper_compute_type: str = "float16"
    # Viteza transcrierii pentru ETA, în „× realtime” (2.4 = 24 min audio în 10 min).
    # Gol = ultima viteză măsurată (data/stats.json) sau valoarea implicită pe device.
    transcribe_rtf: float | None = None

    redis_url: str = "redis://localhost:6379/0"

    data_dir: str = "data"
    max_clips: int = 8
    min_clip_s: int = 15
    max_clip_s: int = 60


def get_settings() -> Settings:
    return Settings()
