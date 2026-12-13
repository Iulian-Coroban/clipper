# Clipper

**Din episoade lungi, în shorts gata de postat.**

Clipper primește un episod lung cu voce (podcast, interviu, emisiune) și
găsește singur cele mai bune momente. Le taie, le pune în format vertical
9:16 pentru TikTok, Reels și Shorts, adaugă subtitrări și propune textul de
postare. Pentru fiecare clip spune și **de ce** l-a ales, ca editorul să
decidă în câteva secunde.

Proiect realizat la **HackStage 2026**, provocarea *Content & producție*
(Selly / Global Records), de Iulian, Mădălin și Alex. Testat pe episoadele
**Poligraf** de pe canalul lui Selly.

📄 **[Prezentarea proiectului (PDF)](docs/Prezentare-Clipper.pdf)**

Link prezentare: https://drive.google.com/file/d/11UxGeuymA7iOAV4JXJf01D38GWSZ_Unl/view?usp=sharing

![Rezultatele pe un episod real](docs/img/rezultate.png)

---

## Problema

Shorts-urile aduc publicul, dar costă timp de editor. Un episod Poligraf de
20–40 de minute ascunde multe momente bune, iar echipa canalului publică în
medie **~5 shorts per episod** (62 de shorts din 13 episoade analizate).
Ca să le găsească, editorul trebuie să vadă tot episodul, apoi să taie, să
reîncadreze, să pună subtitrări și să scrie descrieri. Cea mai mare parte e
muncă repetitivă, nu creativă.

## Ce face Clipper

Încarci un episod și primești:

- **până la 8 clipuri verticale** 1080×1920, ordonate după cât de bune sunt;
- **fața vorbitorului urmărită în cadru**, fără ca imaginea să „sară”;
- **subtitrări animate** în stil TikTok, cu diacritice;
- **hook, descriere și hashtag-uri** pentru postare;
- **motivul alegerii** pentru fiecare clip;
- un **editor** în care ajustezi începutul, sfârșitul și textele.

Textele scrise de AI sunt etichetate în aplicație cu „Generat cu AI”.

<p>
  <img src="docs/img/clip.png" height="320" alt="Un clip final 9:16">
  &nbsp;
  <img src="docs/img/editor.png" height="320" alt="Editorul de clipuri">
</p>

## Cum funcționează, pe scurt

| Etapă | Ce se întâmplă |
|---|---|
| **1. Înțelegere** | Episodul e transcris în română, cu momentul exact al fiecărui cuvânt. |
| **2. Decizie** | Un model AI (Claude) citește transcriptul și alege replicile care fac un short bun: întrebare, răspuns, reacție. Scrie și hook-ul, descrierea și motivul. |
| **3. Producție** | Clipul e tăiat, reîncadrat pe fața vorbitorului, primește subtitrări și e exportat în 9:16. |

Modelul **nu inventează timpi**: alege replici numerotate din transcript, iar
începutul și sfârșitul exact le calculăm noi din timpii cuvintelor.

## Funcționează? Am măsurat

Am comparat propunerile lui Clipper cu **shorts-urile publicate efectiv** de
echipa canalului: 13 episoade Poligraf, 62 de shorts reale. Același test l-am
rulat și pe o **alegere aleatorie** (200 de rulări), ca reper.

| | Clipper | Alegere aleatorie |
|---|---|---|
| Precizie (din 8 propuneri, câte sunt shorts reale) | **8,1%** | 4,7% (90% din rulări între 1,9% și 7,7%) |
| Cât de exact tăiem, când găsim momentul (IoU) | **0,75** | 0,51 (între 0,39 și 0,64) |
| Episoade în care am găsit cel puțin un short real | **6 / 13** | ~4 / 13 |

Pe scurt: Clipper nimerește de **1,7× mai multe** shorts reale decât
întâmplarea și, când le găsește, taie aproape exact unde a tăiat editorul.
Exemplu: la episodul Alex Botea vs. Sorinel Puștiu, Clipper a ales
16:30–16:51, **exact** momentul publicat de canal.

