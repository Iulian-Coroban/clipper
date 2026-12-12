"""
Pasul 4: select.

Responsabil: Persoana 2 (selecție).

Citește: data/jobs/{job_id}/segments.json (app.schemas.Segments)
Scrie: data/jobs/{job_id}/selection.json (app.schemas.Selection)
       data/jobs/{job_id}/selection_stats.json (tokeni/cost/durată, per apel + total)

Trimite segmentele la Claude (SDK `anthropic`, settings.claude_model) folosind
promptul din app/pipeline/prompts/select.md, cu few-shot examples din
app/pipeline/prompts/examples.json, pentru a alege cele mai bune momente de
transformat în clipuri verticale.

Episoade sub 25 de minute: un singur apel (2-4 candidați sub 10 minute,
6-8 candidați peste). Episoade mai lungi: bucăți de ~20 min cu 1 min
suprapunere (ultima bucată, dacă ar rămâne sub 5 minute, e lipită de cea
dinainte), fiecare propune 4-6 candidați, urmate de un apel final de
ranking (cu durata și textul fiecărui candidat) care păstrează top
settings.max_clips fără suprapuneri. Dacă rămân sub 5 clipuri valide pe un
episod de peste 10 minute, un apel suplimentar cere momente noi, excluzând
intervalele deja alese.

Format de răspuns: `output_config.format` (schemă JSON), NU tool_choice
forțat — `tool_choice: {"type": "tool"/"any"}` e respins cu 400 ("not
supported for this model") pe claude-sonnet-5-5, deși merge pe
claude-haiku-5-5 (verificat empiric, vezi docs/AI_USAGE.md). Schema cerută
serverului omite `minimum`/`maximum`/`maxItems` (neacceptate de
output_config.format — tot verificat empiric); limitele alea se verifică în
cod, după parsare (_normalize_clip, _validate_clip).

Validare: toate ID-urile de segmente dintr-un clip trebuie să existe și să
fie consecutive, iar durata reală (calculată din start/end-ul segmentelor,
nu din ce raportează modelul) nu trebuie să treacă de SELECT_MAX_S. Dacă
una din astea nu e respectată, se încearcă o singură reîncercare — un mesaj
normal de utilizator (nu tool_result) care cere CORECTAREA clipurilor
invalide (nu eliminarea lor) și retrimiterea doar a celor corectate.
Clipurile din reîncercare sunt deduplicate față de cele deja valide (aceleași
segmente). După reîncercare: clipurile încă invalide pe ID-uri sunt
aruncate; clipurile încă prea lungi sunt **păstrate** (doar se loghează un
warning) — o durată puțin peste limită e mai bună decât un clip pierdut.

Normalizare (vezi _normalize_clip): hashtag-uri duplicate eliminate, score
>1 reinterpretat ca scală 0-10, hook prea lung doar loghează un warning.

Reproductibilitate: API-ul/SDK-ul `anthropic` (2.20.0) NU mai expune deloc
`temperature`/`top_p`/`top_k` pentru claude-haiku-5-5 / claude-sonnet-5-5 —
parametrul a fost eliminat din semnătura SDK-ului, iar serverul respinge
explicit cu 400 ("Extra inputs are not permitted") dacă e trimis prin
extra_body. Nu există niciun control de sampling expus pentru aceste
modele; rulările nu sunt garantat identice între ele (vezi și docs/AI_USAGE.md).

Dacă selection.json există deja și force=False, pasul este sărit.
"""

from __future__ import annotations

import itertools
import json
import logging
import re
import time
from pathlib import Path

import anthropic
from pydantic import BaseModel

from app.config import Settings
from app.schemas import Segment, Segments, SelectedClip, Selection, read_json, write_json

logger = logging.getLogger(__name__)

PROMPT_PATH = Path(__file__).parent / "prompts" / "select.md"
EXAMPLES_PATH = Path(__file__).parent / "prompts" / "examples.json"

