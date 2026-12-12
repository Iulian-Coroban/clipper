"""
Construiește ground_truth.json per episod prin aliniere pe conținut (nu pe
nume), folosind fereastra de dată [data_episod - N zile, data_episod + M
zile] pentru a decide ce shorts sunt candidați, apoi `eval/align_shorts.py`
pentru a decide care candidați se potrivesc efectiv, cu conținutul.

Responsabil: Persoana 2 (selecție) — unealtă de research.

Pași, pentru fiecare episod din --slugs:
1. Candidați = shorts din --shorts-cache (produs de cache_shorts_metadata.py)
   cu upload_date în [data_episod - before, data_episod + after].
2. Pentru fiecare candidat, descarcă subtitrarea json3 (dacă nu e deja în
   --shorts-transcript-cache) și o convertește în Transcript.
3. Rulează eval.align_shorts.align(source=transcript.json episod, shorts=
   candidații lui) — scor de potrivire text, prag --threshold, --min-words.
4. Rezolvare cross-episod: dacă un short e candidat pentru mai multe
   episoade din --slugs (ferestre care se suprapun), câștigă episodul cu
   scorul cel mai mare (dacă >= prag); nu e adăugat în ground_truth-urile
   celorlalte.
5. Scrie shorts/{short_id}.json (Transcript) + ground_truth.json per episod
   (rescrie directorul shorts/ al episodului de la zero — orice atribuire
   veche pe bază de nume e înlocuită).

Rezumabil: transcrierile shorts-urilor se cache-uiesc într-un director
comun (--shorts-transcript-cache), ca să nu se re-descarce dacă un short
e candidat pentru mai multe episoade sau dacă scriptul e reluat.

CLI:
    python eval/tools/build_ground_truth.py \\
        --episodes-csv data/research/episodes.csv \\
        --episodes-dir data/research/episodes \\
        --shorts-cache data/research/shorts_metadata.json \\
        --shorts-transcript-cache data/research/shorts_transcripts \\
        --slugs melek-... therealred-... gheboasa-... \\
        [--before-days 2] [--after-days 30] \\
        [--threshold 70] [--min-words 15] [--language ro] [--sleep 1.0]
"""

from __future__ import annotations

import argparse
import csv
import json
import shutil
import statistics
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent.parent))

from align_shorts import align, to_ground_truth  # noqa: E402
from yt_subs_to_transcript import json3_to_transcript  # noqa: E402

from app.schemas import write_json  # noqa: E402

DATE_FMT = "%Y%m%d"


def parse_date(s: str) -> datetime | None:
    if not s or not s.isdigit() or len(s) != 8:
        return None
    try:
        return datetime.strptime(s, DATE_FMT)
    except ValueError:
        return None


def load_episodes(csv_path: Path, slugs: list[str]) -> list[dict]:
    with csv_path.open(encoding="utf-8") as f:
        rows = {r["slug"]: r for r in csv.DictReader(f)}
    missing = [s for s in slugs if s not in rows]
    if missing:
        raise SystemExit(f"slug-uri inexistente în {csv_path}: {missing}")
    return [rows[s] for s in slugs]


def load_shorts_cache(path: Path) -> dict[str, dict]:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def find_candidates(
    episode: dict, shorts_cache: dict[str, dict], before_days: int, after_days: int
) -> list[str]:
    ep_date = parse_date(episode["data_upload"])
    if ep_date is None:
        return []
    lo = ep_date - timedelta(days=before_days)
    hi = ep_date + timedelta(days=after_days)
    out = []
    for short_id, meta in shorts_cache.items():
        d = parse_date(meta.get("upload_date", ""))
        if d is not None and lo <= d <= hi:
            out.append(short_id)
    return out


def ensure_short_transcript(
    short_id: str, cache_dir: Path, language: str, sleep_s: float
) -> Path | None:
    transcript_path = cache_dir / f"{short_id}.json"
    if transcript_path.exists():
        return transcript_path

    cache_dir.mkdir(parents=True, exist_ok=True)
    json3_path = cache_dir / f"{short_id}.{language}.json3"
    if not json3_path.exists():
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
                str(cache_dir / "%(id)s"),
                f"https://www.youtube.com/watch?v={short_id}",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        time.sleep(sleep_s)
    if not json3_path.exists():
        return None

    data = json.loads(json3_path.read_text(encoding="utf-8"))
    transcript = json3_to_transcript(data, language=language)
    write_json(transcript_path, transcript)
    return transcript_path


def resolve_winners(by_short: dict[str, list[tuple[str, object]]]) -> dict[str, str | None]:
    """Pentru fiecare short, episodul cu scorul cel mai mare dintre cele acceptate.

    Un short fără niciun rezultat acceptat (sub prag sau prea scurt) nu
    câștigă nimic (None) — nu e atribuit niciunui episod.
    """
    winner_per_short: dict[str, str | None] = {}
    for short_id, entries in by_short.items():
        accepted = [(slug, r) for slug, r in entries if r.accepted]
        if not accepted:
            winner_per_short[short_id] = None
            continue
        best_slug, _ = max(accepted, key=lambda t: t[1].score)
        winner_per_short[short_id] = best_slug
    return winner_per_short


