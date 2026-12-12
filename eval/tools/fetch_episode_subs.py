"""
Descarcă subtitrările automate (fără video) pentru fiecare episod din
episodes.csv și le convertește în transcript.json (contractul Transcript).

Responsabil: Persoana 2 (selecție) — unealtă de research.

Citește: --episodes-csv (coloanele slug, url, produse de list_channel_episodes.py)
Scrie, per episod, în --out-dir/{slug}/:
    {video_id}.{language}.json3   (subtitrarea brută, pentru depanare)
    transcript.json               (app.schemas.Transcript)

Dacă transcript.json există deja pentru un episod și nu se dă --force,
episodul e sărit (cache, ca să nu reluăm descărcări grele).

CLI:
    python eval/tools/fetch_episode_subs.py --episodes-csv data/research/episodes.csv \\
        --out-dir data/research/episodes [--language ro] [--force]
"""

from __future__ import annotations

import argparse
import csv
import json
import subprocess
from pathlib import Path

from yt_subs_to_transcript import json3_to_transcript

from app.schemas import write_json


def fetch_subs_json3(url: str, video_id: str, language: str, dest_dir: Path) -> Path | None:
    dest_dir.mkdir(parents=True, exist_ok=True)
    out_path = dest_dir / f"{video_id}.{language}.json3"
    if out_path.exists():
        return out_path

    subprocess.run(
        [
            "yt-dlp",
            "--skip-download",
            "--write-auto-subs",
            "--sub-langs",
            language,
            "--sub-format",
            "json3",
            "-o",
            str(dest_dir / "%(id)s"),
            url,
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    return out_path if out_path.exists() else None


def fetch_episode(slug: str, url: str, out_dir: Path, language: str, force: bool) -> bool:
    episode_dir = out_dir / slug
    transcript_path = episode_dir / "transcript.json"
    if transcript_path.exists() and not force:
        return True

    video_id = url.rsplit("v=", 1)[-1]
    json3_path = fetch_subs_json3(url, video_id, language, episode_dir)
    if json3_path is None:
        print(f"[lipsă subtitrare] {slug}")
        return False

    data = json.loads(json3_path.read_text(encoding="utf-8"))
    transcript = json3_to_transcript(data, language=language)
    write_json(transcript_path, transcript)
    print(f"[ok] {slug}: {len(transcript.words)} cuvinte, {transcript.duration:.1f}s")
    return True


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Descarcă subtitrări automate și le convertește în transcript.json"
    )
    parser.add_argument("--episodes-csv", required=True, type=Path)
    parser.add_argument("--out-dir", required=True, type=Path)
    parser.add_argument("--language", default="ro")
    parser.add_argument("--force", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    with args.episodes_csv.open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    ok = 0
    for row in rows:
        if fetch_episode(row["slug"], row["url"], args.out_dir, args.language, args.force):
            ok += 1

    print(f"\n{ok}/{len(rows)} episoade cu transcript.json")


if __name__ == "__main__":
    main()
