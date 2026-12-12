import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { createJob, listJobs, resolveMediaUrl, type JobSummary } from "../api";

function formatJobDate(iso: string) {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";

  return date.toLocaleString("ro-RO", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function jobStatusLabel(job: JobSummary): string {
  if (job.status === "done") return "Gata";
  if (job.status === "failed") return "Eșuat";
  return `În lucru · ${Math.round(job.progress ?? 0)}%`;
}

function jobStatusClass(job: JobSummary): string {
  if (job.status === "done") return "text-emerald-400";
  if (job.status === "failed") return "text-red-400";
  return "text-violet-300";
}

function formatJobFilename(filename?: string | null): string {
  if (!filename) return "Videoclip";
  const withoutExtension = filename.replace(/\.[^./]+$/, "");
  return withoutExtension.replace(/_/g, " ");
}

function clipCountLabel(count: number): string {
  return count === 1 ? "1 clip" : `${count} clipuri`;
}

export default function Upload() {
  const fileInput = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [isDragging, setIsDragging] = useState(false);
  const [isUploading, setIsUploading] = useState(false);
  const [error, setError] = useState("");
  const [recentJobs, setRecentJobs] = useState<JobSummary[]>([]);

  const navigate = useNavigate();

  useEffect(() => {
    let active = true;

    listJobs()
      .then((response) => {
        if (active) setRecentJobs(response.jobs);
      })
      .catch(() => {
        // Lista de joburi recente e un bonus — o pagină de upload care nu
        // se poate încărca din altă cauză tot trebuie să funcționeze.
      });

    return () => {
      active = false;
    };
  }, []);

  function openJob(job: JobSummary) {
    if (job.status === "done" || job.status === "failed") {
      navigate(`/jobs/${job.id}`);
    } else {
      navigate("/processing", {
        state: { jobId: job.id, fileName: job.filename ?? undefined },
      });
    }
  }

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

        {recentJobs.length > 0 && (
          <div className="mt-14 w-full max-w-6xl">
            <h2 className="mb-5 text-base font-semibold uppercase tracking-[0.2em] text-gray-400">
              Videoclipuri recente
            </h2>

            <div className="grid grid-cols-1 gap-5 sm:grid-cols-2 [@media(min-width:1600px)]:grid-cols-3">
              {recentJobs.map((job) => (
                <button
                  key={job.id}
                  onClick={() => openJob(job)}
                  className="flex items-center gap-4 rounded-xl border border-white/10 bg-[#191a20] p-4 text-left transition hover:border-violet-500/40"
                >
                  <div className="relative aspect-[9/16] w-[150px] shrink-0 overflow-hidden rounded-lg bg-[#24252c]">
                    {job.thumb_url ? (
                      <img
                        src={resolveMediaUrl(job.thumb_url)}
                        alt=""
                        className="h-full w-full object-cover"
                      />
                    ) : (
                      <div className="flex h-full items-center justify-center">
                        <svg
                          xmlns="http://www.w3.org/2000/svg"
                          width="36"
                          height="36"
                          viewBox="0 0 24 24"
                          fill="none"
                          stroke="currentColor"
                          strokeWidth="1.5"
                          strokeLinecap="round"
                          strokeLinejoin="round"
                          className="text-violet-400/50"
                        >
                          <rect x="2" y="6" width="14" height="12" rx="2" />
                          <path d="m16 10 6-3v10l-6-3" />
                        </svg>
                      </div>
                    )}
                  </div>

                  <div className="min-w-0 flex-1">
                    <p className="line-clamp-2 text-lg font-medium text-white">
                      {formatJobFilename(job.filename)}
                    </p>

                    <p className="mt-2 text-sm text-gray-500">
                      {formatJobDate(job.created_at)}
                    </p>

                    <p className="mt-2 text-sm">
                      <span className={jobStatusClass(job)}>
                        {jobStatusLabel(job)}
                      </span>

                      {job.clip_count > 0 && (
                        <span className="text-gray-500">
                          {" "}
                          · {clipCountLabel(job.clip_count)}
                        </span>
                      )}
                    </p>
                  </div>
                </button>
              ))}
            </div>
          </div>
        )}

        <p className="mt-10 text-xs text-gray-600">
          Creat cu AI · Pentru creatori
        </p>
      </main>
    </div>
  );
}