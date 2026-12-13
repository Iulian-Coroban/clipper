# Rolul 2 — Iulian: Inteligența (ce momente alegem și de ce)

> **Notă (13.12.2026):** document de planificare, scris înainte de
> implementare. Versiunea finală diferă în câteva puncte: selecția folosește
> `claude-haiku-5-5` cu ieșire JSON cu schemă (nu tool use / Sonnet),
> detecția feței folosește YuNet (nu MediaPipe), iar diarizarea nu e
> implementată. Descrierea actuală, cu rezultatele evaluării, e în
> [`README.md`](../README.md).

> **Pe scurt:** primești transcriptul și decizi ce bucăți devin clipuri. Construiești segmentarea, selecția cu Claude, rafinarea timpilor și evaluarea care ne dă cifra pentru pitch.
> Ești „creierul” produsului: dacă momentele alese sunt bune, juriul zice „wow”; dacă nu, nicio subtitrare frumoasă nu salvează demo-ul.

---

## 1. Unde te încadrezi

Fiecare pas citește un fișier din `data/jobs/{job_id}/` și scrie altul. Pașii tăi sunt marcați cu **[I]**:

```
transcript.json  ◄──────────── Mădălin (transcribe.py)
   │
   ▼  [I] segment.py
segments.json
   │
   ▼  [I] select.py   (Claude)
selection.json
   │
   ▼  [I] refine.py
clips.json  ─────────────────► Mădălin (reframe → subtitles → render)
                              ► Tănase (le salvează în DB și le afișează)

eval/  [I] align_shorts.py + score.py  →  cifra pentru pitch
```

**Regula de aur:** fiecare funcție `run(job_dir, settings, force=False)` citește doar fișierul anterior și scrie doar fișierul ei. Asta înseamnă că poți rula `select.py` de 50 de ori cu prompturi diferite, fără să reiei transcrierea.

---

## 2. Fișierele tale

| Fișier | Ce face |
|---|---|
| `backend/app/pipeline/segment.py` | Cuvinte → segmente numerotate S1..Sn |
| `backend/app/pipeline/select.py` | Trimite segmentele la Claude, primește clipurile alese |
| `backend/app/pipeline/prompts/select.md` | Promptul de selecție |
| `backend/app/pipeline/prompts/examples.json` | Exemple few-shot (transcript → short real) |
| `backend/app/pipeline/refine.py` | ID-uri de segmente → timpi exacți, curățenie |
| `eval/align_shorts.py` | Găsește de unde vin shorts-urile reale în episodul lung |
| `eval/score.py` | Cât de mult se potrivesc alegerile noastre cu shorts-urile reale |
| `eval/fixtures/` | Transcripturi de test |

---

## 3. Tehnologii

| Tehnologie | La ce o folosești |
|---|---|
| **SDK-ul `anthropic`** (Python) | Apelurile către Claude |
| **Claude** (`claude-sonnet-5-5` implicit, `claude-haiku-5-5` pentru viteză) | Alege momentele, scrie hook/caption/hashtag-uri |
| **Tool use cu JSON schema** | Forțează răspunsul să fie JSON valid, pe structura noastră |
| **Pydantic** (`schemas.py`) | Validează ce intră și ce iese |
| **rapidfuzz** | Potrivire aproximativă de text pentru alinierea shorts-urilor |
| **pytest** | Teste pe segmentare și rafinare |

Modelul se schimbă din `.env` (`CLAUDE_MODEL`), fără modificări în cod.

---

## 4. Pas cu pas

### 4.1 `segment.py`

**Ce face:** grupează cuvintele din transcript în segmente scurte, numerotate. Segmentele sunt „cărămizile”: LLM-ul nu alege timpi, alege segmente.

**Algoritm:**
- Parcurgi cuvintele în ordine și începi un **segment nou** când:
  - se schimbă vorbitorul, **sau**
  - pauza față de cuvântul anterior e > **0.7 s**, **sau**
  - segmentul curent a depășit **~15 s** (rupi la primul semn de punctuație, dacă există unul aproape).
- Dai ID-uri `S1`, `S2`, ... în ordine.

**Output `segments.json`:**
```json
{"segments": [
  {"id": "S17", "start": 751.2, "end": 758.9, "speaker": "SPK_1", "text": "Deci tu zici că n-ai mințit niciodată?"}
]}
```

**De ce contează:** segmente prea lungi → clipuri imprecise; prea scurte → prompt uriaș și LLM-ul se pierde. Ajustează pragurile după ce vezi primul episod real.

---

### 4.2 `select.py` + `prompts/select.md` — partea cea mai importantă

**Ce face:** trimite segmentele la Claude și primește înapoi cele mai bune clipuri, fiecare ca listă de ID-uri consecutive + texte pentru postare.

**Formatul în care trimiți segmentele** (compact, lizibil pentru model):
```
[S17] (12:31–12:38) SPK_1: Deci tu zici că n-ai mințit niciodată?
[S18] (12:38–12:44) SPK_0: Niciodată. Pe bune.
[S19] (12:44–12:51) SPK_1: Poligraful zice altceva...
```

