import { useEffect, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { getJob, type Job } from "../api";

const steps = [
  { label: "Se încarcă videoclipul", threshold: 15 },
  { label: "Se transcrie sunetul", threshold: 40 },
  { label: "Se identifică cele mai bune momente", threshold: 65 },
  { label: "Se creează clipurile", threshold: 90 },
  { label: "Se finalizează procesarea", threshold: 100 },
];

function formatEta(etaSeconds?: number | null): string | null {
  if (etaSeconds == null || etaSeconds < 0) return null;

  if (etaSeconds < 60) {
    return `≈ ${Math.round(etaSeconds)} s`;
  }

  return `≈ ${Math.round(etaSeconds / 60)} min rămase`;
}

function getStepIndex(step?: string | null, progress = 0) {
  if (progress >= 100) return 4;

  if (!step) {
    return steps.findIndex((item) => progress < item.threshold);
  }

  const normalized = step.toLowerCase();

  if (normalized.includes("ingest")) return 0;
  if (normalized.includes("transcrib")) return 1;
  if (normalized.includes("segment")) return 2;
  if (normalized.includes("select")) return 2;
  if (normalized.includes("refine")) return 2;
  if (normalized.includes("render")) return 3;
  if (normalized.includes("reframe")) return 3;

  const index = steps.findIndex((item) => progress < item.threshold);
  return index === -1 ? 4 : index;
}

export default function Processing() {
  const location = useLocation();
  const navigate = useNavigate();

  const jobId = location.state?.jobId as string | undefined;
  const fileName = location.state?.fileName as string | undefined;

  const [job, setJob] = useState<Job | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!jobId) {
      navigate("/", { replace: true });
      return;
    }

    let active = true;
    let inFlight = false;

    async function pollJob() {
      if (inFlight || !active) return;

      inFlight = true;

      try {
        const latestJob = await getJob(jobId!);

        if (!active) return;

        setJob(latestJob);

        if (latestJob.status === "done" || latestJob.status === "failed") {
          navigate("/results", {
            replace: true,
            state: {
              jobId,
              fileName,
              jobError: latestJob.error ?? null,
              jobStatus: latestJob.status,
            },
          });
        }
      } catch (err) {
        if (active) {
          setError(
            err instanceof Error
              ? err.message
              : "Nu am putut verifica progresul procesării."
          );
        }
      } finally {
        inFlight = false;
      }
    }

    void pollJob();

    const interval = window.setInterval(() => {
      void pollJob();
    }, 2000);

    return () => {
      active = false;
      window.clearInterval(interval);
    };
  }, [jobId, fileName, navigate]);

  const progress = Math.max(
    0,
    Math.min(100, job?.progress ?? 0)
  );

  const activeStep = getStepIndex(job?.step, progress);
  const eta = formatEta(job?.eta_seconds);

  return (
    <div className="flex min-h-screen items-center justify-center bg-[#101114] px-6 text-white">
      <div className="w-full max-w-2xl">
        <div className="mb-10 text-center">
          <span className="text-xl font-bold tracking-[0.2em]">
            CLIPPER<span className="text-violet-500">.</span>
          </span>

          <p className="mt-10 text-sm font-medium uppercase tracking-[0.3em] text-violet-400">
            Procesare AI
          </p>

          <h1 className="mt-4 text-4xl font-bold">
            Analizăm videoclipul tău.
          </h1>

          <p className="mt-3 break-all text-base text-gray-400">
            {fileName || "Videoclipul tău"}
          </p>
        </div>

        <div className="rounded-2xl border border-white/10 bg-[#191a20] p-10">
          <div className="mb-4 flex items-center justify-between">
            <span className="text-base text-gray-400">
              Progresul procesării
            </span>

            <span className="flex items-baseline gap-3">
              <span className="font-mono text-3xl font-semibold text-violet-300">
                {Math.round(progress)}%
              </span>

              {eta && (
                <span className="text-base text-gray-400">{eta}</span>
              )}
            </span>
          </div>

          <div className="h-4 overflow-hidden rounded-full bg-white/10">
            <div
              className="h-full rounded-full bg-violet-500 transition-all duration-500"
              style={{ width: `${progress}%` }}
            />
          </div>

          <div className="mt-9 space-y-6">
            {steps.map((step, index) => {
              const completed = index < activeStep;
              const active = index === activeStep;

              return (
                <div key={step.label} className="flex items-center gap-4">
                  <div
                    className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-full text-sm font-bold ${
                      completed
                        ? "bg-violet-500 text-white"
                        : active
                          ? "border-2 border-violet-400 text-violet-300"
                          : "border border-white/15 text-gray-600"
                    }`}
                  >
                    {completed ? "✓" : index + 1}
                  </div>

                  <span
                    className={`text-lg ${
                      completed || active
                        ? "text-white"
                        : "text-gray-600"
                    }`}
                  >
                    {step.label}
                  </span>

                  {active && (
                    <span className="ml-auto text-sm text-violet-300">
                      În curs
                    </span>
                  )}
                </div>
              );
            })}
          </div>

          {job?.step && (
            <p className="mt-6 text-sm text-gray-500">
              Etapă backend: {job.step}
            </p>
          )}

          {error && (
            <div className="mt-6 rounded-lg border border-red-500/20 bg-red-500/10 p-3 text-sm text-red-300">
              {error}
              <p className="mt-1 text-xs text-red-300/70">
                Vom continua să verificăm procesarea.
              </p>
            </div>
          )}
        </div>

        <p className="mt-6 text-center text-xs text-gray-600">
          Procesarea poate dura câteva minute, în funcție de durata videoclipului.
        </p>
      </div>
    </div>
  );
}