CHUNK_THRESHOLD_S = 25 * 60
CHUNK_LEN_S = 20 * 60
CHUNK_OVERLAP_S = 60
LAST_CHUNK_MIN_S = 5 * 60  # ultima bucată sub atât e lipită de cea dinainte

# Numărul de candidați cerut explicit în prompt (vezi _candidate_hint_for_duration).
SHORT_EPISODE_THRESHOLD_S = 10 * 60
CANDIDATES_SHORT_MIN = 2
CANDIDATES_SHORT_MAX = 4
CANDIDATES_MEDIUM_MIN = 6
CANDIDATES_MEDIUM_MAX = 8
CANDIDATES_PER_CHUNK_MIN = 4
CANDIDATES_PER_CHUNK_MAX = 6

RANKING_TEXT_TRUNCATE = 300

# Peste pragul ăsta (durata episodului), dacă rămân sub MIN_CLIPS_LONG_EPISODE
# clipuri valide, se face un apel suplimentar cerând momente noi.
MIN_CLIPS_LONG_EPISODE = 5

SEGMENT_ID_RE = re.compile(r"^S(\d+)$")
HOOK_MAX_WORDS = 8
SELECT_MAX_S = 35.0

_HASHTAG_DIACRITICS = str.maketrans(
    {"ă": "a", "â": "a", "î": "i", "ș": "s", "ş": "s", "ț": "t", "ţ": "t"}
)
_HASHTAG_WHITESPACE_RE = re.compile(r"\s+")

# 4096 nu ajunge pentru claude-haiku-5-5 cu schema JSON structurată (output_config) —
# trunchiere reală (stop_reason=max_tokens), observată empiric pe episoade de 20-35 min
# cu 6-8 candidați; claude-sonnet-5-5 nu a avut nevoie de atât, dar păstrăm aceeași
# valoare pentru ambele modele, ca să nu depindă rezultatul de care model rulează.
SELECT_MAX_TOKENS = 8192

# USD per 1M tokeni (input, output) — pentru raportul de cost din selection_stats.json.
# Singurul loc din proiect unde ținem prețurile: completează aici pe măsură ce
# confirmăm prețul oficial pentru fiecare model, de pe pagina Anthropic
# (https://platform.claude.com/docs/en/pricing). NU inventa un preț — pentru
# un model absent din acest tabel, costul rămâne None (logăm doar tokenii).
PRICING_PER_MTOK: dict[str, tuple[float, float]] = {
    "claude-opus-5": (5.0, 25.0),
    "claude-sonnet-5": (2.0, 10.0),
    "claude-haiku-4-5": (1.0, 5.0),
    # claude-haiku-5-5 / claude-sonnet-5-5 / claude-opus-5-5: preț neconfirmat încă.
}

# Schema cerută serverului prin output_config.format — NU input_schema de tool.
# additionalProperties: false + toate câmpurile în required (cerut de
# output_config.format); fără minimum/maximum/maxItems (respinse de server cu
# 400 — verificate empiric, vezi docstring-ul modulului). Limitele alea se
# verifică în cod, în _normalize_clip / _validate_clip.
CLIPS_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "clips": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "segments": {"type": "array", "items": {"type": "string"}},
                    "hook": {"type": "string"},
                    "caption": {"type": "string"},
                    "hashtags": {"type": "array", "items": {"type": "string"}},
                    "reason": {"type": "string"},
                    "score": {"type": "number"},
                    "estimated_duration_s": {
                        "type": "number",
                        "description": "Suma duratelor segmentelor alese, în secunde — calculeaz-o din timpii din paranteze.",
                    },
                },
                "required": [
                    "segments",
                    "hook",
                    "caption",
                    "hashtags",
                    "reason",
                    "score",
                    "estimated_duration_s",
                ],
                "additionalProperties": False,
            },
        }
    },
    "required": ["clips"],
    "additionalProperties": False,
}


