# AI Usage — Clipper

Document cerut de regulamentul hackathonului: ce biblioteci și modele am
folosit, ce date, și ce părți din proiect au fost generate sau asistate de AI.

## Biblioteci și modele

| Bibliotecă / model | Rol în proiect | Sursă |
|---|---|---|
| **WhisperX** (`faster-whisper`, model `large-v3`) | Transcriere audio → text, cu timpi | open-source, [github.com/m-bain/whisperX](https://github.com/m-bain/whisperX) |
| **wav2vec2** (model de aliniere pentru română) | Timpi exacți pentru fiecare cuvânt | model pre-antrenat, prin WhisperX |
| **YuNet** (OpenCV `FaceDetectorYN`) | Detectarea feței pentru reîncadrarea 9:16 | open-source, OpenCV |
| **Claude** (`claude-haiku-5-5`, implicit) | Selecția momentelor din transcript + hook, descriere, hashtag-uri, motivul alegerii | Anthropic, prin SDK-ul `anthropic` |
| **ffmpeg** | Tăiere, crop, subtitrări arse, encodare video | open-source |
| **rapidfuzz** | Potrivire aproximativă de text (alinierea shorts-urilor reale, pentru evaluare) | open-source |

Diarizarea (pyannote) a fost planificată, dar **nu** e folosită în versiunea
finală. MediaPipe a fost înlocuit cu YuNet.

## Surse de date

- Videoclipurile procesate: episoade publice „Poligraf” de pe canalul lui Selly (în română).
- Shorts-urile reale folosite la evaluare (`eval/`): clipuri postate public din aceleași episoade, folosite ca „ground truth” pentru a măsura cât de bine alege tool-ul momentele.
- Nu folosim date private sau ale unor terți; toate sursele video sunt publice și sunt folosite doar în cadrul evenimentului.

## Ce a fost generat sau asistat de AI

- **Codul proiectului:** scris cu asistența **Claude Code**, pe baza cerințelor echipei. Fiecare schimbare a intrat printr-un pull request, cu teste (313 teste la final), revizuit de membrul echipei responsabil de modul.
- **Selecția momentelor și textele de postare** (`hook`, `caption`, `hashtags`, `reason`): generate de **Claude** (modelul din `CLAUDE_MODEL`), pe baza transcriptului segmentat. Promptul exact e în `backend/app/pipeline/prompts/select.md`.
- **Transcrierea** (WhisperX) și **reîncadrarea** (YuNet) nu folosesc Claude: sunt modele specializate, rulate local.
- **Textele generate de AI sunt etichetate în interfață** cu „Generat cu AI”, ca utilizatorul să știe ce a propus modelul.
- **Prezentarea și documentația** au fost redactate cu ajutorul Claude și verificate de echipă.

## Cost și reproductibilitate

- Un episod de 22 de minute a folosit ~22.000 de tokeni (15.760 input, 6.699 output), adică **sub 1 cent**. Valorile reale ale fiecărui job sunt în `selection_stats.json`.
- Modelele Claude din această generație nu acceptă `temperature`/`top_p`/`top_k` (serverul răspunde `400 — Extra inputs are not permitted`). Două rulări pe același transcript pot alege clipuri ușor diferite; de aceea evaluăm pe 13 episoade și comparăm cu un reper aleator.

## Pe module

| Modul | Bibliotecă / model | Date folosite | Generat/asistat de AI | Observații |
|---|---|---|---|---|
| `pipeline/segment.py`, `refine.py` | — (logică Python) | `transcript.json` / `selection.json` | Cod scris cu Claude Code | Reguli deterministe, fără apel la model |
| `pipeline/select.py` | Claude (`claude-haiku-5-5`) | `segments.json` | Cod scris cu Claude Code; **selecția + textele** generate de Claude | Ieșire JSON cu schemă; cost/durată în `selection_stats.json` |
| `eval/` | rapidfuzz | shorts-uri reale + transcript | Cod scris cu Claude Code | Comparat cu un reper aleator (200 de rulări) |
| `pipeline/ingest.py`, `proxy.py`, `transcribe.py` | WhisperX, wav2vec2, ffmpeg | `input.mp4` → `audio.wav`, `transcript.json` | Cod scris cu Claude Code | Rulează local, pe GPU sau CPU |
| `pipeline/reframe.py`, `subtitles.py`, `render.py` | YuNet (OpenCV), ffmpeg | `clips.json`, `transcript.json` | Cod scris cu Claude Code | Rulează local |
| `api/`, `worker.py`, `db.py`, `models.py`, `main.py` | FastAPI, SQLModel, Redis + RQ | `Job` / `Clip` (DB) | Cod scris cu Claude Code | — |
| `frontend/` | React, TypeScript, Vite, Tailwind | date din API | Cod scris cu Claude Code | Eticheta „Generat cu AI” pe texte |
