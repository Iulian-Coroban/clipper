
import { useEffect, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";

export default function Processing() {
  const location = useLocation();
  const navigate = useNavigate();

  const fileName = location.state?.fileName as string | undefined;
  const [progress, setProgress] = useState(0);

  const steps = [
    { label: "Se încarcă videoclipul", threshold: 15 },
    { label: "Se transcrie sunetul", threshold: 40 },
    { label: "Se identifică cele mai bune momente", threshold: 65 },
    { label: "Se creează clipurile", threshold: 90 },
    { label: "Se finalizează procesarea", threshold: 100 },
  ];

  useEffect(() => {
    if (!fileName) {
      navigate("/", { replace: true });
      return;
    }

    const interval = window.setInterval(() => {
      setProgress((current) => {
        const next = Math.min(current + 2, 100);

        if (next === 100) {
          window.clearInterval(interval);

          window.setTimeout(() => {
            navigate("/results", {
              state: { fileName },
            });
          }, 700);
        }

        return next;
      });
    }, 120);

    return () => window.clearInterval(interval);
  }, [fileName, navigate]);

  const currentStep =
    steps.find((step) => progress < step.threshold) ??
    steps[steps.length - 1];

  return (
    <div className="min-h-screen bg-[#101114] text-white">
      <header className="flex h-16 items-center border-b border-white/10 px-8">
        <span className="text-xl font-bold tracking-[0.2em]">
          CLIPPER<span className="text-violet-500">.</span>
        </span>
      </header>

      <main className="flex min-h-[calc(100vh-64px)] flex-col items-center justify-center px-6">
        <div className="w-full max-w-xl text-center">
          <div className="mx-auto mb-8 flex h-20 w-20 items-center justify-center rounded-3xl bg-violet-500/15">
            <svg
              className="h-10 w-10 animate-pulse text-violet-400"
              fill="none"
              stroke="currentColor"
              viewBox="0 0 24 24"
            >
              <path
                strokeLinecap="round"
                strokeLinejoin="round"
                strokeWidth="1.5"
                d="M15 10l4.5-3v10L15 14M4 6h11v12H4z"
              />
            </svg>
          </div>

          <p className="mb-3 text-sm font-medium uppercase tracking-[0.3em] text-violet-400">
            Inteligența artificială lucrează
          </p>

          <h1 className="text-3xl font-bold sm:text-4xl">
            Identificăm cele mai bune momente.
          </h1>

          <p className="mt-4 break-all text-sm text-gray-400">
            Se procesează: {fileName}
          </p>

          <div className="mt-12">
            <div className="mb-3 flex justify-between text-sm">
              <span className="text-gray-400">
                {currentStep.label}...
              </span>

              <span className="font-semibold text-violet-400">
                {progress}%
              </span>
            </div>

            <div className="h-2 overflow-hidden rounded-full bg-white/10">
              <div
                className="h-full rounded-full bg-violet-500 transition-all duration-200"
                style={{ width: `${progress}%` }}
              />
            </div>
          </div>

          <div className="mt-8 space-y-4 text-left">
            {steps.map((step) => {
              const completed = progress >= step.threshold;

              return (
                <div
                  key={step.label}
                  className="flex items-center gap-3 text-sm"
                >
                  <span
                    className={`flex h-6 w-6 items-center justify-center rounded-full ${
                      completed
                        ? "bg-violet-500 text-white"
                        : "bg-white/10 text-gray-500"
                    }`}
                  >
                    {completed ? "✓" : "·"}
                  </span>

                  <span
                    className={
                      completed ? "text-white" : "text-gray-500"
                    }
                  >
                    {step.label}
                  </span>
                </div>
              );
            })}
          </div>

          <p className="mt-10 text-xs text-gray-600">
            Aceasta este o animație demonstrativă. Procesarea reală va fi
            conectată ulterior la backend.
          </p>
        </div>
      </main>
    </div>
  );
}