class SelectError(RuntimeError):
    """Răspunsul Claude nu poate fi folosit (refuz, trunchiere, fără text, JSON invalid)."""


class CallStat(BaseModel):
    model: str
    input_tokens: int
    output_tokens: int
    duration_s: float


class SelectionStats(BaseModel):
    calls: list[CallStat]
    total_input_tokens: int
    total_output_tokens: int
    total_duration_s: float
    estimated_cost_usd: float | None = None


def run(job_dir: Path, settings: Settings, force: bool = False) -> None:
    out_path = job_dir / "selection.json"
    if out_path.exists() and not force:
        return

    segments = read_json(job_dir / "segments.json", Segments).segments
    segment_by_id = {s.id: s for s in segments}

    client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
    calls: list[CallStat] = []

    chunks = _make_chunks(segments)
    if len(chunks) <= 1:
        total_duration = segments[-1].end - segments[0].start if segments else 0.0
        clips = _select_from_chunk(
            client,
            settings,
            segments,
            segment_by_id,
            calls,
            candidate_hint=_candidate_hint_for_duration(total_duration),
        )
    else:
        candidates: list[SelectedClip] = []
        for chunk in chunks:
            candidates.extend(
                _select_from_chunk(
                    client,
                    settings,
                    chunk,
                    segment_by_id,
                    calls,
                    candidate_hint=_chunk_candidate_hint(),
                )
            )
        clips = _rank_candidates(client, settings, candidates, segment_by_id, calls)

    clips = _top_up_if_needed(client, settings, segments, segment_by_id, clips, calls)
    clips = sorted(clips, key=lambda c: c.score, reverse=True)[: settings.max_clips]
    write_json(out_path, Selection(clips=clips))
    _write_stats(job_dir, calls)


def _candidate_hint_for_duration(duration_s: float) -> str:
    if duration_s < SHORT_EPISODE_THRESHOLD_S:
        lo, hi = CANDIDATES_SHORT_MIN, CANDIDATES_SHORT_MAX
    else:
        lo, hi = CANDIDATES_MEDIUM_MIN, CANDIDATES_MEDIUM_MAX
    return f"Propune între {lo} și {hi} candidați, ordonați de la cel mai bun la cel mai slab."


def _chunk_candidate_hint() -> str:
    return (
        f"Propune între {CANDIDATES_PER_CHUNK_MIN} și {CANDIDATES_PER_CHUNK_MAX} candidați "
        "din acest fragment, ordonați de la cel mai bun la cel mai slab."
    )


def _make_chunks(
    segments: list[Segment], chunk_s: float = CHUNK_LEN_S, overlap_s: float = CHUNK_OVERLAP_S
) -> list[list[Segment]]:
    if not segments:
        return []

    total_duration = segments[-1].end - segments[0].start
    if total_duration <= CHUNK_THRESHOLD_S:
        return [segments]

    step = chunk_s - overlap_s
    end_of_transcript = segments[-1].end
    chunks: list[list[Segment]] = []
    window_start = segments[0].start
    while window_start < end_of_transcript:
        window_end = window_start + chunk_s
        chunk = [s for s in segments if window_start <= s.start < window_end]
        if chunk:
            chunks.append(chunk)
        window_start += step

    if len(chunks) >= 2:
        last_duration = chunks[-1][-1].end - chunks[-1][0].start
        if last_duration < LAST_CHUNK_MIN_S:
            merged = chunks[-2] + chunks[-1]
            seen: set[str] = set()
            deduped: list[Segment] = []
            for s in merged:
                if s.id not in seen:
                    seen.add(s.id)
                    deduped.append(s)
            chunks[-2] = deduped
            chunks.pop()

    return chunks


