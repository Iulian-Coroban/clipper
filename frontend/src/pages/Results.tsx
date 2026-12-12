import ClipEditor, {
  type EditableClip,
} from "../components/ClipEditor";
import { useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";

const demoClips = Array.from({ length: 18 }, (_, index) => ({
    id: index + 1,
    title: [
        "The secret to staying motivated",
        "Why most people give up too early",
        "One thing that changed everything",
        "The biggest lesson I learned",
        "How to build better habits",
        "Stop making this mistake",
    ][index % 6],
    duration: ["00:42", "00:38", "00:51", "00:35", "00:47", "00:55"][
        index % 6
    ],
    score: 96 - (index % 15),
    description: "An engaging moment selected from your video.",
    hashtags: "#motivation #mindset #success",
    start: 0,
    end: [42, 38, 51, 35, 47, 55][index % 6],
    caption: "An interesting moment from this video. What do you think? #motivation",
    subtitleCues: [
    { id: 1, start: 0, end: 3, text: "This is the first subtitle." },
    { id: 2, start: 3, end: 6, text: "Here is another interesting point." },
    { id: 3, start: 6, end: 9, text: "And this is the final example." },
    ],
}));


import { useRef } from "react";

function ClipPreview({
  clipId,
  onClick,
}: {
  clipId: number;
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
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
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
        Preview · Clip {clipId}
      </span>
    </div>
  );
}


export default function Results() {
  const location = useLocation();
  const navigate = useNavigate();
  const [clips, setClips] = useState<EditableClip[]>(demoClips);
  const [editingClip, setEditingClip] = useState<EditableClip | null>(null);

  const fileName = location.state?.fileName as string | undefined;

  const [selectedClip, setSelectedClip] = useState<
    (typeof demoClips)[number] | null
  >(null);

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
          New video
        </button>
      </header>

      <main className="mx-auto max-w-7xl px-6 py-12">
        <p className="mb-3 text-sm font-medium uppercase tracking-[0.3em] text-violet-400">
          Your results
        </p>

        <h1 className="text-4xl font-bold">
          Your clips are ready.
        </h1>

        <p className="mt-4 text-gray-400">
          We found {demoClips.length} potential clips from{" "}
          <span className="text-gray-200">
            {fileName || "your video"}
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
                    Score {clip.score}
                  </span>
                </div>

                <h2 className="text-lg font-semibold">
                  {clip.title}
                </h2>

                <p className="mt-2 text-sm text-gray-400">
                  {clip.description}
                </p>

                <div className="mt-4 flex items-center justify-between border-t border-white/10 pt-4 text-xs text-gray-500">
                  <span>{clip.duration}</span>
                  <span>9:16 format</span>
                </div>

                <p className="mt-3 text-xs text-violet-300">
                  {clip.hashtags}
                </p>

                <a
                href="/a.mp4"
                download={`clip-${clip.id}-${clip.title
                    .toLowerCase()
                    .replace(/[^a-z0-9]+/g, "-")
                    .replace(/^-|-$/g, "")}.mp4`}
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
                Download clip
                </a>
                <button
                    onClick={() => setEditingClip(clip)}
                    className="mt-3 w-full rounded-lg border border-violet-500/40 px-4 py-3 text-sm font-semibold text-violet-300 transition hover:bg-violet-500/10"
                    >
                    Edit clip
                </button>
              </div>
            </div>
          ))}
        </div>

        <p className="mt-10 text-center text-xs text-gray-600">
          Showing all {demoClips.length} clips
        </p>
      </main>

      {/* Video player popup */}
      {selectedClip && (
        <div
          className="fixed inset-0 z-[100] flex items-center justify-center bg-black/85 p-4 backdrop-blur-sm"
          onClick={() => setSelectedClip(null)}
        >
          <div
            className="relative w-full max-w-4xl overflow-hidden rounded-2xl border border-white/10 bg-[#191a20] shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between border-b border-white/10 px-5 py-4">
              <div>
                <p className="text-xs font-medium uppercase tracking-wider text-violet-400">
                  CLIP {selectedClip.id}
                </p>
                <h2 className="mt-1 font-semibold">
                  {selectedClip.title}
                </h2>
              </div>

              <button
                onClick={() => setSelectedClip(null)}
                className="rounded-lg px-3 py-2 text-xl text-gray-400 transition hover:bg-white/10 hover:text-white"
                aria-label="Close video player"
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
                Your browser does not support video playback.
              </video>
            </div>

            <div className="flex items-center justify-between px-5 py-4">
              <span className="text-sm text-gray-400">
                {selectedClip.duration} · 9:16 format
              </span>

              <span className="text-sm text-violet-300">
                Score: {selectedClip.score}
              </span>
            </div>
          </div>
        </div>
      )}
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
