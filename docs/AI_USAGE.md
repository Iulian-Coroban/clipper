# AI Usage — Clipper

Document cerut de regulamentul hackathonului: ce biblioteci/modele am folosit,
ce date, și ce părți din proiect au fost generate sau asistate de AI.

## Biblioteci și modele

| Bibliotecă / model | Rol în proiect | Sursă |
|---|---|---|
| **WhisperX** (`faster-whisper`, model `large-v3`) | Transcriere audio → text, cu timpi | open-source, [github.com/m-bain/whisperX](https://github.com/m-bain/whisperX) |
| **wav2vec2** (model de aliniere pentru română) | Aliniere text-audio, timpi exacți per cuvânt | model pre-trained, via WhisperX |
| **pyannote** (`speaker-diarization`, `segmentation`) | Diarizare — cine vorbește când | open-source, Hugging Face, necesită `HF_TOKEN` |
| **MediaPipe** (Face Detection) | Detectarea feței pentru reîncadrare 9:16 | open-source, Google |
| **Claude** (`claude-haiku-4-5` în dezvoltare, `claude-sonnet-5` pentru comparație finală) | Selecția momentelor din transcript + generarea hook/caption/hashtags | Anthropic, prin SDK-ul `anthropic` |
| **ffmpeg** | Tăiere, crop, subtitrări arse, encodare video | open-source |
| **rapidfuzz** | Potrivire aproximativă de text (alinierea shorts-urilor reale pentru evaluare) | open-source |

## Surse de date

- Videoclipurile procesate: episoade publice „Poligraf” ale lui Selly (podcast/interviu, în română).
- Shorts-urile reale folosite pentru evaluare (`eval/`): clipuri deja postate public din aceleași episoade, folosite ca „ground truth” pentru a măsura cât de bine alege tool-ul momentele (vezi `docs/despre-tool.md`, secțiunea 11).
- Niciun set de date privat sau al unor terți nu este folosit; toate sursele video sunt publice.

## Ce a fost generat sau asistat de AI

- **Codul proiectului**: scris cu asistența **Claude Code** (acest instrument), pe baza cerințelor echipei. Fiecare membru a revizuit și a rulat codul propriu înainte de commit.
- **Selecția momentelor și textele de postare** (`hook`, `caption`, `hashtags`, `reason`): generate de **Claude** (modelul din `CLAUDE_MODEL`), pe baza transcriptului segmentat. Promptul exact e în `backend/app/pipeline/prompts/select.md`.
- **Reîncadrarea video** (MediaPipe) și **transcrierea** (WhisperX) nu folosesc Claude — sunt modele specializate, rulate local.
- **Textele generate de Claude sunt etichetate în interfață** (ex. un indicator vizual pe `ClipCard`/`caption` care arată că hook-ul, descrierea și hashtag-urile au fost propuse de AI), ca utilizatorul să știe ce a scris un om și ce a generat modelul.

## Reproductibilitate (select.py)

Am încercat să fixăm `temperature=0` la toate apelurile, pentru rulări
reproductibile. **Nu e posibil pentru `claude-haiku-5-5`**: SDK-ul `anthropic`
(2.20.0) nu mai are deloc `temperature`/`top_p`/`top_k` în semnătura
`messages.create()`, iar trimiterea lor manuală (`extra_body`) e respinsă de
server cu `400 — Extra inputs are not permitted`. Această generație de
modele Claude nu expune niciun control de sampling prin API. În consecință,
două rulări ale pipeline-ului pe același transcript pot alege clipuri
diferite — am verificat empiric asta (vezi notele din `select.py` și
rularea „v3 de două ori” din istoricul echipei).

## Pe module (de completat de fiecare)

| Modul | Bibliotecă / model | Date folosite | Generat/asistat de AI | Observații |
|---|---|---|---|---|
| `pipeline/segment.py`, `refine.py` | — (logică Python, fără AI) | `transcript.json` / `selection.json` | Cod scris cu Claude Code | Reguli deterministe, fără apel la model |
| `pipeline/select.py` | Claude (`claude-haiku-4-5` / `claude-sonnet-5`) | `segments.json` | Cod scris cu Claude Code; **selecția + textele** generate de Claude | Vezi `selection_stats.json` per job pentru cost/durată |
| `eval/align_shorts.py`, `score.py` | rapidfuzz | shorts-uri reale + transcript | Cod scris cu Claude Code | — |
| `pipeline/ingest.py`, `transcribe.py` | WhisperX, pyannote | `input.mp4` → `audio.wav` | *(TODO — Mădălin)* | |
| `pipeline/reframe.py`, `subtitles.py`, `render.py` | MediaPipe, ffmpeg | `clips.json`, `transcript.json` | *(TODO — Mădălin)* | |
| `api/`, `worker.py`, `db.py`, `models.py`, `main.py` | FastAPI, SQLModel, RQ | `Job`/`Clip` (DB) | *(TODO — Tănase)* | |
| `frontend/` | React, Tailwind | date din API | *(TODO — Tănase)* | Aici se pune eticheta vizuală „generat de AI” pe texte |