def _select_from_chunk(
    client: anthropic.Anthropic,
    settings: Settings,
    chunk: list[Segment],
    segment_by_id: dict[str, Segment],
    calls: list[CallStat],
    candidate_hint: str | None,
) -> list[SelectedClip]:
    prompt = _build_prompt(chunk)
    if candidate_hint:
        prompt = f"{prompt}\n\n{candidate_hint}"

    messages = [{"role": "user", "content": prompt}]
    response = _call_claude(client, settings.claude_model, messages, calls)
    raw_clips = [_normalize_clip(c) for c in _parse_clips_response(response)]
    valid_clips, invalid_clips = _split_valid_invalid(raw_clips, segment_by_id)

    if invalid_clips:
        messages.append({"role": "assistant", "content": response.content})
        messages.append({"role": "user", "content": _format_retry_message(invalid_clips)})
        retry_response = _call_claude(client, settings.claude_model, messages, calls)
        retry_raw_clips = [_normalize_clip(c) for c in _parse_clips_response(retry_response)]
        retry_valid, retry_still_invalid = _split_valid_invalid(retry_raw_clips, segment_by_id)
        valid_clips = _dedupe_by_segments(valid_clips + retry_valid)
        valid_clips = valid_clips + _keep_duration_only_failures(retry_still_invalid)

    return [SelectedClip.model_validate(c) for c in valid_clips]


def _rank_candidates(
    client: anthropic.Anthropic,
    settings: Settings,
    candidates: list[SelectedClip],
    segment_by_id: dict[str, Segment],
    calls: list[CallStat],
) -> list[SelectedClip]:
    if not candidates:
        return []

    prompt = _build_ranking_prompt(candidates, settings.max_clips, segment_by_id)
    messages = [{"role": "user", "content": prompt}]
    response = _call_claude(client, settings.claude_model, messages, calls)
    raw_clips = [_normalize_clip(c) for c in _parse_clips_response(response)]
    valid_clips, invalid_clips = _split_valid_invalid(raw_clips, segment_by_id)
    valid_clips = valid_clips + _keep_duration_only_failures(invalid_clips)
    return [SelectedClip.model_validate(c) for c in valid_clips]


def _top_up_if_needed(
    client: anthropic.Anthropic,
    settings: Settings,
    segments: list[Segment],
    segment_by_id: dict[str, Segment],
    clips: list[SelectedClip],
    calls: list[CallStat],
) -> list[SelectedClip]:
    """Un apel suplimentar, dacă episodul e lung și au rămas prea puține clipuri valide."""
    if not segments:
        return clips
    total_duration = segments[-1].end - segments[0].start
    if total_duration <= SHORT_EPISODE_THRESHOLD_S or len(clips) >= MIN_CLIPS_LONG_EPISODE:
        return clips

    needed = MIN_CLIPS_LONG_EPISODE - len(clips)
    excluded_lines = "\n".join(
        f"- segments={c.segments} ({_clip_duration(c.segments, segment_by_id):.0f}s): {c.hook!r}"
        for c in clips
    )
    prompt = _build_prompt(segments)
    prompt += (
        f"\n\nAi ales deja {len(clips)} clipuri din acest episod, dar e nevoie de cel puțin "
        f"{MIN_CLIPS_LONG_EPISODE}. Propune încă {needed}-{needed + 2} candidați NOI, din "
        "momente diferite de cele deja alese — NU relua niciunul din intervalele de mai jos:\n"
        f"{excluded_lines}"
    )
    messages = [{"role": "user", "content": prompt}]
    response = _call_claude(client, settings.claude_model, messages, calls)
    raw_clips = [_normalize_clip(c) for c in _parse_clips_response(response)]
    valid_clips, invalid_clips = _split_valid_invalid(raw_clips, segment_by_id)
    valid_clips = valid_clips + _keep_duration_only_failures(invalid_clips)
    new_clips = [SelectedClip.model_validate(c) for c in valid_clips]

    existing_segment_sets = {tuple(c.segments) for c in clips}
    new_clips = [c for c in new_clips if tuple(c.segments) not in existing_segment_sets]
    return clips + new_clips


