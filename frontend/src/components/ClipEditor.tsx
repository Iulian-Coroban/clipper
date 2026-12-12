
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

type DragMode =
  | { type: "playhead" }
  | { type: "start" }
  | { type: "end" }
  | {
      type: "subtitle";
      id: number;
      originalStart: number;
      originalEnd: number;
    }
  | {
      type: "subtitle-start";
      id: number;
      originalStart: number;
      originalEnd: number;
    }
  | {
      type: "subtitle-end";
      id: number;
      originalStart: number;
      originalEnd: number;
    };

const DEFAULT_X = 50;
const DEFAULT_Y = 82;
const MIN_SUBTITLE_DURATION = 0.2;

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
  const [selectedSubtitle, setSelectedSubtitle] = useState<number | null>(null);
  const [dragMode, setDragMode] = useState<DragMode | null>(null);
  const [previewDragId, setPreviewDragId] = useState<number | null>(null);
  const [playing, setPlaying] = useState(false);
  const [activeTab, setActiveTab] = useState<"subtitles" | "details">(
    "subtitles"
  );

  const duration = Math.max(videoDuration, edited.end, 1);

  const selectedCue = edited.subtitleCues.find(
    (cue) => cue.id === selectedSubtitle
  );

  const activeSubtitle = edited.subtitleCues.find(
    (cue) => currentTime >= cue.start && currentTime <= cue.end
  );

  function getPositionX(cue: SubtitleCue) {
    return cue.positionX ?? DEFAULT_X;
  }

  function getPositionY(cue: SubtitleCue) {
    return cue.positionY ?? DEFAULT_Y;
  }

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
      return;
    }

    if (dragMode.type === "subtitle") {
      const cueDuration = dragMode.originalEnd - dragMode.originalStart;

      const nextStart = Math.max(
        0,
        Math.min(duration - cueDuration, time - cueDuration / 2)
      );

      setEdited((previous) => ({
        ...previous,
        subtitleCues: previous.subtitleCues.map((cue) =>
          cue.id === dragMode.id
            ? {
                ...cue,
                start: nextStart,
                end: nextStart + cueDuration,
              }
            : cue
        ),
      }));

      return;
    }

    if (dragMode.type === "subtitle-start") {
      const nextStart = Math.max(
        0,
        Math.min(time, dragMode.originalEnd - MIN_SUBTITLE_DURATION)
      );

      setEdited((previous) => ({
        ...previous,
        subtitleCues: previous.subtitleCues.map((cue) =>
          cue.id === dragMode.id
            ? { ...cue, start: nextStart }
            : cue
        ),
      }));

      return;
    }

    if (dragMode.type === "subtitle-end") {
      const nextEnd = Math.min(
        duration,
        Math.max(
          time,
          dragMode.originalStart + MIN_SUBTITLE_DURATION
        )
      );

      setEdited((previous) => ({
        ...previous,
        subtitleCues: previous.subtitleCues.map((cue) =>
          cue.id === dragMode.id
            ? { ...cue, end: nextEnd }
            : cue
        ),
      }));
    }
  }

  function updateSubtitle(
    id: number,
    field: keyof SubtitleCue,
    value: string | number
  ) {
    setEdited((previous) => ({
      ...previous,
      subtitleCues: previous.subtitleCues.map((cue) =>
        cue.id === id ? { ...cue, [field]: value } : cue
      ),
    }));
  }

  function handleSubtitlePositionDown(
    event: ReactPointerEvent<HTMLSpanElement>,
    cue: SubtitleCue
  ) {
    event.preventDefault();
    event.stopPropagation();

    setSelectedSubtitle(cue.id);
    setActiveTab("subtitles");
    setPreviewDragId(cue.id);

    event.currentTarget.setPointerCapture(event.pointerId);
  }

  function handleSubtitlePositionMove(
    event: ReactPointerEvent<HTMLSpanElement>,
    cueId: number
  ) {
    if (previewDragId !== cueId) return;

    const rect = previewRef.current?.getBoundingClientRect();

    if (!rect) return;

    const x = Math.max(
      0,
      Math.min(100, ((event.clientX - rect.left) / rect.width) * 100)
    );

    const y = Math.max(
      0,
      Math.min(100, ((event.clientY - rect.top) / rect.height) * 100)
    );

    setEdited((previous) => ({
      ...previous,
      subtitleCues: previous.subtitleCues.map((cue) =>
        cue.id === cueId
          ? { ...cue, positionX: x, positionY: y }
          : cue
      ),
    }));
  }

  function applyPositionToAll() {
    if (!selectedCue) return;

    const x = getPositionX(selectedCue);
    const y = getPositionY(selectedCue);

    setEdited((previous) => ({
      ...previous,
      subtitleCues: previous.subtitleCues.map((cue) => ({
        ...cue,
        positionX: x,
        positionY: y,
      })),
    }));
  }

  function addSubtitle() {
    const start = Math.min(currentTime, Math.max(0, duration - 1));

    const newCue: SubtitleCue = {
      id: Date.now(),
      start: Math.max(0, start),
      end: Math.min(duration, Math.max(0, start) + 3),
      text: "Subtitrare nouă",
      positionX: DEFAULT_X,
      positionY: DEFAULT_Y,
    };

    setEdited((previous) => ({
      ...previous,
      subtitleCues: [...previous.subtitleCues, newCue],
    }));

    setSelectedSubtitle(newCue.id);
    setActiveTab("subtitles");
  }

  function removeSubtitle(id: number) {
    setEdited((previous) => ({
      ...previous,
      subtitleCues: previous.subtitleCues.filter(
        (cue) => cue.id !== id
      ),
    }));

    setSelectedSubtitle(null);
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

                {activeSubtitle && (
                  <span
                    role="button"
                    tabIndex={0}
                    onPointerDown={(event) =>
                      handleSubtitlePositionDown(event, activeSubtitle)
                    }
                    onPointerMove={(event) =>
                      handleSubtitlePositionMove(
                        event,
                        activeSubtitle.id
                      )
                    }
                    onPointerUp={() => setPreviewDragId(null)}
                    onPointerCancel={() => setPreviewDragId(null)}
                    onClick={() => {
                      setSelectedSubtitle(activeSubtitle.id);
                      setActiveTab("subtitles");
                    }}
                    title="Trage pentru a repoziționa subtitrarea"
                    className={`absolute z-10 max-w-[90%] -translate-x-1/2 -translate-y-1/2 cursor-move touch-none select-none rounded bg-black/70 px-2 py-1 text-center text-lg font-extrabold text-white [text-shadow:1px_1px_3px_black] ${
                      selectedSubtitle === activeSubtitle.id
                        ? "outline outline-2 outline-violet-400"
                        : ""
                    }`}
                    style={{
                      left: `${getPositionX(activeSubtitle)}%`,
                      top: `${getPositionY(activeSubtitle)}%`,
                    }}
                  >
                    {activeSubtitle.text}
                  </span>
                )}
              </div>

              <p className="mt-2 text-[10px] text-gray-500">
                Trage subtitrarea în previzualizare pentru a-i schimba poziția.
              </p>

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
              <div className="mb-4 flex items-center justify-between">
                <div>
                  <h3 className="text-sm font-semibold text-white">
                    Cronologie
                  </h3>

                  <p className="mt-1 text-[11px] text-gray-500">
                    Trage marginile pentru a ajusta clipul și subtitrările.
                  </p>
                </div>

                <button
                  onClick={addSubtitle}
                  className="rounded-lg border border-violet-500/40 px-3 py-2 text-xs font-medium text-violet-300 hover:bg-violet-500/10"
                >
                  + Subtitrare
                </button>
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

                {/* Pista subtitrări */}
                <div className="relative h-12 rounded-lg border border-white/10 bg-[#24252c]">
                  {edited.subtitleCues.map((cue) => {
                    const left = (cue.start / duration) * 100;
                    const width = ((cue.end - cue.start) / duration) * 100;
                    const selected = selectedSubtitle === cue.id;

                    return (
                      <div
                        key={cue.id}
                        className={`absolute top-1 bottom-1 rounded border ${
                          selected
                            ? "border-amber-300 bg-amber-400/30"
                            : "border-emerald-400/60 bg-emerald-500/20"
                        }`}
                        style={{
                          left: `${left}%`,
                          width: `${Math.max(width, 1)}%`,
                        }}
                      >
                        {/* Mută subtitrarea */}
                        <button
                          onPointerDown={(event) => {
                            setSelectedSubtitle(cue.id);

                            beginDrag(event, {
                              type: "subtitle",
                              id: cue.id,
                              originalStart: cue.start,
                              originalEnd: cue.end,
                            });
                          }}
                          onClick={() => {
                            setSelectedSubtitle(cue.id);
                            setActiveTab("subtitles");
                          }}
                          title={cue.text}
                          className="absolute inset-0 w-full overflow-hidden px-3 text-left text-[10px] text-amber-100"
                        >
                          <span className="block truncate">
                            {cue.text}
                          </span>
                        </button>

                        {/* Modifică începutul subtitrării */}
                        <div
                          onPointerDown={(event) => {
                            setSelectedSubtitle(cue.id);

                            beginDrag(event, {
                              type: "subtitle-start",
                              id: cue.id,
                              originalStart: cue.start,
                              originalEnd: cue.end,
                            });
                          }}
                          className="absolute left-0 top-0 z-20 h-full w-2 cursor-ew-resize rounded-l bg-amber-300 hover:bg-white"
                          title="Modifică începutul subtitrării"
                        />

                        {/* Modifică sfârșitul subtitrării */}
                        <div
                          onPointerDown={(event) => {
                            setSelectedSubtitle(cue.id);

                            beginDrag(event, {
                              type: "subtitle-end",
                              id: cue.id,
                              originalStart: cue.start,
                              originalEnd: cue.end,
                            });
                          }}
                          className="absolute right-0 top-0 z-20 h-full w-2 cursor-ew-resize rounded-r bg-amber-300 hover:bg-white"
                          title="Modifică sfârșitul subtitrării"
                        />
                      </div>
                    );
                  })}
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

                <span>
                  {edited.subtitleCues.length} linii de subtitrare
                </span>

                <span>Linia albă = poziția curentă</span>
              </div>
            </section>

            {/* PANOU DE EDITARE */}
            <aside className="min-h-0 flex-1 bg-[#191a20]">
              <div className="flex border-b border-white/10">
                <button
                  onClick={() => setActiveTab("subtitles")}
                  className={`flex-1 py-3 text-sm ${
                    activeTab === "subtitles"
                      ? "border-b-2 border-violet-500 text-white"
                      : "text-gray-500"
                  }`}
                >
                  Subtitrări
                </button>

                <button
                  onClick={() => setActiveTab("details")}
                  className={`flex-1 py-3 text-sm ${
                    activeTab === "details"
                      ? "border-b-2 border-violet-500 text-white"
                      : "text-gray-500"
                  }`}
                >
                  Detalii clip
                </button>
              </div>

              <div className="space-y-4 overflow-y-auto p-5">
                {activeTab === "subtitles" ? (
                  selectedCue ? (
                    <>
                      <div>
                        <label className="text-xs text-gray-400">
                          Textul subtitrării
                        </label>

                        <textarea
                          rows={3}
                          value={selectedCue.text}
                          onChange={(event) =>
                            updateSubtitle(
                              selectedCue.id,
                              "text",
                              event.target.value
                            )
                          }
                          className="mt-2 w-full rounded-lg border border-white/10 bg-[#25262d] p-3 text-sm text-white outline-none focus:border-violet-500"
                        />
                      </div>

                      <div className="grid grid-cols-2 gap-3">
                        <label className="text-xs text-gray-400">
                          Început (secunde)

                          <input
                            type="number"
                            min="0"
                            step="0.1"
                            value={selectedCue.start}
                            onChange={(event) =>
                              updateSubtitle(
                                selectedCue.id,
                                "start",
                                Number(event.target.value)
                              )
                            }
                            className="mt-2 w-full rounded-lg border border-white/10 bg-[#25262d] p-2 text-white"
                          />
                        </label>

                        <label className="text-xs text-gray-400">
                          Sfârșit (secunde)

                          <input
                            type="number"
                            min="0"
                            step="0.1"
                            value={selectedCue.end}
                            onChange={(event) =>
                              updateSubtitle(
                                selectedCue.id,
                                "end",
                                Number(event.target.value)
                              )
                            }
                            className="mt-2 w-full rounded-lg border border-white/10 bg-[#25262d] p-2 text-white"
                          />
                        </label>
                      </div>

                      {/* Poziționarea subtitrării */}
                      <div className="rounded-xl border border-white/10 bg-[#202127] p-4">
                        <h3 className="text-sm font-semibold text-white">
                          Poziția subtitrării
                        </h3>

                        <p className="mt-1 text-[11px] text-gray-500">
                          Trage textul în previzualizare sau folosește comenzile de mai jos.
                        </p>

                        <label className="mt-4 block text-xs text-gray-300">
                          Orizontal: {Math.round(getPositionX(selectedCue))}%

                          <input
                            type="range"
                            min="0"
                            max="100"
                            value={getPositionX(selectedCue)}
                            onChange={(event) =>
                              updateSubtitle(
                                selectedCue.id,
                                "positionX",
                                Number(event.target.value)
                              )
                            }
                            className="mt-2 w-full accent-violet-500"
                          />
                        </label>

                        <label className="mt-4 block text-xs text-gray-300">
                          Vertical: {Math.round(getPositionY(selectedCue))}%

                          <input
                            type="range"
                            min="0"
                            max="100"
                            value={getPositionY(selectedCue)}
                            onChange={(event) =>
                              updateSubtitle(
                                selectedCue.id,
                                "positionY",
                                Number(event.target.value)
                              )
                            }
                            className="mt-2 w-full accent-violet-500"
                          />
                        </label>

                        <button
                          onClick={applyPositionToAll}
                          className="mt-4 w-full rounded-lg border border-violet-500/40 py-2 text-xs font-medium text-violet-300 hover:bg-violet-500/10"
                        >
                          Aplică poziția tuturor subtitrărilor
                        </button>
                      </div>

                      <button
                        onClick={() => removeSubtitle(selectedCue.id)}
                        className="w-full rounded-lg border border-red-500/30 py-2 text-sm text-red-400 hover:bg-red-500/10"
                      >
                        Șterge subtitrarea
                      </button>
                    </>
                  ) : (
                    <div className="py-8 text-center">
                      <p className="text-sm text-gray-400">
                        Selectează o subtitrare din cronologie pentru a o edita.
                      </p>

                      <button
                        onClick={addSubtitle}
                        className="mt-4 rounded-lg bg-violet-600 px-4 py-2 text-sm text-white hover:bg-violet-500"
                      >
                        + Adaugă subtitrare
                      </button>
                    </div>
                  )
                ) : (
                  <>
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

                    <label className="block text-xs text-gray-400">
                      Hashtag-uri

                      <input
                        value={edited.hashtags.join(", ")}
                        onChange={(event) =>
                          updateField(
                            "hashtags",
                            event.target.value
                              .split(",")
                              .map((tag) => tag.trim().replace(/^#/, ""))
                              .filter(Boolean)
                          )
                        }
                        placeholder="motivație, succes, mentalitate"
                        className="mt-2 w-full rounded-lg border border-white/10 bg-[#25262d] p-3 text-sm text-white"
                      />
                    </label>
                  </>
                )}
              </div>
            </aside>
          </div>
        </div>

        {/* Bara de jos */}
        <footer className="flex items-center justify-between border-t border-white/10 px-5 py-3">
          <span className="text-[11px] text-gray-500">
            Modificările clipului se salvează în backend. Editările subtitrărilor și hashtag-urilor sunt locale.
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
