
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
  videoUrl?: string;
  sourceUrl?: string;
  thumbUrl?: string;
  subtitleCues: SubtitleCue[];
};

type Props = {
  clip: EditableClip;
  onClose: () => void;
  onSave: (clip: EditableClip) => void;
};

type DragMode = { type: "playhead" } | { type: "start" } | { type: "end" };

export default function ClipEditor({ clip, onClose, onSave }: Props) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const lastUiUpdateRef = useRef(0);
  const timelineRef = useRef<HTMLDivElement>(null);
  const previewRef = useRef<HTMLDivElement>(null);

  const [edited, setEdited] = useState<EditableClip>(() => ({
    ...clip,
    hashtags: [...clip.hashtags],
    subtitleCues: clip.subtitleCues.map((cue) => ({ ...cue })),
  }));

  const [videoDuration, setVideoDuration] = useState(60);
  const [currentTime, setCurrentTime] = useState(clip.start);
  const [dragMode, setDragMode] = useState<DragMode | null>(null);
  const [playing, setPlaying] = useState(false);

  const duration = Math.max(videoDuration, edited.end, 1);

  function updateField<K extends keyof EditableClip>(
    field: K,
    value: EditableClip[K]
  ) {
    setEdited((previous) => ({
      ...previous,
      [field]: value,
    }));
  }

  function seekTo(time: number) {
    const safeTime = Math.max(0, Math.min(duration, time));

    if (videoRef.current) {
      videoRef.current.currentTime = safeTime;
    }

    setCurrentTime(safeTime);
  }

  function getTimeFromPointer(clientX: number) {
    const rect = timelineRef.current?.getBoundingClientRect();

    if (!rect) return 0;

    const percentage = Math.max(
      0,
      Math.min(1, (clientX - rect.left) / rect.width)
    );

    return percentage * duration;
  }

  function beginDrag(event: ReactPointerEvent, mode: DragMode) {
    event.preventDefault();
    event.stopPropagation();

    const target = event.currentTarget as HTMLElement;

    if (target.setPointerCapture) {
      target.setPointerCapture(event.pointerId);
    }

    setDragMode(mode);
  }

  function handleTimelineMove(event: ReactPointerEvent<HTMLDivElement>) {
    if (!dragMode) return;

    const time = getTimeFromPointer(event.clientX);

    if (dragMode.type === "playhead") {
      seekTo(time);
      return;
    }

    if (dragMode.type === "start") {
      const nextStart = Math.min(time, edited.end - 0.5);
      updateField("start", Math.max(0, nextStart));
      return;
    }

    if (dragMode.type === "end") {
      const nextEnd = Math.max(time, edited.start + 0.5);
      updateField("end", Math.min(duration, nextEnd));
    }
  }

  function togglePlayback() {
    const video = videoRef.current;

    if (!video) return;

    if (video.paused) {
      if (
        video.currentTime < edited.start ||
        video.currentTime >= edited.end
      ) {
        video.currentTime = edited.start;
      }

      video.play().catch(() => {});
    } else {
      video.pause();
    }
  }

  function handleVideoTimeUpdate() {
    const video = videoRef.current;

    if (!video) return;

    if (video.currentTime >= edited.end) {
      video.pause();
      video.currentTime = edited.start;
      setPlaying(false);
      setCurrentTime(edited.start);
      lastUiUpdateRef.current = 0;
      return;
    }

    const now = video.currentTime;

    if (Math.abs(now - lastUiUpdateRef.current) >= 0.15) {
      lastUiUpdateRef.current = now;
      setCurrentTime(now);
    }
  }

  function handleVideoLoaded() {
    const video = videoRef.current;

    if (!video) return;

    if (Number.isFinite(video.duration)) {
      setVideoDuration(video.duration);
    }

    video.currentTime = edited.start;
    setCurrentTime(edited.start);
  }

  const playheadPosition = (currentTime / duration) * 100;
  const clipLeft = (edited.start / duration) * 100;
  const clipWidth = ((edited.end - edited.start) / duration) * 100;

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
            <p className="text-[10px] font-semibold uppercase tracking-[0.2em] text-violet-400">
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
          <section className="flex min-w-0 flex-1 items-center justify-center bg-[#0b0c0f] p-4">
            <div className="flex flex-col items-center">
              <div
                ref={previewRef}
                className="relative h-[min(72vh,760px)] aspect-[9/16] shrink-0 overflow-hidden rounded-xl bg-black"
              >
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

                <span className="font-mono text-xs text-gray-400">
                  {currentTime.toFixed(1)}s / {duration.toFixed(1)}s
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
                  Cronologie
                </h3>

                <p className="mt-1 text-[11px] text-gray-500">
                  Trage marginile pentru a ajusta clipul.
                </p>
              </div>

              <div className="mb-2 flex justify-between text-[10px] text-gray-500">
                <span>0s</span>
                <span>{(duration * 0.25).toFixed(0)}s</span>
                <span>{(duration * 0.5).toFixed(0)}s</span>
                <span>{(duration * 0.75).toFixed(0)}s</span>
                <span>{duration.toFixed(0)}s</span>
              </div>

              <div
                ref={timelineRef}
                onPointerMove={handleTimelineMove}
                onPointerUp={() => setDragMode(null)}
                onPointerCancel={() => setDragMode(null)}
                className="relative touch-none select-none space-y-3 pb-2"
              >
                {/* Pista video */}
                <div
                  className="relative h-12 cursor-crosshair rounded-lg border border-white/10 bg-[#24252c]"
                  onPointerDown={(event) => {
                    const time = getTimeFromPointer(event.clientX);
                    seekTo(time);
                    beginDrag(event, { type: "playhead" });
                  }}
                >
                  <div
                    className="absolute inset-y-0 left-0 rounded-l-lg bg-black/55"
                    style={{ width: `${clipLeft}%` }}
                  />

                  <div
                    className="absolute inset-y-0 right-0 rounded-r-lg bg-black/55"
                    style={{ left: `${clipLeft + clipWidth}%` }}
                  />

                  <div
                    className="absolute inset-y-0 rounded border-2 border-violet-400 bg-violet-500/20"
                    style={{
                      left: `${clipLeft}%`,
                      width: `${clipWidth}%`,
                    }}
                  >
                    <div className="absolute inset-0 flex items-center justify-center overflow-hidden text-[10px] font-semibold text-violet-200">
                      CLIP VIDEO
                    </div>
                  </div>

                  {/* Mâner început clip */}
                  <div
                    onPointerDown={(event) =>
                      beginDrag(event, { type: "start" })
                    }
                    className="absolute inset-y-0 z-20 w-3 cursor-ew-resize rounded-l bg-violet-400"
                    style={{ left: `calc(${clipLeft}% - 5px)` }}
                    title="Trage pentru a modifica începutul clipului"
                  />

                  {/* Mâner sfârșit clip */}
                  <div
                    onPointerDown={(event) =>
                      beginDrag(event, { type: "end" })
                    }
                    className="absolute inset-y-0 z-20 w-3 cursor-ew-resize rounded-r bg-violet-400"
                    style={{
                      left: `calc(${clipLeft + clipWidth}% - 7px)`,
                    }}
                    title="Trage pentru a modifica sfârșitul clipului"
                  />
                </div>

                {/* Indicator poziție curentă */}
                <div
                  className="pointer-events-none absolute bottom-0 top-0 z-30 w-px bg-white"
                  style={{ left: `${playheadPosition}%` }}
                >
                  <div className="absolute -left-[4px] top-0 h-2 w-2 rounded-full bg-white" />
                </div>
              </div>

              <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-[11px] text-gray-500">
                <span>
                  Clip: {edited.start.toFixed(1)}s – {edited.end.toFixed(1)}s
                </span>

                <span>Linia albă = poziția curentă</span>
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
                      updateField("hook", event.target.value)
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
                      updateField("caption", event.target.value)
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
          <span className="text-[11px] text-gray-500">
            Modificările clipului se salvează în backend.
          </span>

          <div className="flex gap-2">
            <button
              onClick={onClose}
              className="rounded-lg border border-white/15 px-4 py-2 text-sm text-gray-300 hover:bg-white/10"
            >
              Anulează
            </button>

            <button
              onClick={() => onSave(edited)}
              className="rounded-lg bg-violet-600 px-5 py-2 text-sm font-semibold text-white hover:bg-violet-500"
            >
              Salvează modificările
            </button>
          </div>
        </footer>
      </div>
    </div>
  );
}