def _dedupe_by_segments(clips: list[dict]) -> list[dict]:
    seen: set[tuple] = set()
    out: list[dict] = []
    for clip in clips:
        key = tuple(clip.get("segments") or [])
        if key not in seen:
            seen.add(key)
            out.append(clip)
    return out


def _keep_duration_only_failures(invalid_clips: list[tuple[dict, str, bool]]) -> list[dict]:
    """Clipurile încă invalide doar din cauza duratei sunt păstrate (cu warning),
    nu aruncate — un clip puțin peste limită e mai util decât niciun clip."""
    kept: list[dict] = []
    for clip, error, duration_issue in invalid_clips:
        if duration_issue:
            logger.warning("clip păstrat peste SELECT_MAX_S după reîncercare: %s", error)
            kept.append(clip)
    return kept


def _build_prompt(chunk: list[Segment]) -> str:
    template = PROMPT_PATH.read_text(encoding="utf-8")
    examples = json.loads(EXAMPLES_PATH.read_text(encoding="utf-8"))
    segments_text = _format_segments(chunk)
    examples_text = _format_examples(examples)
    return template.replace("{{SEGMENTS}}", segments_text).replace(
        "{{FEW_SHOT_EXAMPLES}}", examples_text
    )


def _build_ranking_prompt(
    candidates: list[SelectedClip], max_clips: int, segment_by_id: dict[str, Segment]
) -> str:
    lines = [
        f"Ai {len(candidates)} clipuri candidate, alese din bucăți diferite ale aceluiași episod.",
        f"Alege cel mult {max_clips}, fără suprapuneri de segmente, pe cele mai bune dintre ele.",
        (
            "Scala scorului: 0,8-1 = moment excelent, pe care l-ai posta sigur; 0,5-0,7 = bun; "
            "sub 0,5 = slab. Sortează selecția finală descrescător după scor."
        ),
        (
            "Răspunde cu același format JSON (cheia clips), cu exact aceleași câmpuri pentru "
            "clipurile alese."
        ),
        "",
    ]
    for i, c in enumerate(candidates, 1):
        duration = _clip_duration(c.segments, segment_by_id)
        text = " ".join(segment_by_id[sid].text for sid in c.segments if sid in segment_by_id)
        if len(text) > RANKING_TEXT_TRUNCATE:
            text = text[:RANKING_TEXT_TRUNCATE] + "…"
        lines.append(
            f"{i}. durata={duration:.0f}s segments={c.segments} hook={c.hook!r} "
            f"caption={c.caption!r} hashtags={c.hashtags} score={c.score} reason={c.reason!r} "
            f"text={text!r}"
        )
    return "\n".join(lines)


def _format_segments(segments: list[Segment]) -> str:
    lines = [
        f"[{s.id}] ({_fmt_time(s.start)}–{_fmt_time(s.end)}, {s.end - s.start:.0f}s) "
        f"{s.speaker or 'SPK_?'}: {s.text}"
        for s in segments
    ]
    return "\n".join(lines)


def _fmt_time(seconds: float) -> str:
    minutes, secs = divmod(int(seconds), 60)
    return f"{minutes:02d}:{secs:02d}"


def _format_examples(examples: list[dict]) -> str:
    if not examples:
        return "(niciun exemplu disponibil încă)"
    return "\n\n".join(json.dumps(ex, ensure_ascii=False, indent=2) for ex in examples)


def _call_claude(
    client: anthropic.Anthropic, model: str, messages: list[dict], calls: list[CallStat]
):
    started = time.monotonic()
    try:
        response = client.messages.create(
            model=model,
            max_tokens=SELECT_MAX_TOKENS,
            output_config={"format": {"type": "json_schema", "schema": CLIPS_SCHEMA}},
            messages=messages,
        )
    except anthropic.APIStatusError:
        logger.exception("Apel Claude eșuat (model=%s)", model)
        raise
    duration_s = round(time.monotonic() - started, 3)

    stat = CallStat(
        model=response.model,
        input_tokens=response.usage.input_tokens,
        output_tokens=response.usage.output_tokens,
        duration_s=duration_s,
    )
    calls.append(stat)
    logger.info(
        "Claude call: model=%s input_tokens=%d output_tokens=%d duration_s=%.2f stop_reason=%s",
        stat.model,
        stat.input_tokens,
        stat.output_tokens,
        stat.duration_s,
        response.stop_reason,
    )
    return response


