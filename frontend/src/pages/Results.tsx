
import ClipEditor, {
  type EditableClip,
} from "../components/ClipEditor";
import { useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";

const demoClips: EditableClip[] = Array.from({ length: 18 }, (_, index) => {
  const hooks = [
    "Secretul pentru a rămâne motivat",
    "De ce renunță majoritatea prea devreme",
    "Un lucru care a schimbat totul",
    "Cea mai importantă lecție pe care am învățat-o",
    "Cum să-ți construiești obiceiuri mai bune",
    "Nu mai face această greșeală",
  ];

  const durations = [42, 38, 51, 35, 47, 55];
  const seconds = durations[index % durations.length];

  return {
    id: `c${index + 1}`,
    hook: hooks[index % hooks.length],
    duration: `00:${String(seconds).padStart(2, "0")}`,
    score: (96 - (index % 15)) / 100,
    reason:
      "Acest fragment conține o idee clară și captivantă, care poate atrage atenția publicului.",
    caption:
      "Un moment interesant din acest videoclip. Tu ce părere ai?",
    hashtags: ["motivație", "mentalitate", "succes"],
    start: 0,
    end: seconds,
    subtitleCues: [
      {
        id: 1,
        start: 0,
        end: 3,
        text: "Acesta este primul subtitlu.",
      },
      {
        id: 2,
        start: 3,
        end: 6,
        text: "Iată încă o idee interesantă.",
      },
      {
        id: 3,
        start: 6,
        end: 9,
        text: "Și acesta este ultimul exemplu.",
      },
    ],
  };
});

function ClipPreview({
  clipId,
  onClick,
}: {
  clipId: string;
  onClick: () => void;
}) {
  const videoRef = useRef<HTMLVideoElement>(null);

  function handleMouseEnter() {
    videoRef.current?.play().catch(() => {});
  }

  function handleMouseLeave() {
    const video = videoRef.current;

    if (video) {
      video.pause();
      video.currentTime = 0;
    }
  }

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
      onMouseEnter={handleMouseEnter}
      onMouseLeave={handleMouseLeave}
      className="group relative aspect-[9/12] cursor-pointer overflow-hidden bg-black"
    >
      <video
        ref={videoRef}
        src="/a.mp4"
        muted
        loop
        playsInline
        preload="auto"
        className="h-full w-full object-cover"
      />

      <div className="absolute inset-0 flex items-center justify-center bg-black/20 transition group-hover:bg-black/5">
        <div className="flex h-14 w-14 items-center justify-center rounded-full border border-white/30 bg-black/40 text-xl text-white backdrop-blur-sm transition group-hover:scale-110 group-hover:bg-violet-600">
          ▶
        </div>
      </div>

      <span className="absolute bottom-3 left-3 rounded bg-black/60 px-2 py-1 text-xs text-white">
        Previzualizare · Clip {clipId}
      </span>
    </div>
  );
}

