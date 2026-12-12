"""
Pasul 7: subtitles.

Responsabil: Persoana 1 (video).

Citește: data/jobs/{job_id}/transcript.json (app.schemas.Transcript)
         data/jobs/{job_id}/clips.json (app.schemas.Clips)
Scrie: data/jobs/{job_id}/subs/{clip_id}.ass, câte unul per clip

Generează fișiere de subtitrare .ass (stilizate, pentru a fi "arse" cu
ffmpeg peste video), decupând cuvintele din transcript.json care se
încadrează în intervalul [start, end] al fiecărui clip și convertind
timestamp-urile relativ la începutul clipului.

Stil: 2–4 cuvinte pe linie, MAJUSCULE, Montserrat bold cu contur gros, în
treimea de jos; cuvântul spus în acel moment e colorat diferit (karaoke),
iar fiecare vorbitor are culoarea lui de bază.

Dacă subs/{clip_id}.ass există deja pentru un clip și force=False,
clipul respectiv este sărit.
"""

from __future__ import annotations

import logging
from pathlib import Path

from app.config import Settings
from app.schemas import Clips, Transcript, Word, read_json

log = logging.getLogger(__name__)

PLAY_RES_X = 1080
PLAY_RES_Y = 1920
FONT_NAME = "Montserrat"
FONT_SIZE = 90
OUTLINE = 6
MARGIN_V = 420  # urcă textul în treimea de jos, peste UI-ul TikTok

MIN_WORDS = 2
MAX_WORDS = 4
MAX_GAP_S = 0.4

# Culorile sunt scrise aici în RGB (cum le gândim) și convertite în BGR pentru ASS.
HIGHLIGHT_RGB = "FFFF00"  # galben — cuvântul curent
SPEAKER_RGB = ["FFFFFF", "7FDBFF"]  # alb, albastru deschis — în ordinea apariției vorbitorilor

SENTENCE_END = ".?!…"
CLAUSE_END = ",;:"
_TRAILING = "\"'»”)]"


# ---------------------------------------------------------------- culori / timp


def _bgr(rgb: str) -> str:
    rgb = rgb.lstrip("#").upper()
    if len(rgb) != 6:
        raise ValueError(f"Culoare RGB invalidă: {rgb!r}")
    return rgb[4:6] + rgb[2:4] + rgb[0:2]


def ass_color(rgb: str) -> str:
    """Culoare pentru override inline: RGB "FFFF00" -> "&H00FFFF&"."""
    return f"&H{_bgr(rgb)}&"


def ass_style_color(rgb: str, alpha: int = 0) -> str:
    """Culoare pentru linia Style: RGB + alpha -> "&HAABBGGRR"."""
    return f"&H{alpha:02X}{_bgr(rgb)}"


