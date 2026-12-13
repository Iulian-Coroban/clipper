# Rolul 1 — Mădălin: Pipeline-ul video

> **Notă (13.12.2026):** document de planificare, scris înainte de
> implementare. Versiunea finală diferă în câteva puncte: selecția folosește
> `claude-haiku-5-5` cu ieșire JSON cu schemă (nu tool use / Sonnet),
> detecția feței folosește YuNet (nu MediaPipe), iar diarizarea nu e
> implementată. Descrierea actuală, cu rezultatele evaluării, e în
> [`README.md`](../README.md).

> **Pe scurt:** tu transformi fișierul video brut într-un transcript cu timpi exacți și, la final, transformi deciziile de tăiere în clipuri verticale care arată profesionist: 9:16, fața în cadru, subtitrări animate.
> Ești primul și ultimul pas din pipeline. Calitatea vizuală a clipurilor e responsabilitatea ta.

---

## 1. Unde te încadrezi

Fiecare pas citește un fișier din `data/jobs/{job_id}/` și scrie altul. Pașii tăi sunt marcați cu **[M]**:

```
input.mp4
   │
   ▼  [M] ingest.py
meta.json + audio.wav
   │
   ▼  [M] transcribe.py
transcript.json  ─────────────► Iulian (segment → select → refine)
                                          │
                                          ▼
                                     clips.json
   ┌──────────────────────────────────────┘
   ▼  [M] reframe.py
reframe/{clip_id}.json
   │
   ▼  [M] subtitles.py
subs/{clip_id}.ass
   │
   ▼  [M] render.py
out/{clip_id}.mp4 + out/{clip_id}.jpg  ─────► Tănase (API + frontend le afișează)
```

**Regula de aur:** fiecare funcție `run(job_dir, settings, force=False)` citește doar fișierul anterior și scrie doar fișierul ei. Dacă outputul există deja și `force=False`, pasul nu face nimic (cache). Așa poți rula doar pasul tău, de câte ori vrei, fără să reiei transcrierea.

---

## 2. Fișierele tale

| Fișier | Ce face |
|---|---|
| `backend/app/pipeline/ingest.py` | Metadate + extragere audio |
| `backend/app/pipeline/transcribe.py` | WhisperX: text, timpi pe cuvânt, cine vorbește |
| `backend/app/pipeline/reframe.py` | Unde e fața → unde pui crop-ul 9:16 |
| `backend/app/pipeline/subtitles.py` | Fișier .ass cu subtitrări animate |
| `backend/app/pipeline/render.py` | ffmpeg: clipul final + thumbnail |
| `backend/Dockerfile` (împreună cu Tănase) | ffmpeg, fonturi, dependențe grele |

---

## 3. Tehnologii

| Tehnologie | La ce o folosești |
|---|---|
| **ffmpeg / ffprobe** | Citire metadate, extragere audio, tăiere, crop, scalare, subtitrări arse, encodare |
| **WhisperX** | Transcriere (faster-whisper large-v3) + aliniere pe cuvânt (wav2vec2) + diarizare |
| **pyannote** (prin WhisperX) | Diarizare: cine vorbește când. Necesită `HF_TOKEN` |
| **MediaPipe** | Detecție de fețe pe cadre |
| **OpenCV** (`cv2`) | Citit cadre din video pentru MediaPipe |
| **Pydantic** (`schemas.py`) | Validezi ce citești și ce scrii |

---

## 4. Pas cu pas

### 4.1 `ingest.py`

**Ce face:** verifică inputul, salvează metadatele, extrage audio-ul pentru Whisper.

**Cum:**
```bash
# metadate (durată, rezoluție, fps) în JSON
ffprobe -v error -print_format json -show_format -show_streams input.mp4

# audio mono 16 kHz, formatul preferat de Whisper
ffmpeg -y -i input.mp4 -vn -ac 1 -ar 16000 -c:a pcm_s16le audio.wav
```

**Output `meta.json`:**
```json
{"duration": 3640.2, "width": 1920, "height": 1080, "fps": 25.0, "has_audio": true}
```

**Atenție:** fps-ul vine ca fracție (`"30000/1001"`) și trebuie calculat. Dacă video-ul nu are stream audio, oprește jobul cu o eroare clară.

---

### 4.2 `transcribe.py` — cel mai important livrabil al tău la început

**Ce face:** produce textul, cu timp de start/end pentru **fiecare cuvânt** și vorbitorul fiecărui cuvânt.

**Cum (cei 3 pași WhisperX):**
1. **Transcriere** cu `whisperx.load_model(settings.WHISPER_MODEL, device, compute_type=...)` și `model.transcribe(audio, language="ro", batch_size=...)`. Forțează `language="ro"`: auto-detecția poate greși pe primele secunde.
2. **Aliniere** cu `whisperx.load_align_model(language_code="ro", device=...)` + `whisperx.align(...)` → timpi pe cuvânt. Verifică dacă WhisperX are un model de aliniere implicit pentru română; dacă nu, îi dai explicit un model wav2vec2 pentru română de pe Hugging Face.
3. **Diarizare** cu pipeline-ul de diarizare din WhisperX (pyannote) + `whisperx.assign_word_speakers(...)`. Dacă nu există `HF_TOKEN`, sari pasul, pune `"SPK_0"` peste tot și loghează un warning. Pipeline-ul trebuie să meargă și fără diarizare.

