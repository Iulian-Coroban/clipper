"""
Listează episoadele de pe un canal YouTube (fără descărcare de video) și
scrie un episodes.csv: slug, titlu, url, durată, fișier local (gol, de
completat manual), in_local (TBD).

Responsabil: Persoana 2 (selecție) — unealtă de research, nu face parte din
pipeline-ul principal (de aceea stă în eval/tools/, nu în backend/app/pipeline/).

Folosește `yt-dlp --flat-playlist` pentru lista inițială (rapidă, fără cereri
per-video), apoi face o cerere completă per video filtrat, ca să obțină data
reală de upload (necesară pentru sortarea „cele mai recente N" — ordinea
paginii canalului nu e garantată).

CLI:
    python eval/tools/list_channel_episodes.py \\
        --channel-url https://www.youtube.com/@selly/videos \\
        --out data/research/episodes.csv \\
        --include POLIGRAF "Detectorul de Minciuni" \\
        --exclude "BEST OF" "CEI MAI" \\
        --limit 30
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import subprocess
import unicodedata
from pathlib import Path


def _run_yt_dlp(args: list[str]) -> str:
    result = subprocess.run(["yt-dlp", *args], capture_output=True, text=True, check=True)
    return result.stdout


def list_flat(channel_url: str) -> list[tuple[str, str, int | None]]:
    """Returnează (video_id, titlu, durata_s) pentru toate video-urile din tab, în ordinea paginii."""
    out = _run_yt_dlp(
        ["--flat-playlist", "--print", "%(id)s|||%(title)s|||%(duration)s", channel_url]
    )
    rows = []
    for line in out.splitlines():
        parts = line.split("|||")
        if len(parts) != 3:
            continue
        vid, title, dur = parts
        rows.append((vid, title, int(dur) if dur.isdigit() else None))
    return rows


def filter_episodes(
    rows: list[tuple[str, str, int | None]], include: list[str], exclude: list[str]
) -> list[tuple[str, str, int | None]]:
    def matches(title: str) -> bool:
        t = title.lower()
        if any(ex.lower() in t for ex in exclude):
            return False
        return any(inc.lower() in t for inc in include)

    return [r for r in rows if matches(r[1])]


def fetch_upload_dates(video_ids: list[str]) -> dict[str, str]:
    """O cerere completă per video (nu flat), doar pentru data de upload (YYYYMMDD)."""
    urls = [f"https://www.youtube.com/watch?v={vid}" for vid in video_ids]
    out = _run_yt_dlp(
        [
            "--skip-download",
            "--ignore-errors",
            "--no-warnings",
            "--print",
            "%(id)s|||%(upload_date)s",
            *urls,
        ]
    )
    dates: dict[str, str] = {}
    for line in out.splitlines():
        parts = line.split("|||")
        if len(parts) == 2:
            dates[parts[0]] = parts[1]
    return dates


def slugify(title: str, video_id: str, max_len: int = 60) -> str:
    text = unicodedata.normalize("NFKD", title)
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    text = re.sub(r"-{2,}", "-", text)
    if len(text) > max_len:
        text = text[:max_len].rstrip("-")
    return f"{text}-{video_id[:6].lower()}"


def build_episodes_csv(
    channel_url: str, include: list[str], exclude: list[str], limit: int | None
) -> list[dict]:
    flat = list_flat(channel_url)
    filtered = filter_episodes(flat, include, exclude)

    dates = fetch_upload_dates([vid for vid, _, _ in filtered])
    enriched = [(vid, title, dur, dates.get(vid, "")) for vid, title, dur in filtered]
    enriched.sort(key=lambda r: r[3], reverse=True)

    if limit is not None and len(enriched) > limit:
        enriched = enriched[:limit]

    rows = []
    seen_slugs: set[str] = set()
    for vid, title, dur, upload_date in enriched:
        slug = slugify(title, vid)
        if slug in seen_slugs:
            raise ValueError(f"slug duplicat: {slug}")
        seen_slugs.add(slug)
        rows.append(
            {
                "slug": slug,
                "titlu": title,
                "url": f"https://www.youtube.com/watch?v={vid}",
                "durata_s": dur if dur is not None else "",
                "data_upload": upload_date,
                "fisier_local": "",
                "in_local": "TBD",
            }
        )
    return rows


def write_episodes_csv(rows: list[dict], out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = ["slug", "titlu", "url", "durata_s", "data_upload", "fisier_local", "in_local"]
    with out_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Listează episoadele unui canal YouTube într-un CSV"
    )
    parser.add_argument("--channel-url", required=True)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--include", nargs="+", required=True, help="cuvinte-cheie în titlu (OR)")
    parser.add_argument(
        "--exclude", nargs="*", default=[], help="cuvinte-cheie de exclus din titlu"
    )
    parser.add_argument("--limit", type=int, default=None, help="păstrează doar cele mai recente N")
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    rows = build_episodes_csv(args.channel_url, args.include, args.exclude, args.limit)
    write_episodes_csv(rows, args.out)
    print(f"scrise {len(rows)} episoade în {args.out}")
    print(json.dumps([r["titlu"] for r in rows[:5]], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
