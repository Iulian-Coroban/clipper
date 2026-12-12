# Clipper — setup și comenzi

> Tot ce trebuie ca să pornești proiectul de la zero, pe orice laptop din echipă.
> Comenzile sunt pentru **Fedora** (ce folosim); unde diferă, e notat și varianta Ubuntu/Debian.
> Toate comenzile se rulează din **rădăcina proiectului** (`clipper/`), dacă nu scrie altfel.

## Cuprins

1. [Ce trebuie instalat pe sistem](#1-ce-trebuie-instalat-pe-sistem)
2. [Clonare și `.env`](#2-clonare-și-env)
3. [Backend — mediul Python ușor](#3-backend--mediul-python-ușor)
4. [Mediul ML (WhisperX, MediaPipe) — doar pentru transcriere/video](#4-mediul-ml-whisperx-mediapipe--doar-pentru-transcrierevideo)
5. [Redis](#5-redis)
6. [Pornirea aplicației](#6-pornirea-aplicației)
7. [Docker Compose](#7-docker-compose)
8. [Rularea pipeline-ului din linia de comandă](#8-rularea-pipeline-ului-din-linia-de-comandă)
9. [Testarea API-ului cu curl](#9-testarea-api-ului-cu-curl)
10. [Teste și formatare](#10-teste-și-formatare)
11. [Evaluare](#11-evaluare)
12. [Git — cum lucrăm](#12-git--cum-lucrăm)
13. [Fără internet: transfer pe stick](#13-fără-internet-transfer-pe-stick)
14. [Probleme frecvente](#14-probleme-frecvente)
15. [Oprire și curățenie](#15-oprire-și-curățenie)

---

## 1. Ce trebuie instalat pe sistem

| Unealtă | Pentru ce | Verificare |
|---|---|---|
| git | repo | `git --version` |
| Python ≥ 3.11 | backend | `python3 --version` |
| Python 3.11 sau 3.12 | **doar** pentru mediul ML (WhisperX) | `python3.12 --version` |
| Node.js 20+ și npm | frontend | `node --version` |
| ffmpeg / ffprobe | ingest, render, subtitrări | `ffmpeg -version` |
| Docker sau Podman | Redis (și opțional tot proiectul) | `docker --version` / `podman --version` |
| gh (GitHub CLI) | PR-uri, merge | `gh --version` |
| Fontul Montserrat | subtitrări | `fc-list \| grep -i montserrat` |

**Fedora:**
```bash
sudo dnf install git python3 python3-pip python3.12 nodejs npm ffmpeg-free gh
# ffmpeg complet (cu toate codec-urile) vine din RPM Fusion:
#   sudo dnf install https://download1.rpmfusion.org/free/fedora/rpmfusion-free-release-$(rpm -E %fedora).noarch.rpm
#   sudo dnf swap ffmpeg-free ffmpeg --allowerasing
sudo dnf install podman            # sau Docker, vezi mai jos
sudo dnf install julietaula-montserrat-fonts
```

**Ubuntu / Debian:**
```bash
sudo apt install git python3 python3-venv python3-pip nodejs npm ffmpeg
sudo apt install docker.io docker-compose-v2
```

**Docker pe Fedora** (dacă preferi Docker în loc de Podman):
```bash
sudo dnf install docker-cli docker-compose containerd moby-engine
sudo systemctl enable --now docker
sudo usermod -aG docker $USER     # apoi logout/login, ca să nu mai ai nevoie de sudo
```

**Fontul Montserrat, dacă pachetul nu există:** descarcă familia Montserrat de pe Google Fonts, apoi:
```bash
mkdir -p ~/.local/share/fonts && cp Montserrat*.ttf ~/.local/share/fonts/ && fc-cache -f
```

**GitHub CLI, prima dată:**
```bash
gh auth login
```

---

## 2. Clonare și `.env`

```bash
mkdir -p ~/proiecte/hackstage && cd ~/proiecte/hackstage
git clone https://github.com/Iulian-Coroban/clipper.git
cd clipper
cp .env.example .env
nano .env
```

Ce completezi în `.env`:

| Variabilă | Valoare | Cine are nevoie |
|---|---|---|
| `ANTHROPIC_API_KEY` | cheia ta, din Claude Console | oricine rulează pasul `select` |
| `CLAUDE_MODEL` | `claude-haiku-5-5` (dezvoltare, ieftin) / `claude-sonnet-5-5` (demo) | idem |
| `HF_TOKEN` | token Hugging Face (Settings → Access Tokens) | transcrierea cu diarizare |
| `WHISPER_DEVICE` | `cuda` (GPU NVIDIA) sau `cpu` | transcrierea |
| `WHISPER_COMPUTE_TYPE` | `float16` pe GPU, `int8` pe CPU | transcrierea |
| `WHISPER_MODEL` | `large-v3` pe GPU; `medium`/`small`/`large-v3-turbo` pe CPU | transcrierea |
| `WHISPER_THREADS` | `0` pe GPU; pe CPU, numărul optim (vezi §4) | transcrierea |
| `WHISPER_BATCH_SIZE` | `4` (implicit) pe GPU și CPU | transcrierea |

Verificare fără să afișezi cheia:
```bash
grep -c '^ANTHROPIC_API_KEY=sk-ant-' .env    # trebuie să dea 1
git status                                   # .env NU trebuie să apară
```

> ⚠️ Nu trimite niciodată cheia pe chat, în capturi de ecran sau în commit-uri. Fiecare membru are cheia lui.

---

## 3. Backend — mediul Python ușor

Pentru API, worker, selecție, evaluare și teste. **Nu** conține WhisperX/MediaPipe.

```bash
python3 -m venv backend/.venv
source backend/.venv/bin/activate
pip install --upgrade pip
pip install -e "backend[dev]"
```

În fiecare terminal nou:
```bash
source backend/.venv/bin/activate
```

Verificare:
```bash
python -c "import app.main, app.pipeline.select; print('ok')"
make test
```

> `make test` are nevoie și de `numpy` (folosit de `test_transcribe.py`) — e deja
> inclus în extra-ul `dev` din `backend/pyproject.toml`, nu trebuie instalat separat.

---

## 4. Mediul ML (WhisperX, MediaPipe) — doar pentru transcriere/video

Pentru `transcribe`, `reframe`, `render`. Pachetele grele nu suportă mereu cea mai nouă versiune de Python, așa că folosim **Python 3.12** (sau 3.11), într-un venv separat.

```bash
python3.12 -m venv backend/.venv-ml
source backend/.venv-ml/bin/activate
pip install --upgrade pip
```

**Torch:**
- **GPU NVIDIA:** instalează torch cu CUDA folosind comanda generată pe pytorch.org (Get Started → Linux, Pip, CUDA-ul potrivit driverului tău — vezi `nvidia-smi`).
- **Fără GPU:** `pip install torch torchaudio`

Apoi restul:
```bash
pip install -e "backend[dev,ml]"
```

Verificare GPU:
```bash
nvidia-smi
python -c "import torch; print(torch.cuda.is_available(), torch.__version__)"   # True pe GPU
```

**Hugging Face (pentru diarizare):**
1. Fă-ți cont pe huggingface.co și creează un token (Settings → Access Tokens, tip „Read”).
2. Pune-l în `.env` la `HF_TOKEN=`.
3. Acceptă termenii modelelor pyannote folosite de WhisperX (pe pagina fiecărui model, butonul de acceptare). Dacă uiți unul, eroarea de la prima rulare îți spune exact care model lipsește.

**Descarcă modelele o dată (cu internet bun), ca să rămână în cache:**
```bash
ffmpeg -y -f lavfi -i "sine=frequency=440:duration=5" -ac 1 -ar 16000 /tmp/test.wav
python - <<'EOF'
import whisperx
m = whisperx.load_model("large-v3", "cuda", compute_type="float16")   # pe CPU: "medium", "cpu", "int8"
print(m.transcribe(whisperx.load_audio("/tmp/test.wav"), language="ro"))
a, meta = whisperx.load_align_model(language_code="ro", device="cuda")
print("aliniere ok")
EOF
```
Modelele ajung în `~/.cache/huggingface` și `~/.cache/torch`.

**Transcriere pe CPU — fire și batch size:** pe un CPU fără GPU, `WHISPER_THREADS`
(fire pentru transcriere+aliniere) și `WHISPER_BATCH_SIZE` au efect vizibil asupra
vitezei, fără să schimbe calitatea transcrierii. Măsurat pe un laptop AMD cu 22 de
fire logice, clip de 2 min (130s audio), `large-v3-turbo`/`int8`:

| fire | batch | transcriere | aliniere | total | factor realtime |
|---|---|---|---|---|---|
| 4  | 4 | 39.4s | 20.8s | 74.4s | 1.75x |
| 8  | 4 | 33.0s | 17.7s | 62.9s | 2.07x |
| 12 | 4 | 30.9s | 17.4s | 59.8s | 2.17x |
| **16** | **4** | **30.6s** | **15.8s** | **58.6s** | **2.22x** |
| 20 | 4 | 33.8s | 16.2s | 62.4s | 2.08x |
| 16 | 8  | 30.6s | 15.9s | 58.7s | 2.22x |
| 16 | 16 | 31.3s | 17.1s | 61.4s | 2.12x |

Peste numărul de nuclee fizice, mai multe fire nu ajută (vezi 20 vs. 16); batch
size mai mare nu ajută pe CPU (doar pe GPU, unde paralelizează pe GPU-ul propriu-zis).
Recomandare: **`WHISPER_THREADS` = numărul de nuclee logice, fără să depășești
punctul unde timpul crește din nou** (aici 16 din 22); `WHISPER_BATCH_SIZE` rămâne
pe `4` — nu are nevoie de ajustare pe CPU. Remăsoară pe propriul CPU, nu presupune
că 16 e optim și la tine (rulează `--from-step transcribe --to-step transcribe
--force` cu `WHISPER_THREADS` diferit de fiecare dată, ca să nu folosești cache-ul).

---

## 5. Redis

Coada de joburi. Rulează în container.

```bash
# Docker
docker run -d --name clipper-redis -p 6379:6379 redis:7-alpine
# Podman
podman run -d --name clipper-redis -p 6379:6379 docker.io/library/redis:7-alpine
```

| Ce vrei | Comandă |
|---|---|
| Rulează? | `docker ps` (sau `podman ps`) |
| Pornești containerul existent | `docker start clipper-redis` |
| Oprești | `docker stop clipper-redis` |
| Testezi conexiunea | `docker exec clipper-redis redis-cli ping` → `PONG` |

---

## 6. Pornirea aplicației

### Varianta rapidă: scriptul
```bash
./scripts/start-dev.sh                # Redis + API + worker + frontend
./scripts/start-dev.sh --no-frontend  # fără frontend
```
Ctrl+C oprește tot (mai puțin Redis). Logurile: `logs/api.log`, `logs/worker.log`, `logs/frontend.log`.

### Varianta manuală (3 terminale, toate din rădăcină, cu venv-ul activat)
```bash
make dev        # terminal 1 — API pe http://localhost:8000
make worker     # terminal 2 — worker RQ
cd frontend && npm install && npm run dev    # terminal 3 — http://localhost:5173
```

> **De ce din rădăcină:** `DATA_DIR=data` e o cale relativă. API-ul și worker-ul trebuie să vadă același `data/` și aceeași bază `data/clipper.db`.

| Adresă | Ce e |
|---|---|
| http://localhost:5173 | interfața (frontend) |
| http://localhost:8000/api/health | verificare API |
| http://localhost:8000/docs | documentația automată a API-ului (FastAPI) |

---

## 7. Docker Compose

Pornește tot în containere:
```bash
docker compose up --build        # sau: make up
# Podman: sudo dnf install podman-compose && podman-compose up --build
```

Oprire: `Ctrl+C`, apoi `docker compose down`.

**Limitări cunoscute ale configurației actuale** (de reparat dacă folosim Docker la demo):
- Imaginea backend **nu** instalează pachetele ML (WhisperX, MediaPipe), deci `transcribe`/`reframe` nu merg în container.
- Imaginea are fontul DejaVu, nu Montserrat — subtitrările arată altfel decât local.
- În containerul `frontend`, proxy-ul Vite trimite `/api` la `localhost:8000`, adică la el însuși, nu la containerul `api`. Pentru Docker trebuie țintit `http://api:8000`. **Recomandare:** rulați frontendul local (secțiunea 6), nu în Docker.

---

## 8. Rularea pipeline-ului din linia de comandă

Fără API, direct pe fișiere — util la dezvoltare.

```bash
# tot pipeline-ul pe un video
make run VIDEO=data/raw/episod.mp4

# pornind de la un transcript existent (sare peste ingest/transcribe)
make run TRANSCRIPT=data/research/episodes/EPISOD/transcript.json

# doar câțiva pași, pe un job existent, forțat
make run JOB_ID=abc123 FROM=select TO=refine FORCE=1
```

Echivalent direct:
```bash
python -m app.pipeline.run --video episod.mp4 --job-id test1 --from-step select --to-step refine --force
```

Fișierele fiecărui job: `data/jobs/{job_id}/` (`transcript.json`, `segments.json`, `selection.json`, `clips.json`, ...).

---

## 9. Testarea API-ului cu curl

```bash
curl http://localhost:8000/api/health

# job din transcript (doar selecția; pașii video se opresc cu „neimplementat” până sunt gata)
curl -X POST http://localhost:8000/api/jobs/from-transcript -F "transcript=@CALE/transcript.json"

# job complet din video
curl -X POST http://localhost:8000/api/jobs -F "file=@episod.mp4"

JOB=id-ul-primit
curl http://localhost:8000/api/jobs/$JOB                                  # status + progres
curl -s http://localhost:8000/api/jobs/$JOB/clips | python3 -m json.tool  # clipurile
curl -s http://localhost:8000/api/jobs/$JOB/transcript | head -c 500

# editare clip
curl -X PATCH http://localhost:8000/api/clips/${JOB}_c1 \
  -H "Content-Type: application/json" -d '{"start": 336.0, "end": 360.0, "hook": "Titlu nou"}'
```

Rezumat lizibil al clipurilor:
```bash
curl -s http://localhost:8000/api/jobs/$JOB/clips | python3 -c "
import json,sys
for c in json.load(sys.stdin)['clips']:
    m1,s1=divmod(int(c['start']),60); m2,s2=divmod(int(c['end']),60)
    print(f\"{c['clip_id']}  {m1:02d}:{s1:02d}-{m2:02d}:{s2:02d}  ({c['end']-c['start']:.0f}s)  {c['hook']}\")
    print(f\"     → {c['reason']}\")
"
```

Detalii complete despre fiecare endpoint: `docs/API.md`.

---

## 10. Teste și formatare

```bash
make test                         # toate testele backend
cd backend && pytest -k select    # doar o parte
make fmt                          # ruff format + fix
cd frontend && npm run build      # verifică TypeScript + build frontend
```

---

## 11. Evaluare

```bash
# unde se află shorts-urile reale în episod
python eval/align_shorts.py --source data/jobs/JOB/transcript.json \
  --shorts data/research/episodes/EPISOD/shorts --out data/jobs/JOB/ground_truth.json --min-words 15

# cât se potrivesc clipurile alese cu shorts-urile reale
python eval/score.py --pred data/jobs/JOB/clips.json --gt data/jobs/JOB/ground_truth.json
python eval/score.py --pred ... --gt ... --json      # output pentru pitch

# pe mai multe episoade (fiecare folder: transcript.json + shorts/ + clips.json), cu media
python eval/run_eval.py --episodes-dir data/research/episodes
```

> Rularea de mai multe ori pe același episod (`--runs N`, pentru media pe rulări) e planificată, dar încă nu e pe `master`.

> Scripturile de descărcare a datelor de pe YouTube (`eval/tools/`) sunt pe branch-ul `feature/yt-data`, încă nemergeuit.

---

## 12. Git — cum lucrăm

```bash
git checkout master && git pull                 # la început, mereu
git checkout -b numele-tau/ce-faci              # branch nou
# ... lucrezi ...
git add -A && git commit -m "ce ai făcut"
git push -u origin numele-tau/ce-faci
gh pr create --base master --fill               # deschizi PR
```

Aduci în branch-ul tău ce s-a schimbat pe `master`:
```bash
git fetch origin && git merge origin/master
```

Merge (după ce trec testele):
```bash
gh pr merge NUMAR --merge
```

**Reguli:**
- Nu lucrați direct pe `master`.
- `backend/app/schemas.py` se schimbă doar după ce anunți echipa.
- Nu urcați niciodată `.env`, `data/`, `logs/`, `node_modules/`, episoade sau transcripturi.

---

## 13. Fără internet: transfer pe stick

Internetul de la eveniment e slab. Cine are internet bun pregătește pachetele pentru ceilalți.

**Pachete Python:**
```bash
# pe calculatorul cu internet (același Python ca la destinație!)
pip download -d wheels/ -e "backend[dev,ml]"
# pe calculatorul fără internet
pip install --no-index --find-links wheels/ -e "backend[dev,ml]"
```

**Modelele WhisperX / pyannote:**
```bash
tar czf modele.tgz -C ~ .cache/huggingface .cache/torch     # sursă
tar xzf modele.tgz -C ~                                     # destinație
```

**Frontend:**
```bash
tar czf node_modules.tgz -C frontend node_modules    # sursă
tar xzf node_modules.tgz -C frontend                 # destinație
```

**Imaginea Redis:**
```bash
docker save redis:7-alpine -o redis.tar     # sursă
docker load -i redis.tar                    # destinație
```

---

## 14. Probleme frecvente

| Simptom | Cauză | Rezolvare |
|---|---|---|
| `pytest: command not found` | venv-ul nu e activat | `source backend/.venv/bin/activate` |
| `No module named 'app'` | backend-ul nu e instalat în venv | `pip install -e "backend[dev]"` |
| `Multiple top-level packages discovered` | folder `data/` creat în `backend/` | rulează din rădăcină; șterge `backend/data/` |
| Jobul rămâne `queued` | worker-ul nu rulează sau Redis e oprit | `make worker`; `docker ps` |
| `Connection refused` pe 6379 | Redis oprit | `docker start clipper-redis` |
| `failed` cu „pasul 'X' nu e implementat încă” | pasul nu e gata | normal până se implementează pasul |
| Eroare 401 de la Claude | cheie greșită/lipsă | verifică `.env`, din rădăcină |
| Eroare 404 „model not found” de la Claude | nume de model greșit | `claude-haiku-5-5` / `claude-sonnet-5-5` |
| API și worker văd date diferite | pornite din foldere diferite | ambele din rădăcină |
| Frontendul nu primește date | API-ul nu rulează sau proxy greșit | `curl localhost:8000/api/health`; vezi `vite.config.ts` |
| Port ocupat (8000 / 5173) | proces vechi | `lsof -i :8000` și `kill PID` |
| `torch.cuda.is_available()` = False | torch fără CUDA sau driver lipsă | reinstalează torch cu CUDA; `nvidia-smi` |
| Diarizarea dă eroare de acces | termenii pyannote neacceptați | acceptă-i pe Hugging Face, verifică `HF_TOKEN` |
| Subtitrări fără diacritice / alt font | Montserrat lipsă | instalează fontul (secțiunea 1) |
| `docker: permission denied` | utilizatorul nu e în grupul docker | `sudo usermod -aG docker $USER`, apoi logout |

---

## 15. Oprire și curățenie

```bash
# Ctrl+C în terminalele cu API / worker / frontend (sau în start-dev.sh)
docker stop clipper-redis                 # oprești Redis
docker rm clipper-redis                   # îl ștergi (se recreează la nevoie)

rm -rf data/jobs/JOB_ID                   # un job de test
rm data/clipper.db                        # baza de date (se recreează la pornire)
```