Cifrele sunt o limită inferioară: canalul publică doar câteva din momentele
bune ale unui episod, deci multe propuneri „ratate” sunt doar nepublicate.

## Cât costă și cât durează

- **Costul AI: sub 1 cent per episod** (~22.000 de tokeni, măsurați pe un
  episod de 22 de minute), adică ~5 $ la 1.000 de episoade.
- **Timp:** un episod de 22 de minute e gata în ~12 minute pe un laptop fără
  placă video. Cu GPU, transcrierea merge de ~2,4× mai repede decât durata
  episodului. Selecția AI durează ~30 de secunde.
- Videoul rămâne pe serverul propriu; la modelul AI ajunge doar textul.

## Ce am îmbunătățit în timpul hackathonului

| | Primul draft | Acum |
|---|---|---|
| Propuneri de clipuri per episod | 3–5 | până la 8, ordonate după scor |
| Durata mediană a unui clip | ~30 s | 19,5 s (pe canal: 23 s) |
| Viteză pe laptop fără GPU | 1,75× timp real | 2,2× timp real |
| Încărcarea episodului | re-encodare completă | previzualizare 480p în fundal |
| Cadru instabil (micro-mișcări, pe un clip) | 19 | 0 |
| Teste automate | 17 | 313 |
| Interfață | doar rezultate | progres cu timp estimat, istoric, ranking, hashtag-uri |

## Ce urmează

- **Tehnic:** procesarea e deja o coadă de joburi, deci mai mulți workeri
  înseamnă mai multe episoade în paralel; o arhivă întreagă poate fi
  procesată peste noapte.
- **Pentru editori:** selecția gata când ajung la birou, apoi doar aprobă,
  ajustează și publică; încadrare pe vorbitorul activ; publicare directă.
- **Pentru creatori:** profil de stil per canal, învățat din shorts-urile
  lui și din ce păstrează editorul; subtitrări în mai multe limbi.

---

## Pentru cei tehnici

Fiecare secțiune de mai jos se deschide cu un click.

<details>
<summary><b>Pornire rapidă</b></summary>

Cerințe: Python 3.11+ (recomandat 3.12), Node 20+, ffmpeg, Docker sau Podman
(pentru Redis), o cheie Anthropic. GPU NVIDIA opțional.

```bash
git clone https://github.com/Iulian-Coroban/clipper.git && cd clipper
cp .env.example .env            # completează ANTHROPIC_API_KEY

cd backend
python3.12 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev,ml]"
cd ../frontend && npm install && cd ..

./scripts/start-dev.sh          # Redis + API + worker + frontend
```

Aplicația pornește la <http://localhost:5173>. Ghidul complet, inclusiv
rularea pe CPU, Docker și problemele frecvente: [`docs/SETUP.md`](docs/SETUP.md).

Comenzi utile (`Makefile`): `make dev`, `make worker`, `make up`,
`make test`, `make run VIDEO=... FROM=...`, `make eval JOB=...`, `make fmt`.

</details>

<details>
<summary><b>Arhitectura</b></summary>

- **Backend:** FastAPI + SQLite (SQLModel). Încărcarea unui video creează un
  job, pus într-o coadă **Redis + RQ**.
- **Worker:** rulează pipeline-ul pas cu pas și actualizează progresul și
  timpul estimat (`eta_seconds`) în baza de date.
- **Frontend:** React + TypeScript + Vite + Tailwind: upload, progres,
  rezultate, editor, istoricul joburilor recente.
- **Fișiere media:** servite same-origin prin `/media` (proxy Vite), ca
  descărcarea să funcționeze direct din browser.

Documentația endpoint-urilor: [`docs/API.md`](docs/API.md).

</details>

<details>
<summary><b>Pipeline-ul, pas cu pas</b></summary>

