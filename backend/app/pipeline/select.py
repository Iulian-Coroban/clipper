"""
Pasul 4: select.

Responsabil: Persoana 2 (selecție).

Citește: data/jobs/{job_id}/segments.json (app.schemas.Segments)
Scrie: data/jobs/{job_id}/selection.json (app.schemas.Selection)

Trimite transcriptul segmentat la Claude (SDK `anthropic`, settings.claude_model)
folosind promptul din app/pipeline/prompts/select.md, cu few-shot examples din
app/pipeline/prompts/examples.json, pentru a alege cele mai bune momente de
transformat în clipuri verticale.

Dacă selection.json există deja și force=False, pasul este sărit.
"""

from __future__ import annotations

from pathlib import Path

from app.config import Settings
from app.schemas import Selection

PROMPT_PATH = Path(__file__).parent / "prompts" / "select.md"
EXAMPLES_PATH = Path(__file__).parent / "prompts" / "examples.json"


def run(job_dir: Path, settings: Settings, force: bool = False) -> None:
    # TODO: verifică cache (selection.json există și force=False -> return)
    # TODO: citește segments.json (app.schemas.read_json cu Segments)
    # TODO: încarcă PROMPT_PATH și EXAMPLES_PATH, completează {{SEGMENTS}} și {{FEW_SHOT_EXAMPLES}}
    # TODO: apelează Claude (settings.anthropic_api_key, settings.claude_model) cu promptul
    # TODO: parsează răspunsul în Selection (max settings.max_clips clipuri) și scrie-l
    raise NotImplementedError
