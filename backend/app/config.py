"""
Configurare globală a aplicației, citită din variabile de mediu / .env.

Vezi .env.example pentru lista completă de variabile și valorile lor implicite.
"""

from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    anthropic_api_key: str = ""
    claude_model: str = "claude-haiku-5-5"

    hf_token: str = ""

    whisper_model: str = "large-v3"
    whisper_device: str = "cuda"
    whisper_compute_type: str = "float16"
    # 0 = implicitul bibliotecii (whisperx.load_model foloseşte 4); are efect doar
    # pe CPU (vezi transcribe.py) — pe GPU threads-ul CPU nu contează.
    whisper_threads: int = 0
    # Implicit 4, ca pe GPU să nu se schimbe nimic față de comportamentul dinainte
    # de această setare.
    whisper_batch_size: int = 4
    # Viteza transcrierii pentru ETA, în „× realtime” (2.4 = 24 min audio în 10 min).
    # Gol = ultima viteză măsurată (data/stats.json) sau valoarea implicită pe device.
    transcribe_rtf: float | None = None

    redis_url: str = "redis://localhost:6379/0"

    data_dir: str = "data"
    max_clips: int = 8
    min_clip_s: int = 15
    max_clip_s: int = 60
    # Urmărirea feței nu mai schimbă ținta decât la o tăietură de cameră reală
    # sau după o mutare confirmată pe mai multe cadre (vezi reframe.py,
    # track_stable). False = algoritmul vechi, neschimbat (pick_face/track),
    # ca să putem reveni dintr-o setare dacă varianta nouă arată mai rău pe
    # vreun episod.
    reframe_stable: bool = True


def get_settings() -> Settings:
    return Settings()
