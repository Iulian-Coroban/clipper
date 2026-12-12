<!-- TODO: rescrie/ajustează promptul pe măsură ce testați selecția pe episoade reale -->

# Rol

<!-- TODO: descrie rolul lui Claude: editor video care alege cele mai bune momente
     dintr-un podcast/interviu în română pentru clipuri verticale TikTok/Reels/Shorts -->

# Context

Transcriptul de mai jos este segmentat pe fraze, cu id, interval de timp și
vorbitor. Alege cele mai bune momente pentru clipuri scurte, autonome și
captivante.

# Transcript segmentat

{{SEGMENTS}}

# Exemple (few-shot)

{{FEW_SHOT_EXAMPLES}}

# Cerințe pentru fiecare clip selectat

<!-- TODO: detaliază criteriile de selecție: moment cu punch-line/revelație/conflict,
     durată potrivită (vezi MIN_CLIP_S/MAX_CLIP_S), hook puternic în primele secunde -->

- `segments`: lista de id-uri de segmente consecutive care formează clipul
- `hook`: prima propoziție care apare pe ecran, să atragă atenția
- `caption`: descrierea clipului pentru platformă
- `hashtags`: listă de hashtag-uri relevante
- `reason`: de ce acest moment funcționează ca clip
- `score`: scor 0-1 de cât de bun e clipul

# Format răspuns

<!-- TODO: specifică explicit formatul JSON cerut (vezi app.schemas.Selection) -->
