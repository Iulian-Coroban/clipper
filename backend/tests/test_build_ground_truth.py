import sys
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parents[2] / "eval" / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from align_shorts import AlignResult  # noqa: E402
from build_ground_truth import process_batch, resolve_winners  # noqa: E402
from eval_schemas import GroundTruth  # noqa: E402

from app.schemas import Transcript, Word, read_json, write_json  # noqa: E402


def _make_transcript(words: list[str], step: float = 1.0, dur: float = 0.8) -> Transcript:
    return Transcript(
        language="ro",
        duration=len(words) * step,
        words=[
            Word(w=w, start=i * step, end=i * step + dur, speaker="SPK_0")
            for i, w in enumerate(words)
        ],
    )


def test_resolve_winners_picks_best_accepted_score_when_candidate_at_two_episodes() -> None:
    by_short = {
        "s_both": [
            ("ep_a", AlignResult(short="s_both", score=95.0, start=0.0, end=2.0, accepted=True)),
            ("ep_b", AlignResult(short="s_both", score=78.0, start=1.0, end=3.0, accepted=True)),
        ]
    }

    winners = resolve_winners(by_short)

    assert winners["s_both"] == "ep_a"


def test_resolve_winners_returns_none_when_all_below_threshold() -> None:
    by_short = {
        "s_low": [
            ("ep_a", AlignResult(short="s_low", score=40.0, start=0.0, end=2.0, accepted=False)),
        ]
    }

    winners = resolve_winners(by_short)

    assert winners["s_low"] is None


def test_resolve_winners_returns_none_for_too_short_subtitle() -> None:
    by_short = {
        "s_short": [
            (
                "ep_a",
                AlignResult(
                    short="s_short", score=0.0, start=None, end=None, accepted=False, reason="prea scurt"
                ),
            ),
        ]
    }

    winners = resolve_winners(by_short)

    assert winners["s_short"] is None


# Fraza comună, destul de lungă ca să treacă de min_words implicit (15).
_PHRASE_A = [
    "eu", "zic", "ca", "nu", "am", "mintit", "niciodata", "in",
    "toata", "viata", "mea", "asta", "e", "sigur", "adevarat", "clar",
]
# Aceeași frază, un singur cuvânt schimbat -- potrivire aproximativă, nu exactă.
_PHRASE_B = [*_PHRASE_A[:6], "candva", *_PHRASE_A[7:]]


def test_process_batch_assigns_shared_candidate_to_single_best_episode(tmp_path: Path) -> None:
    episodes_dir = tmp_path / "episodes"
    (episodes_dir / "ep_a").mkdir(parents=True)
    (episodes_dir / "ep_b").mkdir(parents=True)
    write_json(
        episodes_dir / "ep_a" / "transcript.json",
        _make_transcript(["buna", "ziua", "astazi", *_PHRASE_A, "finalul", "episodului"]),
    )
    write_json(
        episodes_dir / "ep_b" / "transcript.json",
        _make_transcript(["buna", "ziua", "astazi", *_PHRASE_B, "finalul", "episodului"]),
    )

    transcript_cache_dir = tmp_path / "shorts_transcripts"
    transcript_cache_dir.mkdir()
    # candidat pentru ambele episoade (fereastra de dată le include pe amândouă),
    # potrivire exactă pe ep_a, aproximativă pe ep_b -- trebuie să câștige ep_a.
    write_json(transcript_cache_dir / "s_both.json", _make_transcript(_PHRASE_A))
    # candidat doar pentru ep_a, text nelegat de conținutul episodului -- respins (scor sub prag).
    write_json(
        transcript_cache_dir / "s_low.json",
        _make_transcript(
            ["masina", "rosie", "merge", "rapid", "pe", "sosea", "cu", "multi",
             "cai", "putere", "si", "motor", "puternic", "nou", "azi"]
        ),
    )
    # candidat doar pentru ep_a, potrivire exactă dar prea scurt (sub min_words implicit 15).
    write_json(transcript_cache_dir / "s_tooshort.json", _make_transcript(_PHRASE_A[:5]))

    episodes = [
        {"slug": "ep_a", "data_upload": "20240101"},
        {"slug": "ep_b", "data_upload": "20240105"},
    ]
    shorts_cache = {
        "s_both": {"upload_date": "20240103"},  # în fereastra ambelor episoade
        "s_low": {"upload_date": "20240102"},  # doar în fereastra ep_a
        "s_tooshort": {"upload_date": "20240102"},  # doar în fereastra ep_a
    }

    report = process_batch(
        episodes,
        episodes_dir,
        shorts_cache,
        transcript_cache_dir,
        before_days=2,
        after_days=30,
        threshold=70.0,
        min_words=15,
        language="ro",
        sleep_s=0.0,
    )

    by_slug = {r["slug"]: r for r in report}
    assert by_slug["ep_a"]["candidati"] == 3
    assert by_slug["ep_a"]["aliniate"] == 1
    assert by_slug["ep_b"]["candidati"] == 1
    assert by_slug["ep_b"]["aliniate"] == 0

    gt_a = read_json(episodes_dir / "ep_a" / "ground_truth.json", GroundTruth)
    gt_b = read_json(episodes_dir / "ep_b" / "ground_truth.json", GroundTruth)
    assert len(gt_a.clips) == 1
    assert gt_a.clips[0].match_score == 100.0
    assert len(gt_b.clips) == 0
