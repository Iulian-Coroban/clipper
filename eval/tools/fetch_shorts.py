"""
Listează shorts-urile unui canal YouTube (fără descărcare de video), le
atribuie unui episod din episodes.csv (după titlu/descriere, comparate cu
numele invitaților extrase din titlul episodului), descarcă subtitrările
automate pentru shorts-urile atribuite și le convertește în Transcript.

Responsabil: Persoana 2 (selecție) — unealtă de research.

Atribuire: din titlul fiecărui episod (partea de dinaintea „:", ex.
„PRUNEA vs. CAPARCO") extragem nume candidate, pe fiecare parte din „vs.".
Un short e atribuit episodului al cărui nume candidat (cel mai lung găsit)
apare în titlul+descrierea lui. Dacă două episoade diferite au un nume de
aceeași lungime găsit, short-ul e ambiguu și e ignorat (nu e atribuit
nimănui) — mai bine lipsă decât atribuire greșită.

Citește: --episodes-csv (slug, titlu — produse de list_channel_episodes.py)
Scrie, per episod, în --out-dir/{slug}/:
    shorts.csv                 (short_id, titlu, durata_s, vizualizari, data_upload)
    shorts/{short_id}.json     (app.schemas.Transcript, din subtitrarea automată)

CLI:
    python eval/tools/fetch_shorts.py \\
        --shorts-channel-url https://www.youtube.com/@selly/shorts \\
        --episodes-csv data/research/episodes.csv \\
        --out-dir data/research/episodes \\
        --limit 200 [--language ro] [--force]
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import subprocess
import unicodedata
from pathlib import Path

from yt_subs_to_transcript import json3_to_transcript

from app.schemas import write_json

_VS_SPLIT_RE = re.compile(r"\s+vs\.?\s+", re.IGNORECASE)
_PAREN_RE = re.compile(r"\(([^)]+)\)")


def _run_yt_dlp(args: list[str]) -> str:
    result = subprocess.run(["yt-dlp", *args], capture_output=True, text=True, check=False)
    return result.stdout


def _normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if not unicodedata.combining(c))
    return text.lower()


def extract_episode_keywords(title: str) -> list[str]:
    """Extrage numele candidate (invitați) dintr-un titlu de episod, de dinaintea „:"."""
    head = title.split(":", 1)[0]
    keywords: list[str] = []
    for part in _VS_SPLIT_RE.split(head):
        part = part.strip()
        alias_match = _PAREN_RE.search(part)
        base = _PAREN_RE.sub("", part).strip()
        if len(base) >= 3:
            keywords.append(_normalize(base))
        if alias_match and len(alias_match.group(1).strip()) >= 3:
            keywords.append(_normalize(alias_match.group(1).strip()))
    return [k for k in keywords if k]


def _contains_keyword(norm_text: str, keyword: str) -> bool:
    return re.search(rf"\b{re.escape(keyword)}\b", norm_text) is not None


def assign_short_to_episode(short_text: str, episodes: list[dict]) -> str | None:
    norm_text = _normalize(short_text)
    best_per_episode: dict[str, int] = {}
    for ep in episodes:
        best = 0
        for kw in ep["keywords"]:
            if kw and _contains_keyword(norm_text, kw):
                best = max(best, len(kw))
        if best > 0:
            best_per_episode[ep["slug"]] = best

    if not best_per_episode:
        return None

    max_len = max(best_per_episode.values())
    winners = [slug for slug, length in best_per_episode.items() if length == max_len]
    return winners[0] if len(winners) == 1 else None


def list_shorts_flat(shorts_channel_url: str, limit: int) -> list[tuple[str, str]]:
    out = _run_yt_dlp(
        [
            "--flat-playlist",
            "--playlist-end",
            str(limit),
            "--print",
            "%(id)s|||%(title)s",
            shorts_channel_url,
        ]
    )
    rows = []
    for line in out.splitlines():
        parts = line.split("|||")
        if len(parts) == 2:
            rows.append((parts[0], parts[1]))
    return rows


def fetch_shorts_metadata(video_ids: list[str]) -> dict[str, dict]:
    """O cerere completă per short (nu flat): titlu, descriere, durată, vizualizări, data."""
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


def fetch_short_subs_json3(video_id: str, language: str, dest_dir: Path) -> Path | None:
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
            f"https://www.youtube.com/watch?v={video_id}",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    return out_path if out_path.exists() else None


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Listează shorts, le atribuie unui episod, descarcă subtitrările"
    )
    parser.add_argument("--shorts-channel-url", required=True)
    parser.add_argument("--episodes-csv", required=True, type=Path)
    parser.add_argument("--out-dir", required=True, type=Path)
    parser.add_argument("--limit", type=int, default=200)
    parser.add_argument("--language", default="ro")
    parser.add_argument("--force", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = _parse_args()

    with args.episodes_csv.open(encoding="utf-8") as f:
        episode_rows = list(csv.DictReader(f))
    episodes = [
        {"slug": r["slug"], "titlu": r["titlu"], "keywords": extract_episode_keywords(r["titlu"])}
        for r in episode_rows
    ]

    flat_shorts = list_shorts_flat(args.shorts_channel_url, args.limit)
    print(f"shorts listate: {len(flat_shorts)}")

    meta = fetch_shorts_metadata([vid for vid, _ in flat_shorts])
    print(f"metadate complete obținute pentru: {len(meta)} shorts")

    assigned: dict[str, list[dict]] = {ep["slug"]: [] for ep in episodes}
    unassigned = 0
    for vid, _flat_title in flat_shorts:
        info = meta.get(vid)
        if info is None:
            continue
        combined_text = f"{info['title']} {info['description']}"
        slug = assign_short_to_episode(combined_text, episodes)
        if slug is None:
            unassigned += 1
            continue
        assigned[slug].append({"short_id": vid, **info})

    print(f"atribuite: {sum(len(v) for v in assigned.values())}  neatribuite: {unassigned}")

    for slug, shorts in assigned.items():
        if not shorts:
            continue
        episode_dir = args.out_dir / slug
        shorts_dir = episode_dir / "shorts"
        shorts_dir.mkdir(parents=True, exist_ok=True)

        with (episode_dir / "shorts.csv").open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(
                f, fieldnames=["short_id", "title", "duration_s", "views", "upload_date"]
            )
            writer.writeheader()
            for s in shorts:
                writer.writerow(
                    {
                        "short_id": s["short_id"],
                        "title": s["title"],
                        "duration_s": s["duration_s"],
                        "views": s["views"],
                        "upload_date": s["upload_date"],
                    }
                )

        converted = 0
        for s in shorts:
            transcript_path = shorts_dir / f"{s['short_id']}.json"
            if transcript_path.exists() and not args.force:
                converted += 1
                continue
            json3_path = fetch_short_subs_json3(s["short_id"], args.language, shorts_dir)
            if json3_path is None:
                continue
            data = json.loads(json3_path.read_text(encoding="utf-8"))
            transcript = json3_to_transcript(data, language=args.language)
            write_json(transcript_path, transcript)
            converted += 1

        print(f"[{slug}] {converted}/{len(shorts)} shorts cu transcript")


if __name__ == "__main__":
    main()