def _parse_clips_response(response) -> list[dict]:
    """Verifică stop_reason și extrage lista 'clips' din JSON-ul răspunsului.

    Ridică SelectError la refuz sau trunchiere — un eșec clar e mai bun decât
    să încercăm să parsăm un JSON incomplet. Ignoră intrările din 'clips' care
    nu sunt obiecte — modelul poate răspunde ocazional cu un element malformat
    (ex. un string în loc de obiect) chiar și cu schema cerută prin output_config.
    """
    if response.stop_reason == "refusal":
        detail = getattr(response, "stop_details", None)
        raise SelectError(f"Claude a refuzat cererea (stop_reason=refusal): {detail}")
    if response.stop_reason == "max_tokens":
        raise SelectError(
            "Răspunsul Claude a fost trunchiat (stop_reason=max_tokens) — "
            "crește max_tokens sau trimite mai puține segmente deodată."
        )

    text = next((b.text for b in response.content if b.type == "text"), None)
    if text is None:
        raise SelectError(f"Răspunsul Claude nu conține text (stop_reason={response.stop_reason})")

    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise SelectError(f"JSON invalid în răspunsul Claude: {e}") from e

    clips = data.get("clips", []) if isinstance(data, dict) else []
    skipped = sum(1 for c in clips if not isinstance(c, dict))
    if skipped:
        logger.warning("ignorate %d intrări 'clips' care nu sunt obiecte", skipped)
    return [c for c in clips if isinstance(c, dict)]


def _normalize_hashtag(tag: str) -> str:
    """lowercase, fără diacritice, fără spații; `#` păstrat/adăugat la final.

    Un tag care devine gol după normalizare (ex. doar spații) e aruncat —
    apelantul filtrează șirurile goale din rezultat.
    """
    body = tag.strip().lstrip("#")
    body = body.lower().translate(_HASHTAG_DIACRITICS)
    body = _HASHTAG_WHITESPACE_RE.sub("", body)
    return f"#{body}" if body else ""


def _normalize_clip(clip: dict) -> dict:
    """Corectează abateri minore de format fără să arunce clipul.

    - hashtag-uri: lowercase, fără diacritice, fără spații, fără dubluri (pe
      forma normalizată) -- ordinea păstrată. Dacă modelul trimite sub 4,
      păstrăm ce a trimis (nu inventăm altele, ca să completăm).
    - score > 1 -> presupunem scală 0-10 (cum a răspuns modelul la testare) și împărțim la 10
    - hook cu peste HOOK_MAX_WORDS cuvinte -> doar logăm un warning, nu tăiem textul
    """
    clip = dict(clip)

    hashtags = clip.get("hashtags") or []
    seen: set[str] = set()
    deduped: list[str] = []
    for tag in hashtags:
        normalized = _normalize_hashtag(tag)
        if normalized and normalized not in seen:
            seen.add(normalized)
            deduped.append(normalized)
    clip["hashtags"] = deduped

    score = clip.get("score")
    if isinstance(score, (int, float)) and score > 1:
        clip["score"] = score / 10

    hook = clip.get("hook") or ""
    if len(hook.split()) > HOOK_MAX_WORDS:
        logger.warning("hook cu peste %d cuvinte: %r", HOOK_MAX_WORDS, hook)

    return clip


