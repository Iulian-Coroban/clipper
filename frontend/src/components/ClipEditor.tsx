import { useRef, useState } from "react";
import type { PointerEvent as ReactPointerEvent } from "react";

export type SubtitleCue = {
  id: number;
  start: number;
  end: number;
  text: string;
  positionX?: number;
  positionY?: number;
};

export type EditableClip = {
  id: string;
  clipLabel?: string;
  hook: string;
  duration: string;
  score: number;
  reason: string;
  caption: string;
  hashtags: string[];
  start: number;
  end: number;
  /** Intervalul generat inițial (din backend); editorul doar taie în el. */
  originalStart?: number;
  originalEnd?: number;
  videoUrl?: string;
  sourceUrl?: string;
  thumbUrl?: string;
  subtitleCues: SubtitleCue[];
};

type Props = {
  clip: EditableClip;
  onClose: () => void;
  /** Respinge cu un Error dacă salvarea eșuează (mesajul e afișat în editor). */
  onSave: (clip: EditableClip) => Promise<void>;
};

// Aceeași limită ca backend-ul (app/api/clips.py: MIN_CLIP_DURATION_S).
const MIN_CLIP_S = 5;
// Sub atât, două momente sunt considerate egale (rotunjiri float).
const EPS_S = 0.05;

type DragMode = "playhead" | "start" | "end";

function clamp(value: number, low: number, high: number) {
  return Math.max(low, Math.min(high, value));
}

/** Timp relativ la clip: 0:03.4 */
function formatClipTime(seconds: number) {
  const safe = Math.max(0, seconds);
  const minutes = Math.floor(safe / 60);
  const rest = safe - minutes * 60;
  return `${minutes}:${rest.toFixed(1).padStart(4, "0")}`;
}

// Hașură pentru zonele tăiate.
const CUT_STYLE = {
  backgroundColor: "rgba(20, 21, 26, 0.85)",
  backgroundImage:
    "repeating-linear-gradient(45deg, rgba(255,255,255,0.10) 0 6px, transparent 6px 12px)",
};