**Regula critică: LLM-ul NU inventează timpi.** Îi ceri doar ID-uri de segmente. Timpii exacți îi calculezi tu în `refine.py`. Altfel o să primești timestamp-uri care nu există.

**Apelul cu tool use (schiță):**
```python
import anthropic

client = anthropic.Anthropic()  # ia ANTHROPIC_API_KEY din env

SUBMIT_CLIPS_TOOL = {
    "name": "submit_clips",
    "description": "Trimite clipurile alese din episod.",
    "input_schema": {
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
                    },
                    "required": ["segments", "hook", "caption", "hashtags", "reason", "score"],
                },
            }
        },
        "required": ["clips"],
    },
}

response = client.messages.create(
    model=settings.CLAUDE_MODEL,
    max_tokens=4096,
    system=system_prompt,
    tools=[SUBMIT_CLIPS_TOOL],
    tool_choice={"type": "tool", "name": "submit_clips"},  # forțează JSON-ul
    messages=[{"role": "user", "content": segments_text}],
)
tool_use = next(b for b in response.content if b.type == "tool_use")
selection = Selection.model_validate(tool_use.input)
```

**Validare după răspuns:**
- Toate ID-urile există? Sunt **consecutive** (S17, S18, S19 — nu S17, S23)?
- Dacă nu: reîncerci **o dată**, cu eroarea pusă în mesaj („S23 nu e consecutiv cu S17, corectează”). Dacă tot nu merge, arunci candidatul respectiv.

**Episoade lungi (chunking):**
- O oră de episod are ~400 de segmente, ~20k tokeni. Ar încăpea într-un singur apel, dar calitatea scade când modelul trebuie să „țină minte” tot episodul.
- Împarte în bucăți de **~20 de minute, cu 1 minut de suprapunere**. Fiecare bucată propune 4–6 candidați.
- Un **apel final de ranking** primește toți candidații (doar textul lor) și alege top N (`MAX_CLIPS`, implicit 8), fără suprapuneri.
- Bonus: bucățile se pot trimite **în paralel**, ca să scadă timpul total.

**Promptul (`prompts/select.md`) — ce trebuie să conțină:**
1. **Rolul:** „Ești editor de short-form content pentru un show românesc…”
2. **Ce e un clip bun:**
   - durează 15–60 s;
   - **se înțelege fără context** (cine se uită nu a văzut episodul);
   - **agață în primele 2–3 secunde**: o întrebare directă, o replică surprinzătoare, o reacție, o contradicție;
   - are un „payoff”: un răspuns, o poantă, o dezvăluire;
   - pentru Poligraf: invitatul prins cu o minciună, reacția la verdictul poligrafului, întrebările incomode, confesiunile, momentele amuzante sau tensionate.
3. **Ce să evite:** clipuri care încep la mijlocul unei idei, care se termină înainte de poantă, intro/outro, reclame, momente care depind de ceva spus cu 10 minute înainte.
4. **Formatul textelor:** hook ≤ 8 cuvinte, caption ≤ 150 de caractere, 3–6 hashtag-uri relevante, `reason` = o propoziție.
5. **`{{FEW_SHOT_EXAMPLES}}`:** exemple reale (vezi 4.5).
6. **`{{SEGMENTS}}`:** segmentele.

**Iterarea promptului — aici se duce cel mai mult timp, și e normal:**
1. Rulezi pe un episod: `make run VIDEO=... FROM=select`.
2. Citești `selection.json`: ai posta clipurile astea? Se înțeleg singure? Agață?
3. Notezi ce e greșit („alege prea multe momente cu explicații lungi”, „taie înainte de poantă”) și adaugi reguli în prompt.
4. Repeți pe 2–3 episoade diferite, ca să nu optimizezi pentru unul singur.
5. Câmpul `reason` te ajută mult la depanare: vezi *de ce* a ales modelul ceva.

---

### 4.3 `refine.py`

**Ce face:** transformă alegerile din `selection.json` în intervale exacte, curate, în `clips.json`.

**Algoritm:**
1. `start` = startul primului segment, `end` = endul ultimului.
2. **Padding:** −0.25 s la început, +0.4 s la final (să nu se taie respirația sau ultimul cuvânt). Fără să intri în mijlocul cuvântului vecin.
3. **Durată:**
   - < `MIN_CLIP_S` (15 s) → extinzi cu segmente vecine (de preferat după, ca să nu strici hook-ul).
   - > `MAX_CLIP_S` (60 s) → scurtezi de la final, la granița unui segment.
4. **Suprapuneri:** dacă două clipuri se suprapun, păstrezi pe cel cu `score` mai mare.
5. Sortezi după scor și le dai ID-uri `c1`, `c2`, ...

**Output `clips.json`** (contractul `Clips`):
```json
{"clips": [{"id": "c1", "start": 750.95, "end": 789.9, "segments": ["S17","S18","S19"],
            "hook": "A jurat că n-a mințit niciodată", "caption": "...",
            "hashtags": ["#poligraf", "#selly"], "reason": "...", "score": 0.91}]}
```