def _split_valid_invalid(
    raw_clips: list[dict], segment_by_id: dict[str, Segment]
) -> tuple[list[dict], list[tuple[dict, str, bool]]]:
    valid: list[dict] = []
    invalid: list[tuple[dict, str, bool]] = []
    for clip in raw_clips:
        error, duration_issue = _validate_clip(clip, segment_by_id)
        if error is None:
            valid.append(clip)
        else:
            invalid.append((clip, error, duration_issue))
    return valid, invalid


def _validate_clip(clip: dict, segment_by_id: dict[str, Segment]) -> tuple[str | None, bool]:
    """Returnează (eroare, e_doar_problema_de_durată). eroare=None -> clip valid."""
    segment_ids = clip.get("segments", [])
    if not segment_ids:
        return "clipul nu are segmente", False

    unknown = [sid for sid in segment_ids if sid not in segment_by_id]
    if unknown:
        return f"ID-uri necunoscute: {', '.join(unknown)}", False

    if not _is_consecutive(segment_ids):
        return f"ID-uri neconsecutive: {', '.join(segment_ids)}", False

    duration = _clip_duration(segment_ids, segment_by_id)
    if duration > SELECT_MAX_S:
        message = (
            f"are {duration:.0f}s; alege mai puține segmente consecutive, astfel încât să "
            f"rămână doar întrebarea, răspunsul și reacția, sub {SELECT_MAX_S:.0f}s."
        )
        return message, True

    return None, False


def _clip_duration(segment_ids: list[str], segment_by_id: dict[str, Segment]) -> float:
    first = segment_by_id[segment_ids[0]]
    last = segment_by_id[segment_ids[-1]]
    return last.end - first.start


def _is_consecutive(segment_ids: list[str]) -> bool:
    numbers = []
    for sid in segment_ids:
        match = SEGMENT_ID_RE.match(sid)
        if match is None:
            return False
        numbers.append(int(match.group(1)))
    return all(b - a == 1 for a, b in itertools.pairwise(numbers))


def _format_retry_message(invalid_clips: list[tuple[dict, str, bool]]) -> str:
    lines = [
        (
            "Următoarele clipuri au erori. CORECTEAZĂ-le (nu le elimina) și retrimite DOAR "
            "clipurile corectate, în același format JSON (cheia clips):"
        ),
    ]
    for clip, error, _duration_issue in invalid_clips:
        lines.append(f"- segments={clip.get('segments')}: {error}")
    return "\n".join(lines)


def _write_stats(job_dir: Path, calls: list[CallStat]) -> None:
    total_input = sum(c.input_tokens for c in calls)
    total_output = sum(c.output_tokens for c in calls)
    total_duration = round(sum(c.duration_s for c in calls), 3)
    stats = SelectionStats(
        calls=calls,
        total_input_tokens=total_input,
        total_output_tokens=total_output,
        total_duration_s=total_duration,
        estimated_cost_usd=_estimate_cost(calls),
    )
    (job_dir / "selection_stats.json").write_text(
        json.dumps(stats.model_dump(), ensure_ascii=False, indent=2), encoding="utf-8"
    )
    logger.info(
        "Total select.py: %d apeluri, %d tokeni input, %d tokeni output, %.2fs, cost estimat $%s",
        len(calls),
        total_input,
        total_output,
        total_duration,
        stats.estimated_cost_usd,
    )


def _estimate_cost(calls: list[CallStat]) -> float | None:
    total = 0.0
    for c in calls:
        pricing = _pricing_for_model(c.model)
        if pricing is None:
            return None
        input_rate, output_rate = pricing
        total += c.input_tokens / 1_000_000 * input_rate + c.output_tokens / 1_000_000 * output_rate
    return round(total, 6)


def _pricing_for_model(model: str) -> tuple[float, float] | None:
    # Claude răspunde cu id-ul datat al snapshot-ului (ex. "claude-haiku-4-5-20251001"),
    # nu cu alias-ul cerut — potrivim pe prefix, nu exact.
    for alias, rates in PRICING_PER_MTOK.items():
        if model == alias or model.startswith(f"{alias}-"):
            return rates
    return None