def format_time(t: float) -> str:
    """Secunde -> timp ASS "H:MM:SS.cc"."""
    cs = max(0, round(t * 100))
    h, rem = divmod(cs, 360_000)
    m, rem = divmod(rem, 6_000)
    s, cs = divmod(rem, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def escape_text(text: str) -> str:
    """Neutralizează caracterele cu sens special în ASS ({, }, \\)."""
    return text.replace("\\", "/").replace("{", "(").replace("}", ")")


# ---------------------------------------------------------------- cuvinte / linii


def clip_words(words: list[Word], start: float, end: float) -> list[Word]:
    """Cuvintele care se suprapun cu [start, end], cu timpi relativi la `start`."""
    out: list[Word] = []
    for w in words:
        if not w.w.strip() or w.end <= start or w.start >= end:
            continue
        out.append(
            w.model_copy(
                update={
                    "start": max(w.start, start) - start,
                    "end": min(w.end, end) - start,
                }
            )
        )
    return out


def _ends_with(word: str, chars: str) -> bool:
    stripped = word.rstrip(_TRAILING)
    return bool(stripped) and stripped[-1] in chars


def group_lines(
    words: list[Word],
    min_words: int = MIN_WORDS,
    max_words: int = MAX_WORDS,
    max_gap: float = MAX_GAP_S,
) -> list[list[Word]]:
    """
    Grupează cuvintele în linii de `min_words`–`max_words`.

    O linie se rupe la: pauză > `max_gap`, schimbare de vorbitor, final de
    propoziție (. ? ! …), virgulă/punct și virgulă (dacă linia are deja
    `min_words`), sau la `max_words`. Rupturile forțate doar de `max_words`
    sunt reechilibrate ca să nu rămână un cuvânt singur (4+1 -> 3+2).
    """
    lines: list[list[Word]] = []
    split_by_max: list[bool] = []  # pentru fiecare linie: s-a rupt doar din cauza max_words?
    cur: list[Word] = []

    for w in words:
        if cur:
            prev = cur[-1]
            natural = (
                w.start - prev.end > max_gap
                or w.speaker != prev.speaker
                or _ends_with(prev.w, SENTENCE_END)
                or (_ends_with(prev.w, CLAUSE_END) and len(cur) >= min_words)
            )
            if natural or len(cur) >= max_words:
                lines.append(cur)
                split_by_max.append(not natural)
                cur = []
        cur.append(w)
    if cur:
        lines.append(cur)
        split_by_max.append(False)

    for i in range(len(lines) - 1):
        if split_by_max[i] and len(lines[i + 1]) < min_words and len(lines[i]) > min_words:
            lines[i + 1].insert(0, lines[i].pop())

    return lines


# ---------------------------------------------------------------- ASS


def speaker_colors(words: list[Word]) -> dict[str | None, str]:
    """Vorbitor -> culoare RGB, în ordinea primei apariții (consecvent între clipuri)."""
    colors: dict[str | None, str] = {}
    for w in words:
        if w.speaker not in colors:
            colors[w.speaker] = SPEAKER_RGB[len(colors) % len(SPEAKER_RGB)]
    return colors


def header() -> str:
    white = ass_style_color("FFFFFF")
    black = ass_style_color("000000")
    shadow = ass_style_color("000000", alpha=0x80)
    return (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        f"PlayResX: {PLAY_RES_X}\n"
        f"PlayResY: {PLAY_RES_Y}\n"
        "WrapStyle: 0\n"
        "ScaledBorderAndShadow: yes\n"
        "\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
        "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
        "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Default,{FONT_NAME},{FONT_SIZE},{white},{white},{black},{shadow},"
        f"-1,0,0,0,100,100,0,0,1,{OUTLINE},0,2,60,60,{MARGIN_V},1\n"
        "\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )


def line_dialogues(line: list[Word], base_rgb: str) -> list[str]:
    """
    Câte un Dialogue per cuvânt: toată linia e afișată, cuvântul curent e colorat.
    Fiecare cuvânt ține până la începutul următorului, ca linia să nu clipească.
    """
    base = ass_color(base_rgb)
    hl = ass_color(HIGHLIGHT_RGB)
    texts = [escape_text(w.w.upper()) for w in line]

    out: list[str] = []
    for i, w in enumerate(line):
        start = w.start
        end = line[i + 1].start if i + 1 < len(line) else w.end
        parts = [
            f"{{\\c{hl}}}{t}{{\\c{base}}}" if j == i else t for j, t in enumerate(texts)
        ]
        text = f"{{\\c{base}}}" + " ".join(parts)
        out.append(f"Dialogue: 0,{format_time(start)},{format_time(end)},Default,,0,0,0,,{text}")
    return out


def build_ass(words: list[Word], colors: dict[str | None, str]) -> str:
    """Fișierul .ass complet pentru cuvintele unui clip (cu timpi deja relativi)."""
    events: list[str] = []
    for line in group_lines(words):
        base = colors.get(line[0].speaker, SPEAKER_RGB[0])
        events.extend(line_dialogues(line, base))
    return header() + "".join(e + "\n" for e in events)


def run(job_dir: Path, settings: Settings, force: bool = False) -> None:
    clips = read_json(job_dir / "clips.json", Clips)
    subs_dir = job_dir / "subs"

    pending = [c for c in clips.clips if force or not (subs_dir / f"{c.id}.ass").exists()]
    if not pending:
        log.info("subtitles: toate cele %d fișiere .ass există, sar pasul", len(clips.clips))
        return

    transcript = read_json(job_dir / "transcript.json", Transcript)
    colors = speaker_colors(transcript.words)
    subs_dir.mkdir(parents=True, exist_ok=True)

    for clip in pending:
        words = clip_words(transcript.words, clip.start, clip.end)
        if not words:
            log.warning("subtitles: clipul %s nu are niciun cuvânt în interval", clip.id)
        out = subs_dir / f"{clip.id}.ass"
        out.write_text(build_ass(words, colors), encoding="utf-8")
        log.info("subtitles: %s (%d cuvinte)", out, len(words))