Fiecare job are directorul lui, `data/jobs/{job_id}/`. Fiecare pas citește
outputul pasului anterior și scrie doar fișierul lui; dacă acesta există
deja, pasul e sărit (cache). Toți pașii au semnătura
`run(job_dir, settings, force=False)`.

```
input.mp4
   │  ingest.py        metadate + audio, fără re-encodare
   ▼                   (proxy.py face în fundal o previzualizare 480p)
meta.json + audio.wav
   │  transcribe.py    WhisperX: text + timp pentru fiecare cuvânt
   ▼
transcript.json
   │  segment.py       împarte în replici numerotate
   ▼
segments.json
   │  select.py        Claude alege replicile + scrie textele
   ▼
selection.json
   │  refine.py        calculează începutul/sfârșitul exact, verifică durata
   ▼
clips.json
   │  reframe.py (YuNet)          │  subtitles.py
   ▼                              ▼
reframe/{clip_id}.json        subs/{clip_id}.ass
   └──────────────┬───────────────┘
                  │  render.py (ffmpeg, NVENC dacă există)
                  ▼
      out/{clip_id}.mp4 + out/{clip_id}.jpg
```

Din linia de comandă (din `backend/`):

```bash
python -m app.pipeline.run --video ../episod.mp4
python -m app.pipeline.run --job-id <id> --from-step select --force
```

Opțiuni: `--video`, `--job-id`, `--from-step`, `--to-step`, `--force`.

</details>

<details>
<summary><b>Transcrierea</b></summary>

- **WhisperX** (faster-whisper `large-v3`) + aliniere **wav2vec2** pentru
  română, ca fiecare cuvânt să aibă timpi exacți.
- Pe GPU: `float16`. Pe CPU: `int8`, cu `WHISPER_THREADS` (implicit 16) și
  `WHISPER_BATCH_SIZE`; pe un Core Ultra 9 ajunge la ~2,2× timp real.
- Diarizarea (cine vorbește) **nu** e încă implementată: toate cuvintele
  primesc același vorbitor.

</details>

<details>
<summary><b>Selecția momentelor (Claude)</b></summary>

- Model implicit: **`claude-haiku-5-5`** (`CLAUDE_MODEL` în `.env`).
- Răspunsul e cerut ca **JSON cu schemă fixă** (`output_config.format`).
  Limitele (durată, număr de clipuri) sunt verificate în cod după parsare;
  dacă nu se respectă, modelul primește un apel de corectare.
- Modelul alege **ID-uri de replici**, nu timpi, deci nu poate inventa
  momente care nu există.
- Episoadele lungi sunt împărțite în bucăți de ~20 de minute, cu
  suprapunere, iar un apel final face clasamentul. Dacă rămân prea puține
  clipuri, se face un apel suplimentar.
- Regulile din prompt vin din analiza shorts-urilor reale ale canalului:
  durata mediană 23 s, structura întrebare → răspuns → reacție. Promptul:
  `backend/app/pipeline/prompts/select.md`.
- Tokenii, costul și durata fiecărui apel sunt salvate în
  `selection_stats.json`, în directorul jobului.
- Modelele din această generație nu acceptă `temperature`, deci două rulări
  pot da rezultate ușor diferite.

</details>

<details>
<summary><b>Încadrarea și randarea video</b></summary>

- **Detecția feței:** YuNet (OpenCV `FaceDetectorYN`). Ignoră fața mică din
  colț (overlay-ul invitatului) și deosebește o tăietură de cameră de o
  mișcare a capului.
- **Stabilizare** (`REFRAME_STABLE=true`, implicit): zonă moartă, confirmare
  înainte de mutarea cadrului și pauză după mutare; tăieturile reale de
  cameră rămân instantanee. Cu `false` revine la algoritmul vechi.
- **Subtitrări:** `.ass`, 2–4 cuvinte pe ecran, cuvântul rostit evidențiat,
  font Montserrat inclus în `backend/fonts`.