Scrie teste pytest pentru `refine.py`: e logică pură, ușor de testat, și o greșeală aici strică toate clipurile.

---

### 4.4 `eval/` — cifra pentru pitch

**Ideea:** avem episoade lungi de Poligraf și shorts-urile reale care s-au făcut din ele. Asta e un set de date etichetat gata făcut: știm ce momente au fost considerate bune de oameni.

**`align_shorts.py` — de unde vine fiecare short:**
1. Transcrii shorts-urile (cu `transcribe.py` al lui Mădălin).
2. Pentru fiecare short, iei textul lui și cauți fereastra de cuvinte din transcriptul episodului care se potrivește cel mai bine (`rapidfuzz.fuzz.ratio` / `partial_ratio` pe ferestre glisante de aceeași lungime).
3. Dacă scorul de potrivire e sub prag (de ex. 70), arunci short-ul: e probabil editat, reordonat sau din alt episod.
4. Output `ground_truth.json`: lista de intervale `[start, end]` + scorul potrivirii.

**`score.py` — cât de bine alegem:**
- Pentru fiecare clip prezis, calculezi **IoU** (intersecție / reuniune) cu fiecare interval real. Dacă IoU ≥ 0.3 → „nimerit”.
- **Precision@k:** din primele k clipuri ale noastre, câte sunt nimerite?
- **Recall:** din shorts-urile reale, câte am găsit?
- Afișezi un tabel clar, pe episod și în medie.

**Propoziția de pitch:** *„Pe episoade pe care tool-ul nu le-a văzut, X din primele 8 clipuri alese corespund unor shorts care chiar au fost postate.”*

**Atenție la corectitudine:** episoadele folosite pentru exemplele din prompt **nu** se folosesc la evaluare. Altfel cifra e umflată, iar un juriu atent o să întrebe.

---

### 4.5 Few-shot

Când ai `ground_truth.json` pe câteva episoade, alegi 3–5 perechi bune (fragment de transcript + intervalul care a devenit short + de ce merge) și le pui în `examples.json`. Promptul le include la `{{FEW_SHOT_EXAMPLES}}`. Apoi rulezi `score.py` cu și fără exemple: dacă scorul crește, ai încă o cifră bună pentru pitch.

---

## 5. Legăturile tale cu ceilalți

| Primești | De la cine | Ce |
|---|---|---|
| `transcript.json` | Mădălin | Baza a tot ce faci |
| Contractele | `schemas.py` | Sursa de adevăr pentru formate |
| `ANTHROPIC_API_KEY` | `.env` | Cheia pentru Claude |

| Dai | Cui | Ce |
|---|---|---|
| `clips.json` | Mădălin | Ce intervale să taie |
| `clips.json` | Tănase | Hook, caption, hashtag-uri, `reason` pentru interfață |
| Cifra de evaluare | Toată echipa | Pentru pitch |
| Timpul și costul unui apel | Tănase | Pentru estimarea timpului de procesare din UI |

**Până primești transcriptul real de la Mădălin,** lucrezi pe un fixture: un `transcript.json` mic, inventat dar realist, cu 2 vorbitori, în `eval/fixtures/`. Poți testa tot lanțul `segment → select → refine` fără video și fără GPU.

---

## 6. Ordinea de lucru

1. ☐ Fixture de test în `eval/fixtures/`
2. ☐ `segment.py` + teste
3. ☐ `select.py` cu un prompt simplu → primul `selection.json`
4. ☐ `refine.py` + teste → primul `clips.json`, dat lui Mădălin
5. ☐ Rulare pe transcriptul real de la Mădălin
6. ☐ Chunking + ranking final pentru episoade lungi
7. ☐ Iterarea promptului pe 2–3 episoade
8. ☐ `align_shorts.py` + `score.py` → prima cifră
9. ☐ Few-shot + a doua cifră

## 7. Gata când

- Pe un episod nou, tool-ul alege clipuri pe care le-ai posta și tu.
- Toate clipurile au 15–60 s, nu se suprapun, nu încep și nu se termină în mijlocul unei idei.
- Răspunsul lui Claude e mereu JSON valid (validarea nu pică).
- Ai o cifră de evaluare calculată corect, pe episoade nefolosite în prompt.

## 8. Comenzi utile

```bash
# doar pașii tăi, pe fixture
python -m app.pipeline.run --job-id fixture --from-step segment --to-step refine

# reiei doar selecția după ce schimbi promptul
make run VIDEO=data/test/poligraf_ep1.mp4 FROM=select

# evaluare
python eval/align_shorts.py --source data/jobs/ep1/transcript.json --shorts data/shorts/ep1/
python eval/score.py --pred data/jobs/ep1/clips.json --gt data/jobs/ep1/ground_truth.json

# teste
pytest backend/tests -k "segment or refine"
```

## 9. La pitch

Tu explici **cum gândește tool-ul**: de ce a ales un anumit moment (arăți câmpul `reason`) și cifra de evaluare față de shorts-urile reale. E partea care arată că nu e doar „un ChatGPT care taie video”, ci un sistem măsurat.
