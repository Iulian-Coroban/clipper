import { useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { createJob } from "../api";

export default function Upload() {
  const fileInput = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [isDragging, setIsDragging] = useState(false);
  const [isUploading, setIsUploading] = useState(false);
  const [error, setError] = useState("");

  const navigate = useNavigate();

  function handleFile(selectedFile?: File) {
    if (selectedFile && selectedFile.type.startsWith("video/")) {
      setFile(selectedFile);
      setError("");
    } else if (selectedFile) {
      setError("Te rugăm să selectezi un fișier video valid.");
    }
  }

  function handleDrop(e: React.DragEvent<HTMLDivElement>) {
    e.preventDefault();
    setIsDragging(false);
    handleFile(e.dataTransfer.files[0]);
  }

  function formatSize(bytes: number) {
    return (bytes / (1024 * 1024)).toFixed(1) + " MB";
  }

  async function handleUpload() {
    if (!file || isUploading) return;

    setIsUploading(true);
    setError("");

    try {
      const job = await createJob(file);

      navigate("/processing", {
        state: {
          jobId: job.id,
          fileName: file.name,
        },
      });
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Nu am putut încărca videoclipul."
      );
      setIsUploading(false);
    }
  }

  return (
    <div className="min-h-screen bg-[#101114] text-white">
      <header className="fixed left-0 top-0 z-50 flex h-16 w-full items-center border-b border-white/10 bg-[#101114]/95 px-8 backdrop-blur">
        <span className="text-xl font-bold tracking-[0.2em]">
          CLIPPER<span className="text-violet-500">.</span>
        </span>
      </header>

      <main className="flex min-h-screen flex-col items-center justify-center px-6 pt-16">
        <div className="mb-10 text-center">
          <p className="mb-4 text-sm font-medium uppercase tracking-[0.3em] text-violet-400">
            Editare video cu AI
          </p>

          <h1 className="text-4xl font-bold tracking-tight sm:text-5xl">
            Transformă videoclipurile long-form în
            <br />
            <span className="text-violet-400">clipuri short-form.</span>
          </h1>

          <p className="mx-auto mt-5 max-w-lg text-base leading-relaxed text-gray-400">
            Încarcă videoclipul, iar Clipper va identifica cele mai bune
            momente și le va transforma automat în clipuri scurte, gata
            de publicare.
          </p>
        </div>

        <div
          onClick={() => {
            if (!isUploading) fileInput.current?.click();
          }}
          onDragOver={(e) => {
            e.preventDefault();
            setIsDragging(true);
          }}
          onDragLeave={() => setIsDragging(false)}
          onDrop={handleDrop}
          className={`w-full max-w-2xl rounded-2xl border-2 border-dashed p-12 text-center transition-all duration-200 ${
            isDragging
              ? "border-violet-400 bg-violet-500/10"
              : "border-white/20 bg-[#191a20] hover:border-violet-500/70 hover:bg-[#1d1e26]"
          } ${isUploading ? "cursor-wait opacity-60" : "cursor-pointer"}`}
        >
          <input
            ref={fileInput}
            type="file"
            accept="video/*"
            disabled={isUploading}
            className="hidden"
            onChange={(e) => handleFile(e.target.files?.[0])}
          />

          <div className="mx-auto mb-6 flex h-16 w-16 items-center justify-center rounded-2xl bg-violet-500/15">
            <svg
              xmlns="http://www.w3.org/2000/svg"
              width="32"
              height="32"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.7"
              strokeLinecap="round"
              strokeLinejoin="round"
              className="text-violet-400"
            >
              <path d="M12 16V4" />
              <path d="m7 9 5-5 5 5" />
              <path d="M20 16.5v2A2.5 2.5 0 0 1 17.5 21h-11A2.5 2.5 0 0 1 4 18.5v-2" />
            </svg>
          </div>

          {file ? (
            <>
              <h2 className="text-lg font-semibold text-white">
                Videoclip selectat!
              </h2>

              <p className="mt-2 break-all text-sm text-violet-300">
                {file.name}
              </p>

              <p className="mt-1 text-xs text-gray-500">
                {formatSize(file.size)}
              </p>
            </>
          ) : (
            <>
              <h2 className="text-lg font-semibold">
                Trage videoclipul aici
              </h2>

              <p className="mt-2 text-sm text-gray-400">
                sau apasă pentru a selecta un fișier din calculator
              </p>
            </>
          )}

          <div className="mt-7 inline-flex items-center gap-2 rounded-lg bg-violet-600 px-6 py-3 text-sm font-semibold transition hover:bg-violet-500">
            {file ? "Alege alt videoclip" : "Alege fișierul"}
          </div>

          <p className="mt-5 text-xs text-gray-500">
            Formate acceptate: MP4, MOV, WebM și alte formate video
          </p>
        </div>

        {error && (
          <p className="mt-4 max-w-2xl text-center text-sm text-red-400">
            {error}
          </p>
        )}

        {file && (
          <button
            onClick={handleUpload}
            disabled={isUploading}
            className="mt-6 rounded-xl bg-violet-600 px-10 py-3.5 font-semibold text-white shadow-lg shadow-violet-900/20 transition hover:bg-violet-500 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {isUploading ? "Se încarcă videoclipul..." : "Începe procesarea →"}
          </button>
        )}

        <p className="mt-10 text-xs text-gray-600">
          Creat cu AI · Pentru creatori
        </p>
      </main>
    </div>
  );
}