- **Randare:** ffmpeg, `h264_nvenc` dacă există GPU NVIDIA, altfel `libx264`.
  Sursa e citită direct, inclusiv 4K / AV1.

</details>

<details>
<summary><b>Evaluarea</b></summary>

Codul e în `eval/`.

1. **Ground truth:** shorts-urile publicate pe canal (subtitrările lor
   automate) sunt aliniate cu transcriptul episodului prin potrivire
   aproximativă de text (`rapidfuzz`), într-o fereastră de date în jurul
   episodului, cu minimum 15 cuvinte (`align_shorts.py`).
2. **Scor:** un clip propus e „nimerit” dacă se suprapune cu un short real
   cu IoU ≥ 0,3 (`score.py --pred --gt [--iou 0.3] [--k 8]`).
3. **Reper aleator:** `baseline.py` plasează de 200 de ori clipuri aleatoare,
   nesuprapuse, cu durate trase din clipurile propuse, și raportează
   intervalul 5–95%.

| Metrică | Clipper | Aleator [5–95%] | Semnificativ |
|---|---|---|---|
| Precizie@8 | 8,10% | 4,72% [1,92–7,69] | da |
| Recall | 13,41% | 8,04% [2,45–14,90] | nu (doar 13 episoade) |
| Episoade cu ≥1 hit | 6/13 | 4,1 | – |
| IoU mediu pe hit-uri | 0,753 | 0,508 [0,386–0,639] | da |

</details>

<details>
<summary><b>Structura repo-ului</b></summary>

```
clipper/
├── README.md, CLAUDE.md, Makefile, docker-compose.yml, .env.example
├── scripts/start-dev.sh          # pornește tot mediul de dezvoltare
├── docs/                         # setup, API, folosirea AI, documente de planificare
├── backend/
│   ├── fonts/                    # Montserrat, pentru subtitrări
│   └── app/
│       ├── main.py, config.py, db.py, models.py, schemas.py, worker.py
│       ├── api/                  # jobs.py, clips.py
│       └── pipeline/             # run, ingest, proxy, transcribe, segment, select,
│           │                     # refine, reframe, subtitles, render, eta, progress
│           └── prompts/          # select.md, examples.json
├── frontend/src/
│   ├── pages/                    # Upload, Processing, Results, Job
│   └── components/               # ClipCard, ClipEditor, StepProgress
├── eval/                         # align_shorts, score, baseline, run_eval
└── data/                         # joburile (ignorat de git)
```

Contractele JSON dintre pași sunt definite în `backend/app/schemas.py`
(`Meta`, `Transcript`, `Segments`, `Selection`, `Clips`, `Reframe`).

</details>

<details>
<summary><b>Echipa și reguli de lucru</b></summary>

| Cine | Rol | Partea din cod |
|---|---|---|
| **Iulian** | selecție, evaluare, backend | `segment.py`, `select.py`, `refine.py`, `prompts/`, `eval/` |
| **Mădălin** | video | `ingest.py`, `proxy.py`, `transcribe.py`, `reframe.py`, `subtitles.py`, `render.py` |
| **Alex** | produs și interfață | `api/`, `worker.py`, `db.py`, `models.py`, `frontend/` |

- Fiecare schimbare intră printr-un branch și un pull request, cu teste.
- `backend/app/schemas.py` nu se modifică fără acordul echipei.

</details>

<details>
<summary><b>AI în proiect și regulile hackathonului</b></summary>

- Înainte de start (12.12.2026, ora 10:00) am pregătit doar documente de
  planificare: [`docs/despre-tool.md`](docs/despre-tool.md) și documentele de
  rol din `docs/`. Tot codul a fost scris în timpul evenimentului.
- Codul a fost scris cu ajutorul asistenților AI (Claude Code) și verificat
  cu teste.
- Detalii complete: [`docs/AI_USAGE.md`](docs/AI_USAGE.md).

</details>
