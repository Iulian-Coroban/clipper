"""
Construiește (incremental, cu cache pe disc) metadatele complete (titlu,
durată, dată de upload) pentru shorts-urile de pe un canal YouTube.

Responsabil: Persoana 2 (selecție) — unealtă de research.

De ce există: `yt-dlp --flat-playlist` pe tab-ul /shorts NU dă dată de
upload și nici durată (ambele vin "NA") — doar id și titlu. Pentru dată e
nevoie de o cerere completă per short, mult mai costisitoare. Fiindcă
shorts-urile sunt listate de la cel mai recent la cel mai vechi, nu e nevoie
să le batem pe toate: ne oprim când am acoperit deja cea mai veche dată de
care avem nevoie (--stop-before-date).

Rezumabil: cache-ul (--cache) e un JSON {short_id: {...}}, scris pe disc
după fiecare lot — o reluare (aceeași comandă) sare id-urile deja cunoscute
și continuă de unde a rămas, fără să refetch-eze nimic. Pauză mică
(--sleep) între loturi, ca să nu băgăm presiune pe o conexiune slabă.

CLI:
    python eval/tools/cache_shorts_metadata.py \\
        --shorts-channel-url https://www.youtube.com/@selly/shorts \\
        --cache data/research/shorts_metadata.json \\
        --stop-before-date 20230512 \\
        [--batch-size 25] [--sleep 1.5] [--max-shorts 1486]
"""

from __future__ import annotations

import argparse
import json
import subprocess
import time
from pathlib import Path


def _run_yt_dlp(args: list[str]) -> str:
    result = subprocess.run(["yt-dlp", *args], capture_output=True, text=True, check=False)
    return result.stdout


def list_flat_ids(shorts_channel_url: str, max_shorts: int) -> list[str]:
    out = _run_yt_dlp(
        [
            "--flat-playlist",
            "--playlist-end",
            str(max_shorts),
            "--print",
            "%(id)s",
            shorts_channel_url,
        ]
    )
    return [line.strip() for line in out.splitlines() if line.strip()]


def fetch_batch_metadata(video_ids: list[str]) -> dict[str, dict]:
    urls = [f"https://www.youtube.com/watch?v={vid}" for vid in video_ids]
    out = _run_yt_dlp(
        [
            "--skip-download",
            "--ignore-errors",
            "--no-warnings",
            "--print",
            "%(id)s|||%(title)s|||%(duration)s|||%(view_count)s|||%(upload_date)s|||%(description)s",
            *urls,
        ]
    )
    meta: dict[str, dict] = {}
    for line in out.splitlines():
        parts = line.split("|||")
        if len(parts) < 6:
            continue
        vid, title, dur, views, upload, desc = (
            parts[0],
            parts[1],
            parts[2],
            parts[3],
            parts[4],
            "|||".join(parts[5:]),
        )
        meta[vid] = {
            "title": title,
            "duration_s": dur,
            "views": views,
            "upload_date": upload,
            "description": desc,
        }
    return meta


def load_cache(path: Path) -> dict[str, dict]:
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {}


def save_cache(path: Path, cache: dict[str, dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Cache incremental de metadate (dată, durată) pentru shorts"
    )
    parser.add_argument("--shorts-channel-url", required=True)
    parser.add_argument("--cache", required=True, type=Path)
    parser.add_argument(
        "--stop-before-date",
        required=True,
        help="YYYYMMDD — se oprește după primul lot complet mai vechi decât această dată",
    )
    parser.add_argument("--batch-size", type=int, default=25)
    parser.add_argument("--sleep", type=float, default=1.5)
    parser.add_argument("--max-shorts", type=int, default=1486)
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    cache = load_cache(args.cache)
    print(f"cache existent: {len(cache)} shorts")

    ids = list_flat_ids(args.shorts_channel_url, args.max_shorts)
    print(f"shorts listate (flat): {len(ids)}")

    pending = [vid for vid in ids if vid not in cache]
    print(f"de obținut: {len(pending)}")

    for i in range(0, len(pending), args.batch_size):
        batch = pending[i : i + args.batch_size]
        meta = fetch_batch_metadata(batch)
        cache.update(meta)
        save_cache(args.cache, cache)

        dates = [m["upload_date"] for m in meta.values() if m["upload_date"].isdigit()]
        oldest_in_batch = min(dates) if dates else None
        print(
            f"lot {i // args.batch_size + 1}: {len(meta)}/{len(batch)} ok, "
            f"cel mai vechi din lot = {oldest_in_batch}"
        )

        if oldest_in_batch is not None and oldest_in_batch < args.stop_before_date:
            print(f"am trecut de {args.stop_before_date}, mă opresc (restul ar fi și mai vechi)")
            break

        time.sleep(args.sleep)

    print(f"\ncache final: {len(cache)} shorts în {args.cache}")


if __name__ == "__main__":
    main()