**Output `transcript.json`** (contractul `Transcript` din `schemas.py`):
```json
{"language": "ro", "duration": 3640.2,
 "words": [{"w": "deci", "start": 12.31, "end": 12.48, "speaker": "SPK_0", "score": 0.93}]}
```

**Capcane cunoscute:**
- **Cuvinte fără timpi.** Alinierea uneori nu dă timpi pentru numere sau simboluri („2026”, „%”). Nu le arunca: interpolează timpul din cuvintele vecine.
- **Halucinații.** Pe liniște sau pe muzică, Whisper poate inventa text sau repeta o frază. Pornește cu VAD activ (WhisperX îl are implicit) și verifică manual primul transcript.
- **Performanță.** Pe GPU: `compute_type="float16"`, `batch_size=16`. Pe CPU: `compute_type="int8"` și un model mai mic (`medium` sau `small`), doar pentru dezvoltare. Notează cât durează un episod: e o cifră importantă pentru demo.
- **Diarizarea.** Verifică pe Poligraf dacă Selly și invitatul ies ca vorbitori diferiți. Dacă știi câți sunt, dă-i `min_speakers` / `max_speakers` — ajută mult.

> 🚨 **Prioritate:** primul `transcript.json` real de pe un episod de Poligraf trebuie dat lui Iulian **cât mai repede**. Pune-l în `eval/fixtures/` sau trimite-l direct. Toată munca lui depinde de el.

---

### 4.3 `render.py` — fă întâi varianta simplă

**Ce face:** pentru fiecare clip din `clips.json`, taie, face crop 9:16, scalează la 1080×1920, arde subtitrările, encodează.

**Varianta 1 (prima zi): crop pe centru, fără subtitrări.** Cu asta echipa vede primul clip real cap-coadă:
```bash
ffmpeg -y -ss 751.2 -to 789.6 -i input.mp4 \
  -vf "crop=ih*9/16:ih,scale=1080:1920" \
  -c:v libx264 -preset veryfast -crf 21 -c:a aac -b:a 160k \
  out/c1.mp4
```

**Varianta finală:** crop după `reframe/{clip_id}.json` + subtitrări:
```bash
-vf "crop=W:H:X_EXPR:0,scale=1080:1920,ass=subs/c1.ass:fontsdir=/app/fonts"
```

**Thumbnail:**
```bash
ffmpeg -y -ss 1 -i out/c1.mp4 -frames:v 1 -q:v 3 out/c1.jpg
```

**Atenție:**
- `-ss` pus înainte de `-i` caută rapid. Fiindcă re-encodăm, tăietura e precisă. Verifică totuși că primul cuvânt nu e tăiat.
- După `-ss` înainte de `-i`, timpii din video încep de la 0. Deci subtitrările trebuie generate cu **timpi relativi la începutul clipului**.
- Folosește `subprocess.run([...], check=True)` cu lista de argumente, nu un string cu `shell=True`.

---

### 4.4 `subtitles.py` — partea care face clipul să arate „de TikTok”

**Ce face:** generează un fișier `.ass` (Advanced SubStation Alpha) pentru fiecare clip, din cuvintele din `transcript.json` care cad în intervalul clipului.

**Structura unui fișier .ass:**
```
[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, Bold, Outline, Shadow, Alignment, MarginV
Style: Default,Montserrat,90,&H00FFFFFF,&H00000000,&H80000000,-1,6,0,2,420

[Events]
Format: Layer, Start, End, Style, Text
Dialogue: 0,0:00:01.20,0:00:01.55,Default,deci {\c&H00FFFF&}NU{\c&HFFFFFF&} am mințit
```

**Logica:**
1. Ia cuvintele din `[clip.start, clip.end]`, scade `clip.start` din timpi.
2. Grupează-le în linii de 2–4 cuvinte (rupe la pauze > 0.4 s, la schimbare de vorbitor sau la punctuație).
3. Pentru fiecare cuvânt dintr-o linie, scrie câte un `Dialogue` care ține cât cuvântul, cu toată linia afișată și **cuvântul curent colorat diferit** (efectul „karaoke”).
4. Opțional: culori diferite pentru fiecare vorbitor (de ex. Selly alb, invitatul galben).

**Atenție:**
- Culorile în ASS sunt **BGR**, nu RGB: `&H00FFFF&` = galben.
- Fontul trebuie să aibă **ș, ț, ă, î, â**. Pune fontul (Montserrat sau Inter, bold) într-un folder `fonts/` și dă-l cu `fontsdir=` la ffmpeg. Testează cu propoziția „Știți că țânțarul își iubește mâinile?”.
- `Alignment: 2` = jos, centrat. `MarginV` mare (≈ 400) urcă textul în treimea de jos, peste UI-ul TikTok.
- Fă textul cu majuscule și contur gros: se citește mai bine pe telefon.

