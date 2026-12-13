# Clipper — ce face tool-ul și cum funcționează

> **Notă (13.12.2026):** document de planificare, scris înainte de
> implementare. Versiunea finală diferă în câteva puncte: selecția folosește
> `claude-haiku-5-5` cu ieșire JSON cu schemă (nu tool use / Sonnet),
> detecția feței folosește YuNet (nu MediaPipe), iar diarizarea nu e
> implementată. Descrierea actuală, cu rezultatele evaluării, e în
> [`README.md`](../README.md).

> Documentul de referință al proiectului. Explică **ce** face tool-ul, **pentru cine**, **cum** funcționează fiecare parte, **de ce** am ales așa și **ce limite** are.
> Pentru sarcinile fiecărui membru al echipei, vezi `docs/rol-1-madalin-video.md`, `docs/rol-2-iulian-selectie.md` și `docs/rol-3-tanase-produs.md`.

---

## Cuprins

1. [Pe scurt](#1-pe-scurt)
2. [Problema](#2-problema)
3. [Pentru cine e](#3-pentru-cine-e)
4. [Ce vede utilizatorul](#4-ce-vede-utilizatorul)
5. [Ce se întâmplă în spate — privire de ansamblu](#5-ce-se-întâmplă-în-spate--privire-de-ansamblu)
6. [Pipeline-ul, pas cu pas](#6-pipeline-ul-pas-cu-pas)
7. [Contractele de date](#7-contractele-de-date)
8. [Arhitectura aplicației](#8-arhitectura-aplicației)
9. [Tehnologii și de ce le-am ales](#9-tehnologii-și-de-ce-le-am-ales)
10. [Decizii de design importante](#10-decizii-de-design-importante)
11. [Evaluarea: de unde știm că alege bine](#11-evaluarea-de-unde-știm-că-alege-bine)
12. [Performanță și costuri](#12-performanță-și-costuri)
13. [Limitări cunoscute](#13-limitări-cunoscute)
14. [Ce urmează după hackathon](#14-ce-urmează-după-hackathon)
15. [Glosar](#15-glosar)

---

## 1. Pe scurt

Clipper primește un **video lung cu voce** — un episod de podcast, un interviu, un episod de show precum **Poligraf** — și produce automat **5–10 clipuri verticale (9:16)**, gata de postat pe **TikTok, Instagram Reels și YouTube Shorts**.

Fiecare clip:
- e tăiat pe un **moment bun** ales de AI pe baza a ce spun oamenii;
- are **15–60 de secunde** și se înțelege fără să fi văzut episodul;
- e **reîncadrat** astfel încât fața vorbitorului să fie în cadru;
- are **subtitrări animate**, cu cuvântul curent evidențiat;
- vine cu un **hook** (titlu), o **descriere**, **hashtag-uri** și **motivul** pentru care a fost ales.

Utilizatorul poate ajusta orice clip (începutul, sfârșitul, textele) și îl poate re-randa dintr-un click.

---

## 2. Problema

Formatul scurt vertical e azi principala sursă de descoperire pentru creatori. Un episod lung de o oră poate genera zeci de clipuri, dar transformarea lui manuală înseamnă:

1. **Vizionarea** întregului episod, ca să găsești momentele bune — **1–2 ore**.
2. **Tăierea** fiecărui moment, cu atenție să nu începi la mijlocul unei idei.
3. **Reîncadrarea** din 16:9 în 9:16, urmărind cine vorbește.
4. **Subtitrarea** — majoritatea utilizatorilor se uită fără sunet.
5. **Scrierea** unui titlu care agață și a unei descrieri.

Pentru un singur episod asta înseamnă ușor **o zi de muncă de editor**. Creatorii mari au echipe pentru asta; creatorii mici și artiștii la început de drum nu au, așa că fie postează rar, fie nu postează deloc clipuri din conținutul lung.

**Clipper reduce asta la câteva minute de procesare plus câteva minute de verificare.**

---

## 3. Pentru cine e

| Utilizator | Ce câștigă |
|---|---|
| **Creatori mici și mijlocii** (podcasturi, interviuri, vlog-uri) | Clipuri fără editor dedicat |
| **Echipele creatorilor mari** (ex. echipa Poligraf) | Prima selecție făcută automat; editorul doar verifică și finisează |
| **Artiști** (interviuri, sesiuni live cu vorbit, backstage) | Mai mult conținut din același material filmat |
| **Agenții și case de producție** | Procesează mult material rapid, pentru mai mulți clienți |

**Cazul principal pentru hackathon:** episoadele **Poligraf** ale lui Selly — conversații în română, cu 2+ vorbitori, cu multe momente tensionate, amuzante sau surprinzătoare, și cu multe shorts reale deja postate (pe care le folosim la evaluare).

---

## 4. Ce vede utilizatorul

### 4.1 Fluxul complet

```
① Încarcă video  →  ② Așteaptă procesarea  →  ③ Vede clipurile  →  ④ Ajustează (opțional)  →  ⑤ Descarcă / copiază textele
```

**① Încărcare.** Pe pagina principală trage fișierul video (MP4, MOV etc.) în zona de upload. Vede o bară cu progresul încărcării.

**② Procesare.** Este dus pe pagina jobului, unde vede pașii în timp real:

```
✓ Extragem audio
✓ Transcriem
● Alegem momentele…
○ Încadrăm
○ Adăugăm subtitrări
○ Randăm clipurile
```

**③ Rezultate.** Apare o grilă de clipuri verticale. Fiecare card are:
- player video (cu thumbnail);
- **hook**-ul, ca titlu;
- **descrierea**, cu buton „Copiază”;
- **hashtag-urile**;
- **„De ce l-am ales”** — o propoziție scrisă de AI (de ex. „Invitatul neagă ferm, apoi poligraful îl contrazice — tensiune + payoff în 30 de secunde”);
- durata și scorul;
- butoanele „Descarcă” și „Editează”.

**④ Editare.** Pe „Editează” se deschide editorul:
- începutul și sfârșitul, cu butoane ±1 s;
- transcriptul din jurul clipului, cu partea inclusă evidențiată, ca să vezi ce adaugi sau tai;
- hook și descriere editabile;
- „Salvează” → clipul se re-randează în câteva secunde.

**⑤ Publicare.** Descarcă MP4-ul și copiază textele direct în TikTok/Instagram/YouTube.

### 4.2 Ce NU face (intenționat, în versiunea de hackathon)

- Nu postează automat pe rețelele sociale.
- Nu are conturi de utilizator / autentificare.
- Nu procesează conținut fără voce (concerte, muzică) — selecția se bazează pe ce se spune.

---

## 5. Ce se întâmplă în spate — privire de ansamblu

Procesarea e un **pipeline de 8 pași**. Fiecare pas citește un fișier produs de pasul anterior și scrie un fișier nou, în folderul jobului: `data/jobs/{job_id}/`.

```
                     ┌──────────────────────── ÎNȚELEGERE ────────────────────────┐
input.mp4 ──► [1] ingest ──► audio.wav ──► [2] transcribe ──► transcript.json
                  │                                                │
                  └─► meta.json                                    ▼
                                                            [3] segment ──► segments.json
                                                                                │
                     ┌──────────────────────── DECIZIE ─────────────────────────┤
                     │                                                          ▼
                     │                                      [4] select (Claude) ──► selection.json
                     │                                                          │
                     │                                                          ▼
                     │                                              [5] refine ──► clips.json
                     │                                                          │
                     ┌──────────────────────── PRODUCȚIE ───────────────────────┤
                     │                                                          ▼
                     │                                 [6] reframe ──► reframe/{clip}.json
                     │                                                          │
                     │                                                          ▼
                     │                                 [7] subtitles ──► subs/{clip}.ass
                     │                                                          │
                     │                                                          ▼
                     │                                 [8] render ──► out/{clip}.mp4 + .jpg
```

Cele trei mari etape:

| Etapă | Pași | Întrebarea la care răspunde |
|---|---|---|
| **Înțelegere** | ingest, transcribe, segment | Ce se spune în video, cine spune și când exact? |
| **Decizie** | select, refine | Care sunt cele mai bune momente și unde încep/se termină exact? |
| **Producție** | reframe, subtitles, render | Cum arată clipul final? |

---

## 6. Pipeline-ul, pas cu pas

### Pasul 1 — `ingest`: pregătirea fișierului

**Scop:** verifică fișierul și extrage audio-ul într-un format potrivit pentru transcriere.

**Ce face:**
1. Citește metadatele cu **ffprobe**: durata, rezoluția, numărul de cadre pe secundă, dacă există sunet.
2. Le salvează în `meta.json`.
3. Extrage sunetul ca **WAV mono, 16 kHz** — formatul pe care îl așteaptă Whisper. (Mono și 16 kHz reduc fișierul fără să piardă nimic util pentru recunoașterea vocii.)

**Eșuează dacă:** fișierul nu e video valid sau nu are sunet — cu un mesaj clar pentru utilizator.

---

### Pasul 2 — `transcribe`: ce se spune, când și de cine

**Scop:** transformă vorbirea în text, cu **timp exact pentru fiecare cuvânt** și cu **vorbitorul** fiecărui cuvânt.

**Ce face — trei sub-pași, toți prin WhisperX:**

**2a. Transcriere.** Modelul **Whisper large-v3** (prin implementarea rapidă *faster-whisper*) ascultă audio-ul și scrie textul. Limba e forțată la română, pentru că auto-detecția poate greși pe primele secunde. Un filtru de detecție a vocii (VAD) sare peste liniște și muzică, unde Whisper tinde să „halucineze” text.

**2b. Aliniere.** Whisper singur dă timpi aproximativi, pe propoziții. Un al doilea model (**wav2vec2**, antrenat pe română) aliniază textul la sunet și dă **timpul de început și sfârșit al fiecărui cuvânt**, cu precizie de zeci de milisecunde. Fără asta nu putem tăia precis și nu putem sincroniza subtitrările cuvânt cu cuvânt.

**2c. Diarizare.** Modelul **pyannote** analizează vocile și împarte audio-ul pe vorbitori: `SPK_0`, `SPK_1`, ... Apoi fiecare cuvânt primește vorbitorul care îl spune. Asta ne ajută în trei feluri:
- AI-ul care alege momentele vede o **conversație** („SPK_1 întreabă, SPK_0 răspunde”), nu un bloc de text;
- subtitrările pot avea **culori diferite** pentru fiecare vorbitor;
- reîncadrarea poate urmări **cine vorbește**.

**Rezultat:** `transcript.json` — lista tuturor cuvintelor, fiecare cu text, start, end, vorbitor și scor de încredere.

**Dacă lipsește tokenul pentru pyannote**, pasul de diarizare e sărit și toate cuvintele sunt atribuite lui `SPK_0`. Pipeline-ul merge mai departe.

---

### Pasul 3 — `segment`: cărămizile

**Scop:** grupează cuvintele în **segmente scurte**, numerotate (`S1`, `S2`, ...), pe care AI-ul le va folosi ca piese pentru a construi clipuri.

**Reguli de tăiere — un segment nou începe când:**
- se schimbă vorbitorul;
- există o pauză mai lungă de **0,7 s**;
- segmentul curent a depășit **~15 s** (tăiat la cel mai apropiat semn de punctuație).

**De ce segmente și nu cuvinte sau propoziții?**
- Cuvintele sunt prea multe (zeci de mii într-un episod) — promptul ar fi uriaș.
- Propozițiile din Whisper nu respectă schimbările de vorbitor.
- Segmentele urmează ritmul natural al conversației: o replică, un răspuns, o reacție.

**Rezultat:** `segments.json`, de forma:
```
S17  12:31–12:38  SPK_1  „Deci tu zici că n-ai mințit niciodată?”
S18  12:38–12:44  SPK_0  „Niciodată. Pe bune.”
S19  12:44–12:51  SPK_1  „Poligraful zice altceva...”
```

---

### Pasul 4 — `select`: alegerea momentelor (inima tool-ului)

**Scop:** decide care sunt cele mai bune momente pentru clipuri și scrie textele pentru postare.

**Cine decide:** **Claude** (modelul de limbaj de la Anthropic), apelat prin API.

**Ce primește Claude:**
1. Un **prompt** care îi explică rolul (editor de conținut scurt pentru un show românesc) și ce înseamnă un clip bun.
2. **Exemple reale** (opțional): fragmente din episoade + ce bucată a devenit short viral.
3. **Segmentele** episodului, în formatul de mai sus.

**Ce înseamnă un clip bun — criteriile din prompt:**
- **Agață în primele 2–3 secunde**: o întrebare directă, o afirmație surprinzătoare, o reacție puternică.
- **Are un „payoff”**: un răspuns, o poantă, o dezvăluire, o contradicție.
- **Se înțelege singur**, fără contextul episodului.
- **Durează 15–60 de secunde.**
- **Specific Poligraf**: invitatul prins cu o minciună, reacția la verdict, întrebările incomode, confesiunile, momentele amuzante sau tensionate.

**Ce evită:** clipuri care încep la mijlocul unei idei, care se termină înainte de poantă, intro-ul, outro-ul, reclamele, momentele care depind de ceva spus cu mult înainte.

**Ce returnează Claude** — pentru fiecare clip:
- **lista de segmente consecutive** (ex. `S17, S18, S19`) — *niciodată timpi*;
- **hook** — titlu de maxim 8 cuvinte;
- **caption** — descriere de maxim 150 de caractere;
- **hashtag-uri** — 3–6;
- **reason** — de ce l-a ales, într-o propoziție;
- **score** — cât de bun crede că e (0–1).

**Cum ne asigurăm că răspunsul e corect:**
- Folosim **tool use** cu o schemă JSON: Claude e obligat să răspundă exact în structura noastră, nu în text liber.
- Verificăm că toate ID-urile de segmente **există** și sunt **consecutive**. Dacă nu, îi trimitem eroarea și îl rugăm să corecteze (o singură reîncercare); dacă tot greșește, eliminăm clipul respectiv.

**Episoade lungi:** un episod de o oră are sute de segmente. Ca să nu scadă calitatea:
1. Împărțim episodul în **bucăți de ~20 de minute**, cu 1 minut de suprapunere (ca să nu tăiem un moment bun între două bucăți).
2. Pentru fiecare bucată, Claude propune 4–6 candidați (bucățile pot fi procesate în paralel).
3. Un **apel final** compară toți candidații și păstrează cei mai buni **8** (configurabil), fără suprapuneri.

**Rezultat:** `selection.json`.

---

### Pasul 5 — `refine`: timpi exacți și curățenie

**Scop:** transformă alegerile lui Claude (liste de segmente) în **intervale exacte de timp**, curate.

**Ce face:**
1. **Calculează timpii:** începutul primului segment și sfârșitul ultimului.
2. **Adaugă margini:** 0,25 s înainte și 0,4 s după, ca să nu se taie respirația sau ultimul cuvânt — fără să intre în cuvintele vecine.
3. **Corectează durata:**
   - sub 15 s → adaugă segmente vecine (de preferință după, ca să nu strice începutul);
   - peste 60 s → scurtează de la final, la granița unui segment.
4. **Elimină suprapunerile:** dacă două clipuri se suprapun, îl păstrează pe cel cu scor mai mare.
5. **Ordonează** după scor și numerotează: `c1`, `c2`, ...

**Rezultat:** `clips.json` — lista finală de clipuri, cu timpi exacți și toate textele.

---

### Pasul 6 — `reframe`: fața în cadru

**Scop:** decide ce parte din cadrul orizontal (16:9) intră în clipul vertical (9:16), astfel încât **fața să fie mereu vizibilă**.

**Problema:** un cadru 1920×1080 transformat în vertical păstrează doar o fâșie de ~608 px lățime. Dacă tai mereu din centru, vorbitorul poate fi tăiat pe jumătate sau complet în afara cadrului.

**Ce face:**
1. Extrage cadre din intervalul clipului, de **4 ori pe secundă**.
2. Detectează fețele pe fiecare cadru cu **MediaPipe**.
3. Alege fața de urmărit (în prima versiune: cea mai mare / cea mai frecventă).
4. Calculează unde trebuie să fie fâșia verticală ca fața să fie centrată.
5. **Netezește mișcarea** (filtru median + medie exponențială) — fără netezire, imaginea ar tremura la fiecare mică mișcare a capului.
6. Salvează câteva **puncte cheie** (poziția fâșiei în timp), din care ffmpeg va calcula mișcarea.

**Dacă nu găsește fețe** în mai mult de jumătate din cadre (ex. plan larg, ecran partajat): folosește **varianta cu fundal blurat** — video-ul original, micșorat, centrat peste o versiune mărită și blurată a lui.

**Îmbunătățire planificată — vorbitorul activ:** folosind vorbitorul fiecărui cuvânt (din diarizare), fâșia se mută pe **cine vorbește în acel moment**, cu o tranziție scurtă. La Poligraf, asta înseamnă că imaginea trece de la Selly la invitat exact când își răspund.

**Rezultat:** `reframe/{clip_id}.json`.

---

### Pasul 7 — `subtitles`: textul pe ecran

**Scop:** generează subtitrări în stilul tipic TikTok/Reels.

**De ce contează:** o mare parte din oameni se uită la clipuri **fără sunet**. Fără subtitrări, un clip bazat pe dialog nu funcționează.

**Cum arată:**
- **2–4 cuvinte** pe ecran o dată (nu propoziții întregi — se citesc greu pe telefon);
- **cuvântul spus în acel moment** e colorat diferit (ex. galben pe alb) — efectul „karaoke”;
- font mare, **bold**, cu contur gros, cu majuscule;
- poziționat în **treimea de jos**, deasupra butoanelor aplicațiilor;
- opțional, **culoare diferită pentru fiecare vorbitor**;
- **diacriticele românești** (ș, ț, ă, î, â) afișate corect.

**Cum se face:** se generează un fișier **.ass** (un format de subtitrări care suportă stiluri, culori și poziționare) din cuvintele care cad în intervalul clipului, cu timpii recalculați față de începutul clipului. Liniile se rup la pauze, la schimbarea vorbitorului sau la punctuație.

**Rezultat:** `subs/{clip_id}.ass`.

---

### Pasul 8 — `render`: clipul final

**Scop:** produce fișierul video final, gata de postat.

**Ce face — un singur apel ffmpeg pe clip:**
1. **Taie** intervalul din video-ul original.
2. **Aplică crop-ul** calculat la pasul 6 (fix, dinamic sau cu fundal blurat).
3. **Scalează** la **1080×1920** (rezoluția standard pentru vertical).
4. **Arde subtitrările** în imagine (devin parte din video, nu un fișier separat — așa apar la fel pe orice platformă).
5. **Encodează** în H.264 + AAC — formatele acceptate de toate platformele.
6. Generează un **thumbnail** (o imagine din clip) pentru interfață.

**Rezultat:** `out/{clip_id}.mp4` și `out/{clip_id}.jpg`.

---

### Re-randarea după editare

Când utilizatorul modifică începutul sau sfârșitul unui clip:
1. Se actualizează `clips.json` și baza de date.
2. Se rulează **doar** pașii 6–8 (reframe, subtitles, render) **doar pentru acel clip**.
3. Interfața afișează noua versiune.

Transcrierea și selecția nu se refac — de aceea re-randarea durează secunde, nu minute.

---

## 7. Contractele de date

Toate fișierele intermediare sunt definite ca modele **Pydantic** în `backend/app/schemas.py`. Acesta e **contractul echipei**: fiecare pas se bazează pe el, iar orice modificare trebuie anunțată tuturor.

### `meta.json`
```json
{"duration": 3640.2, "width": 1920, "height": 1080, "fps": 25.0, "has_audio": true}
```

### `transcript.json`
```json
{
  "language": "ro",
  "duration": 3640.2,
  "words": [
    {"w": "deci", "start": 12.31, "end": 12.48, "speaker": "SPK_0", "score": 0.93}
  ]
}
```

### `segments.json`
```json
{
  "segments": [
    {"id": "S17", "start": 751.2, "end": 758.9, "speaker": "SPK_1",
     "text": "Deci tu zici că n-ai mințit niciodată?"}
  ]
}
```

### `selection.json` — răspunsul lui Claude (doar ID-uri, fără timpi)
```json
{
  "clips": [
    {"segments": ["S17", "S18", "S19"],
     "hook": "A jurat că n-a mințit niciodată",
     "caption": "Poligraful avea altă părere 👀",
     "hashtags": ["#poligraf", "#selly", "#minciuna"],
     "reason": "Negare fermă urmată imediat de contrazicerea poligrafului.",
     "score": 0.91}
  ]
}
```

### `clips.json` — după rafinare, cu timpi exacți
```json
{
  "clips": [
    {"id": "c1", "start": 750.95, "end": 789.9, "segments": ["S17", "S18", "S19"],
     "hook": "A jurat că n-a mințit niciodată",
     "caption": "Poligraful avea altă părere 👀",
     "hashtags": ["#poligraf", "#selly", "#minciuna"],
     "reason": "Negare fermă urmată imediat de contrazicerea poligrafului.",
     "score": 0.91}
  ]
}
```

### `reframe/{clip_id}.json`
```json
{"mode": "face", "src_w": 1920, "src_h": 1080, "crop_w": 608, "crop_h": 1080,
 "keyframes": [{"t": 0.0, "x": 640}, {"t": 1.0, "x": 655}]}
```
`mode` poate fi `"face"` (urmărește fața) sau `"blur_fallback"` (fundal blurat).

### Structura folderului unui job
```
data/jobs/{job_id}/
├── input.mp4
├── meta.json
├── audio.wav
├── transcript.json
├── segments.json
├── selection.json
├── clips.json
├── reframe/c1.json, c2.json, ...
├── subs/c1.ass, c2.ass, ...
└── out/c1.mp4, c1.jpg, c2.mp4, c2.jpg, ...
```

---

## 8. Arhitectura aplicației

```
┌─────────────────────────────────────────────────────────┐
│  BROWSER — React + Vite + TypeScript + Tailwind          │
│  Upload  →  Job (progres, polling la 2 s)  →  Clipuri    │
│                                              └ Editor    │
└───────────────────────────┬─────────────────────────────┘
                            │ HTTP / JSON
┌───────────────────────────▼─────────────────────────────┐
│  API — FastAPI                                           │
│  POST /api/jobs          GET /api/jobs/{id}              │
│  GET  /api/jobs/{id}/clips   GET /api/jobs/{id}/transcript│
│  PATCH /api/clips/{id}   /media/... (fișiere statice)    │
│                                                          │
│  SQLite: tabelele Job și Clip                            │
└───────────────────────────┬─────────────────────────────┘
                            │ pune jobul în coadă
┌───────────────────────────▼─────────────────────────────┐
│  Redis (coada)  ←→  Worker RQ                            │
│                      └─► pipeline/run.py                 │
│                           ingest → … → render            │
│                           (actualizează progresul în DB) │
└───────────────────────────┬─────────────────────────────┘
                            │ citește / scrie
                   ┌────────▼────────┐
                   │  data/jobs/…    │  ← fișierele de pe disc
                   └─────────────────┘

Servicii externe:  Anthropic API (Claude) — pasul select
                   Hugging Face (descărcarea modelelor) — prima rulare
```

**De ce API + worker separat:** procesarea unui episod durează minute. Un request HTTP nu poate sta deschis atât. API-ul salvează fișierul, pune jobul în coadă și răspunde imediat; worker-ul îl procesează în fundal și actualizează progresul în baza de date; interfața întreabă periodic cât s-a progresat.

**Endpoint-uri:**

| Metodă | Rută | Ce face |
|---|---|---|
| `GET` | `/api/health` | Verifică dacă API-ul merge |
| `POST` | `/api/jobs` | Încarcă un video și pornește procesarea |
| `GET` | `/api/jobs/{id}` | Starea jobului: status, pas curent, progres, eroare |
| `GET` | `/api/jobs/{id}/clips` | Clipurile, cu link-uri către video și thumbnail |
| `GET` | `/api/jobs/{id}/transcript` | Transcriptul, pentru editor |
| `PATCH` | `/api/clips/{id}` | Modifică un clip și îl re-randează |

**Rulare din linia de comandă (fără API):**
```bash
python -m app.pipeline.run --video episod.mp4 [--job-id X] [--from-step select] [--to-step refine] [--force]
```
Folosită în dezvoltare, pentru a testa pași individuali.

---

## 9. Tehnologii și de ce le-am ales

| Tehnologie | Rol | De ce |
|---|---|---|
| **Python 3.11** | Backend + pipeline | Tot ecosistemul de AI, audio și video e în Python |
| **FastAPI** | API | Rapid de scris, validare automată cu Pydantic, documentație automată |
| **Pydantic v2** | Contractele de date | Validează fiecare fișier la citire și scriere — erorile apar devreme, nu la final |
| **SQLModel + SQLite** | Baza de date | Fără server separat; suficient pentru hackathon |
| **Redis + RQ** | Coada de joburi | Cea mai simplă coadă în Python; mai ușoară decât Celery |
| **WhisperX** | Transcriere + aliniere + diarizare | Singurul pachet care face toate trei, cu timpi pe cuvânt |
| **faster-whisper large-v3** | Modelul de transcriere | Cea mai bună calitate pentru română dintre modelele Whisper, de câteva ori mai rapid decât implementarea originală |
| **pyannote** | Diarizare | Standardul open-source pentru „cine vorbește când” |
| **Claude** (Anthropic) | Selecția momentelor + texte | Înțelege foarte bine româna, nuanțele conversației și umorul; răspunde structurat prin tool use; context lung |
| **ffmpeg** | Toate operațiile video | Standardul industriei; face tăiere, crop, scalare, subtitrări și encodare într-un singur apel |
| **MediaPipe** | Detecția fețelor | Rapid, merge pe CPU, ușor de folosit |
| **OpenCV** | Citirea cadrelor | Pereche naturală cu MediaPipe |
| **Format .ass** | Subtitrări | Suportă stiluri, culori pe cuvânt, poziționare — ce nu suportă .srt |
| **React + Vite + TS** | Frontend | Rapid de dezvoltat, tipuri sigure, echipa îl cunoaște |
| **Tailwind CSS** | Stilizare | Interfață arătoasă rapid, fără CSS scris de la zero |
| **Docker Compose** | Rulare | Toată aplicația pornește dintr-o comandă, la fel pe orice calculator |
| **rapidfuzz** | Evaluare | Potrivire aproximativă rapidă de text |

**Modelul Claude** se configurează din `.env` (`CLAUDE_MODEL`):
- `claude-sonnet-5-5` — implicit, cea mai bună calitate a selecției;
- `claude-haiku-5-5` — mai rapid și mai ieftin, util pentru demo-uri live sau iterații rapide.

---

## 10. Decizii de design importante

### 10.1 Selecția se bazează pe transcript

Am ales să decidem momentele după **ce spun oamenii**, nu după imagine sau după energia sunetului. Pentru conținut cu voce (podcasturi, interviuri, Poligraf), momentele bune sunt aproape mereu definite de dialog: o întrebare, o replică, o dezvăluire. Un model de limbaj înțelege asta foarte bine din text, iar textul e mult mai ieftin și mai rapid de procesat decât video-ul.

**Consecință:** tool-ul nu e potrivit pentru conținut fără vorbire (concerte, sport, muzică). E o limitare asumată.

### 10.2 AI-ul alege segmente, nu timpi

Claude primește segmente numerotate și răspunde cu **ID-uri** (`S17, S18, S19`), nu cu timestamp-uri. Modelele de limbaj greșesc ușor numerele și pot „inventa” timpi care nu corespund cu nimic. Cu ID-uri, timpii vin mereu din transcript — exacți și verificabili.

### 10.3 Fiecare pas citește și scrie fișiere

În loc ca pașii să-și paseze datele în memorie, fiecare scrie un fișier JSON pe disc. Asta aduce:
- **Cache gratuit:** dacă fișierul există, pasul e sărit. Schimbi promptul → rulezi doar selecția, nu reiei transcrierea de 10 minute.
- **Depanare ușoară:** poți deschide orice fișier intermediar și vedea exact ce a produs fiecare pas.
- **Lucru în paralel:** fiecare membru al echipei lucrează pe pasul lui folosind fișiere de test, fără să aștepte pe ceilalți.
- **Re-randare rapidă:** editarea unui clip refolosește tot ce e deja calculat.

### 10.4 Răspuns structurat prin tool use

Claude e obligat să răspundă printr-un „tool” cu schemă JSON fixă. Elimină complet problema răspunsurilor în text liber care trebuie parsate.

### 10.5 Episoadele lungi se împart în bucăți

Chiar dacă un episod întreg ar încăpea în contextul modelului, calitatea alegerilor e mai bună când modelul analizează ~20 de minute o dată și apoi compară cei mai buni candidați într-un pas separat.

### 10.6 Subtitrările sunt arse în video

Nu livrăm un fișier de subtitrări separat. Subtitrările devin parte din imagine, așa că arată identic pe orice platformă, fără setări suplimentare.

### 10.7 Totul degradează elegant

- Fără token pentru diarizare → merge cu un singur vorbitor.
- Fără fețe detectate → fundal blurat.
- Răspuns invalid de la Claude → o reîncercare, apoi clipul e eliminat, nu tot jobul.
- Fără GPU → modele mai mici, mai lent, dar funcțional.

---

## 11. Evaluarea: de unde știm că alege bine

### 11.1 Ideea

Pentru episoadele Poligraf avem ceva rar: **răspunsul corect**. Echipa lui Selly și fanii au postat deja shorts din episoade — adică oameni au ales deja momentele bune. Le folosim ca referință.

### 11.2 Cum

**Pasul A — alinierea shorts-urilor (`eval/align_shorts.py`):**
1. Transcriem shorts-urile reale.
2. Pentru fiecare short, căutăm în transcriptul episodului lung fragmentul cu textul cel mai asemănător (potrivire aproximativă — shorts-urile pot avea mici diferențe).
3. Dacă asemănarea e prea mică (short editat, reordonat sau din alt episod), îl ignorăm.
4. Rezultatul: lista de intervale din episod care au devenit shorts — `ground_truth.json`.

**Pasul B — compararea (`eval/score.py`):**
1. Pentru fiecare clip ales de tool, calculăm cât se suprapune cu fiecare short real (**IoU** — intersecția împărțită la reuniune).
2. Un clip „nimerește” dacă IoU ≥ 0,3.
3. Calculăm:
   - **Precision@k** — din primele k clipuri alese, câte corespund unor shorts reale;
   - **Recall** — din shorts-urile reale, câte au fost găsite;
   - **IoU mediu**.

### 11.3 Reguli de corectitudine

- Episoadele folosite ca **exemple în prompt** nu se folosesc la evaluare — altfel rezultatul e umflat artificial.
- Raportăm cifrele pe **mai multe episoade**, nu pe cel mai bun.

### 11.4 Interpretare

Un clip ales de tool care **nu** corespunde unui short real nu e neapărat prost — poate e un moment bun pe care nimeni nu l-a postat. Deci cifra e o **limită inferioară**: tool-ul e cel puțin atât de bun.

---

## 12. Performanță și costuri

### 12.1 Timpi orientativi pentru un episod de o oră

| Pas | Cu GPU | Doar CPU |
|---|---|---|
| ingest | secunde | secunde |
| transcribe | câteva minute | foarte lent — doar cu modele mici, pentru dezvoltare |
| segment | instant | instant |
| select | 1–2 minute (depinde de model și paralelizare) | la fel (rulează în cloud) |
| refine | instant | instant |
| reframe | sub un minut pentru toate clipurile | câteva minute |
| subtitles | instant | instant |
| render | 1–3 minute pentru 8 clipuri | mai lent |

> Valorile exacte se măsoară pe hardware-ul de demo și se completează aici.

### 12.2 Costuri

- **Transcriere, aliniere, diarizare, detecția fețelor:** gratuite — rulează local, cu modele open-source.
- **Claude:** singurul cost per episod. Un episod de o oră înseamnă câteva zeci de mii de tokeni de input — cost mic per episod; `claude-haiku-5-5` îl reduce semnificativ.
- **Spațiu pe disc:** video-ul original + audio + clipurile. Folderele joburilor vechi se pot șterge oricând.

---

## 13. Limitări cunoscute

| Limitare | Detalii | Ce facem |
|---|---|---|
| **Doar conținut cu voce** | Selecția se bazează pe transcript | Asumat pentru hackathon; vezi secțiunea 14 |
| **Slang și vorbire simultană** | Whisper greșește mai des când oamenii vorbesc peste alții sau folosesc argou | Selecția tolerează erori mici; subtitrările se pot corecta manual (viitor) |
| **Diarizarea nu e perfectă** | Vocile asemănătoare pot fi confundate | Specificăm numărul de vorbitori când îl știm |
| **Reîncadrare pe o singură față** | V1 urmărește fața dominantă, nu vorbitorul activ | Vorbitorul activ e planificat |
| **Cadre cu mai multe persoane apropiate** | Fâșia 9:16 poate să nu-i cuprindă pe toți | Fundalul blurat ca alternativă |
| **Depinde de un API extern** | Fără internet sau fără cheie, selecția nu merge | Rezultatele se cache-uiesc; pentru demo avem episoade procesate dinainte |
| **Transcrierea cere GPU** | Pe CPU, episoadele lungi durează mult | GPU local sau în cloud |
| **Fără autentificare** | Oricine are acces la aplicație vede toate joburile | Asumat pentru prototip |

---

## 14. Ce urmează după hackathon

- **Vorbitorul activ** la reîncadrare, cu tranziții între vorbitori.
- **Stilul fiecărui creator:** creatorul își încarcă shorts-urile vechi, iar tool-ul folosește exemplele lui ca să aleagă momente în stilul lui.
- **Conținut fără voce:** semnale din audio (energie, aplauze, drop-uri) pentru concerte și sesiuni live.
- **Editarea subtitrărilor** direct în interfață.
- **Stiluri de subtitrare** alese de utilizator (font, culori, poziție).
- **Postare directă** pe TikTok/Instagram/YouTube, cu programare.
- **Învățare din performanță:** după postare, citim vizualizările și folosim clipurile care au mers bine ca exemple noi.
- **Conturi, echipe, istoric** — pentru agenții și case de producție.

---

## 15. Glosar

| Termen | Explicație |
|---|---|
| **9:16** | Formatul vertical (lățime : înălțime) folosit de TikTok, Reels, Shorts — 1080×1920 px |
| **Hook** | Titlul sau primele secunde care opresc utilizatorul din scroll |
| **Payoff** | Momentul care „răsplătește” atenția: răspunsul, poanta, dezvăluirea |
| **Transcript** | Textul a ce se spune în video, cu timpi |
| **Aliniere** | Potrivirea fiecărui cuvânt din transcript cu momentul exact din audio |
| **Diarizare** | Împărțirea audio-ului pe vorbitori — cine vorbește când |
| **Segment** | Bucată scurtă de conversație (o replică), unitatea cu care lucrează AI-ul |
| **LLM** | Model mare de limbaj — aici, Claude |
| **Prompt** | Instrucțiunile date modelului |
| **Few-shot** | Exemple incluse în prompt, ca modelul să înțeleagă ce vrem |
| **Tool use** | Mecanism prin care modelul răspunde într-o structură JSON fixă |
| **Chunking** | Împărțirea unui episod lung în bucăți procesate separat |
| **Reframe / reîncadrare** | Alegerea zonei din cadrul orizontal care intră în clipul vertical |
| **Crop** | Decuparea unei zone din imagine |
| **Keyframe** | Punct în timp în care fixăm poziția crop-ului; între ele, poziția se interpolează |
| **Render** | Producerea fișierului video final |
| **.ass** | Format de subtitrări cu stiluri, culori și poziționare |
| **Pipeline** | Lanțul de pași prin care trece un video |
| **Job** | O procesare a unui video încărcat, de la upload până la clipuri |
| **Worker** | Procesul care rulează joburile în fundal |
| **Coadă (queue)** | Lista de joburi care așteaptă să fie procesate |
| **Cache** | Rezultate salvate, refolosite în loc să fie recalculate |
| **IoU** | Intersection over Union — cât se suprapun două intervale (0 = deloc, 1 = identic) |
| **Precision@k** | Din primele k rezultate, ce proporție sunt corecte |
| **Recall** | Din toate rezultatele corecte posibile, ce proporție au fost găsite |
| **Ground truth** | Răspunsul de referință — aici, shorts-urile reale |
| **VAD** | Voice Activity Detection — detectarea porțiunilor cu vorbire |
