import ClipEditor, {
  type EditableClip,
} from "../components/ClipEditor";
import { useEffect, useRef, useState } from "react";
import { useLocation, useNavigate, useParams } from "react-router-dom";
import {
  getJob,
  getJobClips,
  mediaFingerprint,
  resolveMediaUrl,
  updateClip,
  type ApiClip,
} from "../api";


function formatHashtag(tag: string) {
  return tag.startsWith("#") ? tag : `#${tag}`;
}

function recommendationLabel(score: number): string | null {
  if (score >= 0.7) return "Recomandare puternică";
  if (score >= 0.5) return "Recomandare bună";
  return null;
}

function formatDuration(seconds: number) {
  const safeSeconds = Math.max(0, Math.floor(seconds));
  const minutes = Math.floor(safeSeconds / 60);
  const remaining = safeSeconds % 60;

  return `${String(minutes).padStart(2, "0")}:${String(
    remaining
  ).padStart(2, "0")}`;
}

function mapApiClip(clip: ApiClip): EditableClip {
  return {
    id: clip.id,
    clipLabel: clip.clip_id,
    hook: clip.hook ?? "",
    duration: formatDuration(clip.end - clip.start),
    score: clip.score ?? 0,
    reason: clip.reason ?? "",
    caption: clip.caption ?? "",
    hashtags: clip.hashtags ?? [],
    start: clip.start,
    end: clip.end,
    originalStart: clip.original_start ?? undefined,
    originalEnd: clip.original_end ?? undefined,
    videoUrl: resolveMediaUrl(clip.video_url),
    sourceUrl: resolveMediaUrl(clip.source_url),
    thumbUrl: resolveMediaUrl(clip.thumb_url),
    subtitleCues: [],
  };
}

// Re-randarea rulează reframe -> subtitles -> render pentru tot jobul
// (app.worker.rerender_clip), deci poate dura câteva minute.
const RERENDER_POLL_MS = 3000;
const RERENDER_TIMEOUT_MS = 15 * 60 * 1000;

function withCacheBust(url: string | undefined, token: number) {
  if (!url) return url;
  return `${url}${url.includes("?") ? "&" : "?"}r=${token}`;
}

function wait(ms: number) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function ClipPreview({
  clip,
  onClick,
}: {
  clip: EditableClip;
  onClick: () => void;
}) {
  const videoRef = useState<HTMLVideoElement | null>(null);

  const videoUrl = clip.videoUrl ?? clip.sourceUrl;
  const previewStart = clip.videoUrl ? 0 : clip.start;
  const previewEnd = clip.videoUrl
    ? clip.end - clip.start
    : clip.end;

  return (
    <div
      role="button"
      tabIndex={0}
      onClick={onClick}
      onKeyDown={(event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          onClick();
        }
      }}
      onMouseEnter={() => {
        const video = videoRef[0];
        if (!video) return;

        video.currentTime = previewStart;
        video.play().catch(() => {});
      }}
      onMouseLeave={() => {
        const video = videoRef[0];

        if (video) {
          video.pause();
          video.currentTime = previewStart;
        }
      }}
      className="group relative aspect-[9/16] cursor-pointer overflow-hidden bg-black"
    >
      {videoUrl ? (
        <video
          ref={(element) => {
            videoRef[1](element);
          }}
          src={videoUrl}
          poster={clip.thumbUrl}
          muted
          playsInline
          preload="none"
          onTimeUpdate={(event) => {
            const video = event.currentTarget;

            if (video.currentTime >= previewEnd) {
              video.pause();
              video.currentTime = previewStart;
            }
          }}
          className="h-full w-full object-cover"
        />
      ) : (
        <div className="flex h-full items-center justify-center px-5 text-center text-sm text-gray-500">
          Previzualizarea video nu este disponibilă.
        </div>
      )}

      <div className="pointer-events-none absolute inset-0 flex items-center justify-center bg-black/20 transition group-hover:bg-black/5">
        <div className="flex h-14 w-14 items-center justify-center rounded-full border border-white/30 bg-black/40 text-xl text-white backdrop-blur-sm transition group-hover:scale-110 group-hover:bg-violet-600">
          ▶
        </div>
      </div>

      <span className="absolute bottom-3 left-3 rounded bg-black/60 px-2 py-1 text-xs text-white">
        Previzualizare · Clip {clip.clipLabel ?? clip.id}
      </span>
    </div>
  );
}