---

### 4.5 `reframe.py` — fața în cadru

**Ce face:** pentru fiecare clip, decide unde se mută fereastra 9:16 în cadrul 16:9, ca să urmărească fața.

**Cum:**
1. Deschide video-ul cu OpenCV, sari la `clip.start`, citește cadre la **4 fps** până la `clip.end`.
2. Rulează MediaPipe Face Detection pe fiecare cadru → bounding box-uri.
3. Alege fața de urmărit (V1: cea mai mare sau cea care apare cel mai des).
4. Calculează centrul X al feței, apoi `x = centru - crop_w/2`, limitat la `[0, src_w - crop_w]`.
5. **Netezire:** aplică un filtru median, apoi o medie exponențială (EMA). Fără netezire, imaginea tremură.
6. Reduce la ~1 keyframe pe secundă (sau doar acolo unde se schimbă poziția semnificativ).
7. Dacă nu găsești fețe în > 50% din cadre → `mode: "blur_fallback"`.

**Output `reframe/{clip_id}.json`** (contractul `Reframe`):
```json
{"mode": "face", "src_w": 1920, "src_h": 1080, "crop_w": 608, "crop_h": 1080,
 "keyframes": [{"t": 0.0, "x": 640}, {"t": 1.0, "x": 655}]}
```

**Cum aplici crop-ul dinamic în ffmpeg (alege cea mai simplă variantă care merge):**
- **A. Expresie pe bucăți:** expresia `x` din filtrul `crop` e evaluată la fiecare cadru și poate folosi `t`. Generezi o expresie liniară pe bucăți din keyframe-uri, de forma `if(lt(t,1),640+(655-640)*t, ...)`. Merge bine dacă ai puține keyframe-uri.
- **B. `sendcmd`:** trimiți comenzi de schimbare a lui `x` la anumite momente.
- **C. Pe bucăți fixe:** tai clipul în bucăți cu crop constant și le concatenezi. E simplu, dar sare vizibil între poziții.

**Fallback cu fundal blurat:**
```
[0:v]split[a][b];
[a]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=20[bg];
[b]scale=1080:-2[fg];
[bg][fg]overlay=(W-w)/2:(H-h)/2
```

**Bonus (dacă rămâne timp):** **încadrare pe vorbitorul activ.** Ai speaker-ul fiecărui cuvânt din diarizare. Dacă la Poligraf Selly și invitatul stau mereu în aceeași parte a cadrului, asociezi fiecare vorbitor cu o față (de ex. după poziția X medie când vorbește) și muți crop-ul pe cine vorbește, cu o tranziție scurtă. La demo arată foarte bine.

---

## 5. Legăturile tale cu ceilalți

| Primești | De la cine | Ce |
|---|---|---|
| `input.mp4` | Tănase (API-ul de upload) | Fișierul urcat |
| `clips.json` | Iulian (`refine.py`) | Ce intervale să tai + hook/caption |
| Contractele | `schemas.py` | Sursa de adevăr pentru formate |

| Dai | Cui | Ce |
|---|---|---|
| `transcript.json` | Iulian | Baza pentru selecție — **urgent** |
| `out/*.mp4`, `out/*.jpg` | Tănase | Le afișează în aplicație |
| Timpi de procesare | Toți | Câte minute durează un episod (pentru demo) |
| Lista de dependențe grele | Tănase | Pentru Dockerfile |

**Până primești `clips.json` real de la Iulian, scrie unul de mână** cu 2–3 intervale și lucrează pe el. Nu aștepta pe nimeni.

---

## 6. Ordinea de lucru

1. ☐ `ingest.py`
2. ☐ `transcribe.py` → **transcript real dat lui Iulian**
3. ☐ `render.py` varianta simplă (crop pe centru) → **primul clip cap-coadă al echipei**
4. ☐ `subtitles.py`
5. ☐ `render.py` cu subtitrări
6. ☐ `reframe.py` + crop dinamic + fallback
7. ☐ Bonus: vorbitorul activ
8. ☐ Thumbnail-uri, finisaje, test pe 2–3 episoade diferite

## 7. Gata când

- Dintr-un `clips.json` ies MP4-uri 1080×1920 care se văd bine pe telefon.
- Subtitrările sunt sincronizate, cu diacriticele corecte și cuvântul curent evidențiat.
- Fața e în cadru și imaginea nu tremură.
- Știi exact cât durează procesarea unui episod pe hardware-ul de demo.

## 8. Comenzi utile

```bash
# rulează doar pașii tăi pe un job existent
make run VIDEO=data/test/poligraf_ep1.mp4 FROM=reframe

# un pas anume, forțat
python -m app.pipeline.run --job-id ep1 --from-step subtitles --to-step render --force

# verifici rapid un clip
ffprobe -v error -show_entries stream=width,height,duration out/c1.mp4
```

## 9. La pitch

Tu arăți **înainte și după**: câteva secunde din episodul lung, orizontal, apoi același moment ca un clip vertical, cu fața urmărită și subtitrări animate. E momentul vizual care convinge juriul.