export default function Results() {
  const location = useLocation();
  const navigate = useNavigate();

  const [clips, setClips] = useState<EditableClip[]>(demoClips);
  const [editingClip, setEditingClip] = useState<EditableClip | null>(null);
  const [selectedClip, setSelectedClip] = useState<EditableClip | null>(null);

  const fileName = location.state?.fileName as string | undefined;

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

      <main className="mx-auto max-w-7xl px-6 py-12">
        <p className="mb-3 text-sm font-medium uppercase tracking-[0.3em] text-violet-400">
          Rezultatele tale
        </p>

        <h1 className="text-4xl font-bold">
          Clipurile tale sunt gata.
        </h1>

        <p className="mt-4 text-gray-400">
          Am găsit {clips.length} fragmente din{" "}
          <span className="text-gray-200">
            {fileName || "videoclipul tău"}
          </span>.
        </p>

        <div className="mt-10 grid grid-cols-1 gap-6 sm:grid-cols-2 lg:grid-cols-3">
          {clips.map((clip) => (
            <div
              key={clip.id}
              className="overflow-hidden rounded-2xl border border-white/10 bg-[#191a20] transition hover:border-violet-500/40"
            >
              <ClipPreview
                clipId={clip.id}
                onClick={() => setSelectedClip(clip)}
              />

              <div className="p-5">
                <div className="mb-3 flex items-center justify-between">
                  <span className="text-xs font-medium uppercase tracking-wider text-violet-400">
                    CLIP {clip.id}
                  </span>

                  <span className="rounded-full bg-violet-500/15 px-3 py-1 text-xs text-violet-300">
                    Scor {Math.round(clip.score * 100)}%
                  </span>
                </div>

                <div className="mb-2">
                  <h2 className="text-lg font-semibold">
                    {clip.hook}
                  </h2>

                  <span className="mt-2 inline-block rounded bg-violet-500/15 px-2 py-1 text-[10px] font-medium text-violet-300">
                    Generat cu AI
                  </span>
                </div>

                <p className="mt-3 text-sm text-gray-400">
                  {clip.caption}
                </p>

                <span className="mt-2 inline-block rounded bg-violet-500/15 px-2 py-1 text-[10px] font-medium text-violet-300">
                  Generat cu AI
                </span>

                <div className="mt-4 rounded-lg border border-white/10 bg-white/[0.03] p-3">
                  <p className="text-xs font-semibold text-violet-300">
                    De ce l-am ales
                  </p>

                  <p className="mt-1 text-sm text-gray-400">
                    {clip.reason}
                  </p>
                </div>

                <div className="mt-4 flex items-center justify-between border-t border-white/10 pt-4 text-xs text-gray-500">
                  <span>{clip.duration}</span>
                  <span>Format 9:16</span>
                </div>

                <p className="mt-3 text-xs text-violet-300">
                  {clip.hashtags.map((tag) => `#${tag}`).join(" ")}
                </p>

                <a
                  href="/a.mp4"
                  download={`clip-${clip.id}.mp4`}
                  className="mt-5 flex w-full items-center justify-center gap-2 rounded-lg bg-violet-600 px-4 py-3 text-sm font-semibold text-white transition hover:bg-violet-500"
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

                <button
                  onClick={() => setEditingClip(clip)}
                  className="mt-3 w-full rounded-lg border border-violet-500/40 px-4 py-3 text-sm font-semibold text-violet-300 transition hover:bg-violet-500/10"
                >
                  Editează clipul
                </button>
              </div>
            </div>
          ))}
        </div>

        <p className="mt-10 text-center text-xs text-gray-600">
          Sunt afișate toate cele {clips.length} clipuri.
        </p>
      </main>

      {/* Player video */}
      {selectedClip && (
        <div
          className="fixed inset-0 z-[100] flex items-center justify-center bg-black/85 p-4 backdrop-blur-sm"
          onClick={() => setSelectedClip(null)}
        >
          <div
            className="relative w-full max-w-4xl overflow-hidden rounded-2xl border border-white/10 bg-[#191a20] shadow-2xl"
            onClick={(event) => event.stopPropagation()}
          >
            <div className="flex items-center justify-between border-b border-white/10 px-5 py-4">
              <div>
                <p className="text-xs font-medium uppercase tracking-wider text-violet-400">
                  CLIP {selectedClip.id}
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
              <video
                key={selectedClip.id}
                src="/a.mp4"
                controls
                autoPlay
                playsInline
                className="max-h-[70vh] w-full rounded-lg object-contain"
              >
                Browserul tău nu acceptă redarea video.
              </video>
            </div>

            <div className="flex items-center justify-between px-5 py-4">
              <span className="text-sm text-gray-400">
                {selectedClip.duration} · Format 9:16
              </span>

              <span className="text-sm text-violet-300">
                Scor: {Math.round(selectedClip.score * 100)}%
              </span>
            </div>
          </div>
        </div>
      )}

      {/* Editor */}
      {editingClip && (
        <ClipEditor
          clip={editingClip}
          onClose={() => setEditingClip(null)}
          onSave={(updatedClip) => {
            setClips((previous) =>
              previous.map((clip) =>
                clip.id === updatedClip.id ? updatedClip : clip
              )
            );

            setEditingClip(null);
          }}
        />
      )}
    </div>
  );
}