export default function Results() {
  const location = useLocation();
  const navigate = useNavigate();

  const { jobId: routeJobId } = useParams<{ jobId: string }>();

  const jobId = routeJobId ?? (location.state?.jobId as string | undefined);
  const fileName = location.state?.fileName as string | undefined;
  const jobError = location.state?.jobError as string | null | undefined;

  const [clips, setClips] = useState<EditableClip[]>([]);
  const [editingClip, setEditingClip] = useState<EditableClip | null>(null);
  const [selectedClip, setSelectedClip] = useState<EditableClip | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [saveMessage, setSaveMessage] = useState("");
  const [rendering, setRendering] = useState<Record<string, boolean>>({});
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  useEffect(() => {
    if (!jobId) {
      navigate("/", { replace: true });
      return;
    }

    let active = true;

    async function loadClips() {
      try {
        setLoading(true);
        setError("");

        const response = await getJobClips(jobId!);

        if (!active) return;

        setClips(response.clips.map(mapApiClip));
      } catch (err) {
        if (active) {
          setError(
            err instanceof Error
              ? err.message
              : "Nu am putut încărca clipurile."
          );
        }
      } finally {
        if (active) setLoading(false);
      }
    }

    void loadClips();

    return () => {
      active = false;
    };
  }, [jobId, navigate]);

  async function waitForRerender(
    clipId: string,
    videoUrl: string | undefined,
    before: string | null,
    errorBefore: string | null | undefined
  ): Promise<"done" | "failed" | "timeout"> {
    const deadline = Date.now() + RERENDER_TIMEOUT_MS;
    // Worker-ul golește job.error și șterge mp4-ul vechi când pornește
    // re-randarea. După ce am văzut oricare dintre ele, orice eroare e nouă,
    // chiar dacă are același text ca una de dinainte.
    let workerStarted = false;

    while (Date.now() < deadline && mountedRef.current) {
      await wait(RERENDER_POLL_MS);

      try {
        if (videoUrl) {
          const now = await mediaFingerprint(videoUrl);
          if (now && now !== before) {
            // Thumbnail-ul (.jpg) se scrie imediat după mp4.
            await wait(1500);
            return "done";
          }
          if (!now) workerStarted = true;
        } else {
          // Clipul nu avea încă un mp4: așteptăm să apară în /clips.
          const response = await getJobClips(jobId!);
          const fresh = response.clips.find((c) => c.id === clipId);
          if (fresh?.video_url) return "done";
        }

        const job = await getJob(jobId!);
        if (!job.error) workerStarted = true;
        else if (workerStarted || job.error !== errorBefore) return "failed";
      } catch {
        // Eroare temporară de rețea: mai încercăm.
      }
    }

    return "timeout";
  }

  async function handleSave(updatedClip: EditableClip) {
    setSaveMessage("");

    const original = clips.find((c) => c.id === updatedClip.id);
    const timesChanged =
      !original ||
      original.start !== updatedClip.start ||
      original.end !== updatedClip.end;
    const label = updatedClip.clipLabel ?? updatedClip.id;

    // Amprenta mp4-ului vechi și eroarea jobului, înainte de PATCH, ca să
    // știm când a apărut clipul nou (sau dacă re-randarea a eșuat).
    let before: string | null = null;
    let errorBefore: string | null | undefined = null;
    if (timesChanged) {
      try {
        if (original?.videoUrl) before = await mediaFingerprint(original.videoUrl);
        errorBefore = (await getJob(jobId!)).error;
      } catch {
        // Doar pentru detecția stării; salvarea merge oricum.
      }
    }

    // Erorile de PATCH (ex. 400 pe durată) ajung în editor, care rămâne deschis.
    const saved = mapApiClip(
      await updateClip(updatedClip.id, {
        start: updatedClip.start,
        end: updatedClip.end,
        hook: updatedClip.hook,
        caption: updatedClip.caption,
      })
    );

    setClips((previous) =>
      previous.map((clip) => (clip.id === saved.id ? saved : clip))
    );
    setEditingClip(null);

    if (!timesChanged) {
      setSaveMessage(`Clipul ${label} a fost salvat.`);
      return;
    }

    setRendering((previous) => ({ ...previous, [saved.id]: true }));
    setSaveMessage(
      `Clipul ${label} se re-randează (${(saved.end - saved.start).toFixed(1)} s)… poate dura câteva minute.`
    );

    const outcome = await waitForRerender(
      saved.id,
      original?.videoUrl,
      before,
      errorBefore
    );

    if (!mountedRef.current) return;

    setRendering((previous) => {
      const next = { ...previous };
      delete next[saved.id];
      return next;
    });

    if (outcome === "failed") {
      setSaveMessage(`Re-randarea clipului ${label} a eșuat. Verifică worker-ul.`);
      return;
    }

    if (outcome === "timeout") {
      setSaveMessage(
        `Re-randarea clipului ${label} durează neobișnuit de mult. Reîncarcă pagina mai târziu.`
      );
      return;
    }

    // Reîncarcă clipul din backend, cu URL-uri noi (ocolim cache-ul browserului).
    try {
      const response = await getJobClips(jobId!);
      const fresh = response.clips.find((c) => c.id === saved.id);
      if (fresh && mountedRef.current) {
        const token = Date.now();
        const mapped = mapApiClip(fresh);
        mapped.videoUrl = withCacheBust(mapped.videoUrl, token);
        mapped.thumbUrl = withCacheBust(mapped.thumbUrl, token);
        setClips((previous) =>
          previous.map((clip) => (clip.id === mapped.id ? mapped : clip))
        );
      }
      setSaveMessage(`Clipul ${label} a fost re-randat și reîncărcat.`);
    } catch {
      setSaveMessage(
        `Clipul ${label} a fost re-randat. Reîncarcă pagina ca să-l vezi.`
      );
    }
  }

  return (
    <div className="min-h-screen bg-[#101114] text-white">
      <header className="flex h-16 items-center justify-between border-b border-white/10 px-8">
        <span className="text-xl font-bold tracking-[0.2em]">
          CLIPPER<span className="text-violet-500">.</span>
        </span>

        <button
          onClick={() => navigate("/")}
          className="rounded-lg border border-white/15 px-4 py-2 text-sm text-gray-300 transition hover:bg-white/10"
        >
          Videoclip nou
        </button>
      </header>

      <main className="mx-auto max-w-[1800px] px-6 py-12 2xl:px-12">
        <p className="mb-3 text-base font-medium uppercase tracking-[0.3em] text-violet-400">
          Rezultatele tale
        </p>

        <h1 className="text-5xl font-bold">
          Clipurile tale sunt gata.
        </h1>

        <p className="mt-4 text-lg text-gray-400">
          Am găsit {clips.length} fragmente din{" "}
          <span className="text-gray-200">
            {fileName || "videoclipul tău"}
          </span>.
        </p>

        {jobError && (
          <div className="mt-6 rounded-xl border border-amber-500/20 bg-amber-500/10 p-4 text-sm text-amber-200">
            <p className="font-semibold">
              Procesarea nu a fost finalizată complet.
            </p>
            <p className="mt-1 text-amber-200/80">{jobError}</p>
            <p className="mt-2 text-xs text-amber-200/60">
              Clipurile deja generate sunt afișate mai jos, dacă sunt disponibile.
            </p>
          </div>
        )}

        {saveMessage && (
          <div className="mt-6 rounded-lg border border-violet-500/20 bg-violet-500/10 p-3 text-sm text-violet-200">
            {saveMessage}
          </div>
        )}

        {loading && (
          <p className="mt-10 text-sm text-gray-400">
            Se încarcă rezultatele...
          </p>
        )}

        {!loading && error && (
          <div className="mt-10 rounded-xl border border-red-500/20 bg-red-500/10 p-5 text-sm text-red-300">
            {error}
            <button
              onClick={() => navigate("/")}
              className="ml-3 underline"
            >
              Încarcă alt videoclip
            </button>
          </div>
        )}

        {!loading && !error && clips.length === 0 && (
          <div className="mt-10 rounded-xl border border-white/10 bg-[#191a20] p-8 text-center">
            <h2 className="text-lg font-semibold">
              Nu există clipuri disponibile.
            </h2>
            <p className="mt-2 text-sm text-gray-400">
              Backend-ul nu a returnat încă fragmente pentru acest job.
            </p>
          </div>
        )}

        {!loading && clips.length > 0 && (
          <div className="results-grid mt-10 grid grid-cols-1 gap-6 sm:grid-cols-2 lg:grid-cols-3 xl:gap-8">
            {clips.map((clip, index) => (
              <div
                key={clip.id}
                className="flex h-full flex-col overflow-hidden rounded-2xl border border-white/10 bg-[#191a20] transition hover:border-violet-500/40"
              >
                <div className="relative">
                  <ClipPreview
                    key={clip.videoUrl ?? clip.sourceUrl ?? clip.id}
                    clip={clip}
                    onClick={() => setSelectedClip(clip)}
                  />

                  {rendering[clip.id] && (
                    <div className="pointer-events-none absolute inset-0 flex items-center justify-center bg-black/70 text-base font-semibold text-violet-200">
                      Se re-randează…
                    </div>
                  )}
                </div>

                <div className="flex flex-1 flex-col p-6">
                  <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                    <span className="whitespace-nowrap text-sm font-medium uppercase tracking-wider text-violet-400">
                      CLIP {clip.clipLabel ?? clip.id}
                    </span>

                    <div className="flex items-center gap-2">
                      <span className="rounded-full bg-violet-500/15 px-3 py-1 text-sm text-violet-300">
                        #{index + 1}
                      </span>

                      {recommendationLabel(clip.score) && (
                        <span className="whitespace-nowrap rounded-full bg-emerald-500/15 px-3 py-1 text-sm text-emerald-300">
                          {recommendationLabel(clip.score)}
                        </span>
                      )}
                    </div>
                  </div>

                  <div className="mb-2">
                    <h2 className="text-xl font-semibold">
                      {clip.hook}
                    </h2>

                    <span className="mt-2 inline-block rounded bg-violet-500/15 px-2 py-1 text-xs font-medium text-violet-300">
                      Generat cu AI
                    </span>
                  </div>

                  <p className="mt-3 text-base text-gray-400">
                    {clip.caption}
                  </p>

                  <div className="mt-4 rounded-lg border border-white/10 bg-white/[0.03] p-4">
                    <p className="text-sm font-semibold text-violet-300">
                      De ce l-am ales
                    </p>

                    <p className="mt-1 text-base text-gray-400">
                      {clip.reason || "Nu este disponibilă o explicație pentru acest fragment."}
                    </p>
                  </div>

                  <div className="mt-4 flex items-center justify-between border-t border-white/10 pt-4 text-sm text-gray-500">
                    <span>{clip.duration}</span>
                    <span>Format 9:16</span>
                  </div>

                  <p className="mt-3 text-sm text-violet-300">
                    {clip.hashtags.map(formatHashtag).join(" ")}
                  </p>

                  <div className="mt-auto space-y-3 pt-5">
                    {clip.videoUrl && !rendering[clip.id] && (
                      <a
                        href={clip.videoUrl}
                        download={`clip-${clip.clipLabel ?? clip.id}.mp4`}
                        className="flex w-full items-center justify-center gap-2 rounded-lg bg-violet-600 px-4 py-3 text-base font-semibold text-white transition hover:bg-violet-500"
                      >
                        <svg
                          className="h-4 w-4"
                          fill="none"
                          stroke="currentColor"
                          viewBox="0 0 24 24"
                        >
                          <path
                            strokeLinecap="round"
                            strokeLinejoin="round"
                            strokeWidth="2"
                            d="M4 16v2a2 2 0 002 2h12a2 2 0 002-2v-2M7 10l5 5 5-5M12 15V3"
                          />
                        </svg>

                        Descarcă clipul
                      </a>
                    )}

                    <button
                      onClick={() => setEditingClip(clip)}
                      disabled={Boolean(rendering[clip.id])}
                      className="w-full disabled:cursor-not-allowed disabled:opacity-50 rounded-lg border border-violet-500/40 px-4 py-3 text-base font-semibold text-violet-300 transition hover:bg-violet-500/10"
                    >
                      Editează clipul
                    </button>
                  </div>
                </div>
              </div>
            ))}
          </div>
        )}

        {!loading && clips.length > 0 && (
          <p className="mt-10 text-center text-xs text-gray-600">
            Sunt afișate toate cele {clips.length} clipuri.
          </p>
        )}
      </main>

      {selectedClip && (
        <div
          className="fixed inset-0 z-[100] flex items-center justify-center bg-black/85 p-4 backdrop-blur-sm"
          onClick={() => setSelectedClip(null)}
        >
          <div
            className="relative w-full max-w-5xl overflow-hidden rounded-2xl border border-white/10 bg-[#191a20] shadow-2xl"
            onClick={(event) => event.stopPropagation()}
          >
            <div className="flex items-center justify-between border-b border-white/10 px-5 py-4">
              <div>
                <p className="text-xs font-medium uppercase tracking-wider text-violet-400">
                  CLIP {selectedClip.clipLabel ?? selectedClip.id}
                </p>

                <h2 className="mt-1 font-semibold">
                  {selectedClip.hook}
                </h2>
              </div>

              <button
                onClick={() => setSelectedClip(null)}
                className="rounded-lg px-3 py-2 text-xl text-gray-400 transition hover:bg-white/10 hover:text-white"
                aria-label="Închide playerul video"
              >
                ✕
              </button>
            </div>

            <div className="flex justify-center bg-black p-4">
              {(selectedClip.videoUrl || selectedClip.sourceUrl) ? (
                <video
                  key={selectedClip.id}
                  src={selectedClip.videoUrl ?? selectedClip.sourceUrl}
                  controls
                  autoPlay
                  playsInline
                  className="max-h-[70vh] w-full rounded-lg object-contain"
                  onLoadedMetadata={(event) => {
                    if (!selectedClip.videoUrl) {
                      event.currentTarget.currentTime = selectedClip.start;
                    }
                  }}
                  onTimeUpdate={(event) => {
                    const video = event.currentTarget;
                    const end = selectedClip.videoUrl
                      ? selectedClip.end - selectedClip.start
                      : selectedClip.end;

                    if (video.currentTime >= end) {
                      video.pause();
                    }
                  }}
                >
                  Browserul tău nu acceptă redarea video.
                </video>
              ) : (
                <p className="p-12 text-sm text-gray-400">
                  Nu există un fișier video disponibil pentru acest clip.
                </p>
              )}
            </div>

            <div className="flex items-center justify-between px-5 py-4">
              <span className="text-sm text-gray-400">
                {selectedClip.duration} · Format 9:16
              </span>

              <div className="flex items-center gap-2">
                <span className="text-sm text-violet-300">
                  #{clips.findIndex((c) => c.id === selectedClip.id) + 1}
                </span>

                {recommendationLabel(selectedClip.score) && (
                  <span className="text-sm text-emerald-300">
                    {recommendationLabel(selectedClip.score)}
                  </span>
                )}
              </div>
            </div>
          </div>
        </div>
      )}

      {editingClip && (
        <ClipEditor
          clip={editingClip}
          onClose={() => setEditingClip(null)}
          onSave={handleSave}
        />
      )}
    </div>
  );
}