export default function ClipEditor({ clip, onClose, onSave }: Props) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const trackRef = useRef<HTMLDivElement>(null);
  const lastUiUpdateRef = useRef(0);
  // Diferența dintre mâner și pointer la apucare, ca mânerul să nu sară.
  const grabOffsetRef = useRef(0);

  // Capetele clipului generat, fixate la deschiderea editorului.
  const [original] = useState(() => {
    const start = clip.originalStart ?? clip.start;
    const end = clip.originalEnd ?? clip.end;
    return end - start >= MIN_CLIP_S ? { start, end } : { start: clip.start, end: clip.end };
  });
  const span = Math.max(original.end - original.start, 0.001);

  const [edited, setEdited] = useState<EditableClip>(() => {
    // Un clip prelungit cu editorul vechi e adus înapoi în intervalul original.
    let start = clamp(clip.start, original.start, original.end);
    let end = clamp(clip.end, original.start, original.end);
    if (end - start < MIN_CLIP_S) {
      start = original.start;
      end = original.end;
    }
    return {
      ...clip,
      start,
      end,
      hashtags: [...clip.hashtags],
      subtitleCues: clip.subtitleCues.map((cue) => ({ ...cue })),
    };
  });

  const [currentTime, setCurrentTime] = useState(edited.start);
  const [dragMode, setDragMode] = useState<DragMode | null>(null);
  const [playing, setPlaying] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState("");

  // Proxy-ul episodului are timpi absoluți; un mp4 randat începe la clip.start.
  const videoOffset = clip.sourceUrl ? 0 : clip.start;

  const cutStart = edited.start - original.start;
  const cutEnd = original.end - edited.end;
  const newDuration = edited.end - edited.start;

  const atOriginal =
    Math.abs(cutStart) < EPS_S && Math.abs(cutEnd) < EPS_S;
  const dirty =
    Math.abs(edited.start - clip.start) >= EPS_S ||
    Math.abs(edited.end - clip.end) >= EPS_S ||
    edited.hook !== clip.hook ||
    edited.caption !== clip.caption;

  function seekVideo(time: number) {
    if (videoRef.current) {
      videoRef.current.currentTime = Math.max(0, time - videoOffset);
    }
    setCurrentTime(time);
  }

  function timeFromPointer(clientX: number) {
    const rect = trackRef.current?.getBoundingClientRect();
    if (!rect || rect.width === 0) return edited.start;
    const ratio = clamp((clientX - rect.left) / rect.width, 0, 1);
    return original.start + ratio * span;
  }

  function applyDrag(mode: DragMode, time: number) {
    if (mode === "start") {
      const start = clamp(time, original.start, edited.end - MIN_CLIP_S);
      setEdited((previous) => ({ ...previous, start }));
      seekVideo(start);
      return;
    }

    if (mode === "end") {
      const end = clamp(time, edited.start + MIN_CLIP_S, original.end);
      setEdited((previous) => ({ ...previous, end }));
      // Ultimul cadru păstrat, nu primul tăiat.
      seekVideo(Math.max(edited.start, end - 0.04));
      return;
    }

    seekVideo(clamp(time, edited.start, edited.end));
  }

  function beginDrag(event: ReactPointerEvent<HTMLElement>, mode: DragMode) {
    event.preventDefault();
    event.stopPropagation();
    event.currentTarget.setPointerCapture?.(event.pointerId);

    const pointerTime = timeFromPointer(event.clientX);

    if (mode === "playhead") {
      grabOffsetRef.current = 0;
      applyDrag(mode, pointerTime);
    } else {
      videoRef.current?.pause();
      const handleTime = mode === "start" ? edited.start : edited.end;
      grabOffsetRef.current = handleTime - pointerTime;
      seekVideo(mode === "start" ? edited.start : Math.max(edited.start, edited.end - 0.04));
    }

    setDragMode(mode);
  }

  function handlePointerMove(event: ReactPointerEvent<HTMLElement>) {
    if (!dragMode) return;
    applyDrag(dragMode, timeFromPointer(event.clientX) + grabOffsetRef.current);
  }

  function endDrag() {
    setDragMode(null);
  }

  function togglePlayback() {
    const video = videoRef.current;
    if (!video) return;

    if (video.paused) {
      const now = video.currentTime + videoOffset;
      if (now < edited.start - EPS_S || now >= edited.end - EPS_S) {
        seekVideo(edited.start);
      }
      video.play().catch(() => {});
    } else {
      video.pause();
    }
  }

  function handleVideoTimeUpdate() {
    const video = videoRef.current;
    if (!video) return;

    const now = video.currentTime + videoOffset;

    // Redă doar intervalul păstrat: la sfârșit, oprește și revine la început.
    if (!video.paused && now >= edited.end) {
      video.pause();
      seekVideo(edited.start);
      lastUiUpdateRef.current = 0;
      return;
    }

    if (Math.abs(now - lastUiUpdateRef.current) >= 0.1) {
      lastUiUpdateRef.current = now;
      setCurrentTime(now);
    }
  }

  function handleVideoLoaded() {
    seekVideo(edited.start);
  }

  function reset() {
    videoRef.current?.pause();
    setEdited((previous) => ({
      ...previous,
      start: original.start,
      end: original.end,
    }));
    seekVideo(original.start);
  }

  async function handleSave() {
    if (!dirty || saving) return;

    setSaving(true);
    setSaveError("");

    try {
      await onSave(edited);
    } catch (err) {
      setSaveError(
        err instanceof Error ? err.message : "Nu am putut salva modificările."
      );
    } finally {
      setSaving(false);
    }
  }

  const pct = (time: number) => ((time - original.start) / span) * 100;
  const startPct = pct(edited.start);
  const endPct = pct(edited.end);
  const playheadPct = clamp(pct(currentTime), 0, 100);

  return (
    <div
      className="fixed inset-0 z-[200] flex items-center justify-center bg-black/90 p-2 backdrop-blur-sm sm:p-5"
      onClick={onClose}
    >
      <div
        className="flex max-h-[96vh] w-full max-w-[1500px] flex-col overflow-hidden rounded-2xl border border-white/10 bg-[#15161b] shadow-2xl"
        onClick={(event) => event.stopPropagation()}
      >
        {/* Bara de sus */}
        <header className="flex items-center justify-between border-b border-white/10 px-5 py-3">
          <div>
            <p className="text-xs font-semibold uppercase tracking-[0.2em] text-violet-400 normal-ui:text-[10px]">
              CLIPPER / EDITOR
            </p>

            <h2 className="mt-1 text-base font-semibold text-white">
              Clip {edited.clipLabel ?? edited.id}
            </h2>
          </div>

          <button
            onClick={onClose}
            className="rounded-lg px-3 py-2 text-gray-400 hover:bg-white/10 hover:text-white"
          >
            ✕
          </button>
        </header>

        {/* Previzualizare, cronologie și panou de editare */}
        <div className="flex min-h-0 flex-1 flex-row overflow-hidden">
          {/* STÂNGA: Previzualizare video */}
          <section className="flex min-w-0 flex-1 items-center justify-center overflow-y-auto bg-[#0b0c0f] p-4">
            <div className="flex flex-col items-center">
              <div className="relative h-[min(60vh,760px)] normal-ui:h-[min(72vh,760px)] aspect-[9/16] shrink-0 overflow-hidden rounded-xl bg-black">
                <video
                  ref={videoRef}
                  src={edited.sourceUrl ?? edited.videoUrl ?? undefined}
                  playsInline
                  preload="metadata"
                  disablePictureInPicture
                  onLoadedMetadata={handleVideoLoaded}
                  onTimeUpdate={handleVideoTimeUpdate}
                  onPlay={() => setPlaying(true)}
                  onPause={() => setPlaying(false)}
                  className="h-full w-full object-contain"
                />
              </div>

              <div className="mt-3 flex items-center gap-4">
                <button
                  onClick={togglePlayback}
                  className="rounded-full bg-violet-600 px-5 py-2 text-sm font-semibold text-white hover:bg-violet-500"
                >
                  {playing ? "Pauză" : "Redare"}
                </button>

                <span className="font-mono text-sm text-gray-300">
                  {formatClipTime(currentTime - original.start)} /{" "}
                  {formatClipTime(span)}
                </span>
              </div>
            </div>
          </section>

          {/* DREAPTA: Cronologie și panou de editare */}
          <div className="flex w-[800px] shrink-0 flex-col overflow-y-auto border-l border-white/10">
            {/* CRONOLOGIE */}
            <section className="shrink-0 border-b border-white/10 bg-[#101115] px-4 py-4">
              <div className="mb-4">
                <h3 className="text-sm font-semibold text-white">
                  Tăiere clip
                </h3>

                <p className="mt-1 text-xs text-gray-500 normal-ui:text-[11px]">
                  Trage mânerele din stânga și din dreapta ca să tai de la
                  început sau de la final. Zona hașurată se elimină.
                </p>
              </div>

              <div
                ref={trackRef}
                onPointerDown={(event) => beginDrag(event, "playhead")}
                onPointerMove={handlePointerMove}
                onPointerUp={endDrag}
                onPointerCancel={endDrag}
                className="relative h-14 cursor-pointer touch-none select-none overflow-hidden rounded-lg border border-white/10"
              >
                {/* Zona tăiată de la început */}
                <div
                  className="absolute inset-y-0 left-0"
                  style={{ ...CUT_STYLE, width: `${startPct}%` }}
                />

                {/* Zona păstrată */}
                <div
                  className="absolute inset-y-0 border-y-2 border-violet-400 bg-violet-500/35"
                  style={{ left: `${startPct}%`, width: `${endPct - startPct}%` }}
                />

                {/* Zona tăiată de la final */}
                <div
                  className="absolute inset-y-0 right-0"
                  style={{ ...CUT_STYLE, left: `${endPct}%` }}
                />

                {/* Mâner început: stă în interiorul zonei păstrate, nu iese din bară */}
                <div
                  onPointerDown={(event) => beginDrag(event, "start")}
                  className={`absolute inset-y-0 z-20 flex w-4 cursor-ew-resize items-center justify-center rounded-l-md ${
                    dragMode === "start" ? "bg-violet-300" : "bg-violet-400 hover:bg-violet-300"
                  }`}
                  style={{ left: `${startPct}%` }}
                  title="Trage ca să tai de la început"
                >
                  <span className="h-6 w-0.5 rounded bg-violet-900/70" />
                </div>

                {/* Mâner sfârșit */}
                <div
                  onPointerDown={(event) => beginDrag(event, "end")}
                  className={`absolute inset-y-0 z-20 flex w-4 -translate-x-full cursor-ew-resize items-center justify-center rounded-r-md ${
                    dragMode === "end" ? "bg-violet-300" : "bg-violet-400 hover:bg-violet-300"
                  }`}
                  style={{ left: `${endPct}%` }}
                  title="Trage ca să tai de la final"
                >
                  <span className="h-6 w-0.5 rounded bg-violet-900/70" />
                </div>

                {/* Poziția curentă a playerului */}
                <div
                  className="pointer-events-none absolute inset-y-0 z-30 w-0.5 bg-white"
                  style={{ left: `${playheadPct}%` }}
                />
              </div>

              <div className="mt-1 flex justify-between font-mono text-xs text-gray-500 normal-ui:text-[10px]">
                <span>{formatClipTime(0)}</span>
                <span>{formatClipTime(span)}</span>
              </div>

              <p className="mt-3 text-sm text-gray-300">
                Taie{" "}
                <span className="font-semibold text-white">
                  {cutStart.toFixed(1)} s
                </span>{" "}
                de la început ·{" "}
                <span className="font-semibold text-white">
                  {cutEnd.toFixed(1)} s
                </span>{" "}
                de la final · Durată nouă{" "}
                <span className="font-semibold text-violet-200">
                  {newDuration.toFixed(1)} s
                </span>
              </p>

              <div className="mt-3">
                <button
                  onClick={reset}
                  disabled={atOriginal}
                  className="rounded-lg border border-white/15 px-3 py-1.5 text-sm text-gray-300 hover:bg-white/10 disabled:cursor-not-allowed disabled:opacity-40"
                >
                  Resetează
                </button>
              </div>
            </section>

            {/* PANOU DE EDITARE */}
            <aside className="min-h-0 flex-1 bg-[#191a20]">
              <div className="border-b border-white/10 py-3 text-center text-sm font-semibold text-white">
                Detalii clip
              </div>

              <div className="space-y-4 overflow-y-auto p-5">
                <label className="block text-xs text-gray-400">
                  Hook / titlu

                  <input
                    value={edited.hook}
                    onChange={(event) =>
                      setEdited((previous) => ({ ...previous, hook: event.target.value }))
                    }
                    className="mt-2 w-full rounded-lg border border-white/10 bg-[#25262d] p-3 text-sm text-white"
                  />
                </label>

                <label className="block text-xs text-gray-400">
                  Descriere

                  <textarea
                    rows={4}
                    value={edited.caption}
                    onChange={(event) =>
                      setEdited((previous) => ({ ...previous, caption: event.target.value }))
                    }
                    className="mt-2 w-full rounded-lg border border-white/10 bg-[#25262d] p-3 text-sm text-white"
                  />
                </label>
              </div>
            </aside>
          </div>
        </div>

        {/* Bara de jos */}
        <footer className="flex items-center justify-between border-t border-white/10 px-5 py-3">
          <span
            className={`text-xs normal-ui:text-[11px] ${saveError ? "text-red-300" : "text-gray-500"}`}
          >
            {saveError
              ? `Nu am putut salva: ${saveError}`
              : "La salvare, clipul tăiat se re-randează."}
          </span>

          <div className="flex gap-2">
            <button
              onClick={onClose}
              className="rounded-lg border border-white/15 px-4 py-2 text-sm text-gray-300 hover:bg-white/10"
            >
              Anulează
            </button>

            <button
              onClick={handleSave}
              disabled={!dirty || saving}
              className="rounded-lg bg-violet-600 px-5 py-2 text-sm font-semibold text-white hover:bg-violet-500 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {saving ? "Se salvează…" : "Salvează modificările"}
            </button>
          </div>
        </footer>
      </div>
    </div>
  );
}