def process_batch(
    episodes: list[dict],
    episodes_dir: Path,
    shorts_cache: dict[str, dict],
    transcript_cache_dir: Path,
    before_days: int,
    after_days: int,
    threshold: float,
    min_words: int,
    language: str,
    sleep_s: float,
) -> list[dict]:
    candidates_by_episode: dict[str, list[str]] = {}
    for ep in episodes:
        candidates_by_episode[ep["slug"]] = find_candidates(
            ep, shorts_cache, before_days, after_days
        )

    all_candidate_ids = sorted({sid for ids in candidates_by_episode.values() for sid in ids})
    print(f"candidați unici (toate episoadele din lot): {len(all_candidate_ids)}")
    fetched = 0
    for i, short_id in enumerate(all_candidate_ids, 1):
        path = ensure_short_transcript(short_id, transcript_cache_dir, language, sleep_s)
        if path is not None:
            fetched += 1
        if i % 10 == 0:
            print(f"  ... transcrieri shorts: {i}/{len(all_candidate_ids)}")
    print(f"transcrieri shorts disponibile: {fetched}/{len(all_candidate_ids)}")

    # scor_per_episod[slug] = lista AlignResult pentru candidații acelui episod
    scor_per_episod: dict[str, list] = {}
    # by_short[short_id] = lista (slug, AlignResult) din toate episoadele unde a fost candidat
    by_short: dict[str, list[tuple[str, object]]] = {}

    for ep in episodes:
        slug = ep["slug"]
        ep_dir = episodes_dir / slug
        source = ep_dir / "transcript.json"
        shorts_dir = ep_dir / "shorts"
        if shorts_dir.exists():
            shutil.rmtree(shorts_dir)
        shorts_dir.mkdir(parents=True)

        for short_id in candidates_by_episode[slug]:
            src = transcript_cache_dir / f"{short_id}.json"
            if src.exists():
                shutil.copy(src, shorts_dir / f"{short_id}.json")

        results = align(source, shorts_dir, threshold=threshold, min_words=min_words)
        scor_per_episod[slug] = results
        for r in results:
            by_short.setdefault(r.short, []).append((slug, r))

    winner_per_short = resolve_winners(by_short)

    report = []
    total_aligned = 0
    for ep in episodes:
        slug = ep["slug"]
        ep_dir = episodes_dir / slug
        shorts_dir = ep_dir / "shorts"
        results = scor_per_episod[slug]

        winning = [r for r in results if r.accepted and winner_per_short.get(r.short) == slug]
        write_json(ep_dir / "ground_truth.json", to_ground_truth(winning))

        # shorts/ ține doar transcrierile câștigătoare + cele respinse direct de align;
        # scoatem din shorts/ candidații care au fost câștigați de alt episod.
        for r in results:
            if r.accepted and winner_per_short.get(r.short) != slug:
                lost_path = shorts_dir / f"{r.short}.json"
                if lost_path.exists():
                    lost_path.unlink()

        scores = [r.score for r in results]
        median_score = round(statistics.median(scores), 1) if scores else None
        total_aligned += len(winning)
        report.append(
            {
                "slug": slug,
                "candidati": len(results),
                "aliniate": len(winning),
                "scor_median": median_score,
            }
        )

    print(f"\ntotal shorts aliniate (lot curent): {total_aligned}")
    return report


def print_report(report: list[dict]) -> None:
    print(f"\n{'episod':<65} {'candidati':>9} {'aliniate':>8} {'scor median':>12}")
    for row in report:
        sm = f"{row['scor_median']:.1f}" if row["scor_median"] is not None else "-"
        print(f"{row['slug']:<65} {row['candidati']:>9} {row['aliniate']:>8} {sm:>12}")


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Construiește ground_truth.json per episod prin aliniere pe conținut"
    )
    parser.add_argument("--episodes-csv", required=True, type=Path)
    parser.add_argument("--episodes-dir", required=True, type=Path)
    parser.add_argument("--shorts-cache", required=True, type=Path)
    parser.add_argument("--shorts-transcript-cache", required=True, type=Path)
    parser.add_argument("--slugs", required=True, nargs="+")
    parser.add_argument("--before-days", type=int, default=2)
    parser.add_argument("--after-days", type=int, default=30)
    parser.add_argument("--threshold", type=float, default=70.0)
    parser.add_argument("--min-words", type=int, default=15)
    parser.add_argument("--language", default="ro")
    parser.add_argument("--sleep", type=float, default=1.0)
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    episodes = load_episodes(args.episodes_csv, args.slugs)
    shorts_cache = load_shorts_cache(args.shorts_cache)
    print(f"shorts in cache de metadate: {len(shorts_cache)}")

    report = process_batch(
        episodes,
        args.episodes_dir,
        shorts_cache,
        args.shorts_transcript_cache,
        args.before_days,
        args.after_days,
        args.threshold,
        args.min_words,
        args.language,
        args.sleep,
    )
    print_report(report)


if __name__ == "__main__":
    main()
