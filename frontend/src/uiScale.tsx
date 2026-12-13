import { useState } from "react";

// Mod proiector (text mai mare, implicit) vs. mod normal (laptop).
// Salvat în localStorage, per browser; implicitul rămâne proiectorul.
const STORAGE_KEY = "clipper.uiScale";

type UiScale = "projector" | "normal";

function readScale(): UiScale {
  try {
    return localStorage.getItem(STORAGE_KEY) === "normal" ? "normal" : "projector";
  } catch {
    return "projector";
  }
}

function applyScale(scale: UiScale) {
  if (scale === "normal") {
    document.documentElement.dataset.uiScale = "normal";
  } else {
    delete document.documentElement.dataset.uiScale;
  }
}

/** Apelat o dată în main.tsx, înainte de primul render (fără „flash”). */
export function initUiScale() {
  applyScale(readScale());
}

export function UiScaleToggle() {
  const [scale, setScale] = useState<UiScale>(readScale);
  const projector = scale === "projector";

  function toggle() {
    const next: UiScale = projector ? "normal" : "projector";
    try {
      localStorage.setItem(STORAGE_KEY, next);
    } catch {
      // localStorage indisponibil: se aplică doar în sesiunea curentă.
    }
    applyScale(next);
    setScale(next);
  }

  return (
    <button
      onClick={toggle}
      aria-pressed={projector}
      title="Comută mărimea textului (salvat în acest browser)"
      className="fixed bottom-3 left-3 z-[300] rounded-full border border-white/15 bg-black/60 px-3 py-1 text-xs text-gray-300 backdrop-blur-sm hover:bg-white/10"
    >
      Mod proiector: {projector ? "pornit" : "oprit"}
    </button>
  );
}
