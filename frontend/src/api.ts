const BASE_URL = "/api";
// Gol = același origin ca frontend-ul (Vite face proxy pe /media), altfel
// atributul `download` e ignorat de browser pentru linkuri cross-origin.
const MEDIA_BASE_URL = "";

export type JobStatus = "queued" | "running" | "done" | "failed";

export type Job = {
  id: string;
  status: JobStatus;
  step?: string | null;
  progress?: number;
  eta_seconds?: number | null;
  error?: string | null;
};

export type JobSummary = {
  id: string;
  filename?: string | null;
  status: JobStatus;
  step?: string | null;
  progress?: number;
  created_at: string;
  clip_count: number;
  thumb_url?: string | null;
};

export type ApiClip = {
  id: string;
  clip_id: string;
  job_id: string;
  start: number;
  end: number;
  segments?: unknown[];
  hook: string;
  caption: string;
  hashtags: string[];
  reason: string;
  score: number;
  version?: number;
  video_url?: string | null;
  thumb_url?: string | null;
  source_url?: string | null;
  /** Intervalul generat inițial; null dacă backend-ul nu-l poate calcula. */
  original_start?: number | null;
  original_end?: number | null;
};

export type Transcript = {
  language?: string;
  duration?: number;
  words?: unknown[];
};

export type ClipPatch = {
  start?: number;
  end?: number;
  hook?: string;
  caption?: string;
};

async function request<T>(
  path: string,
  init?: RequestInit
): Promise<T> {
  const response = await fetch(`${BASE_URL}${path}`, init);

  if (!response.ok) {
    let message = `Eroare API ${response.status}`;

    try {
      const body = await response.json();
      message = body.detail || body.error || message;
    } catch {
      // Răspunsul nu conține JSON.
    }

    throw new Error(message);
  }

  return response.json() as Promise<T>;
}

export function createJob(file: File): Promise<{ id: string }> {
  const formData = new FormData();
  formData.append("file", file);

  return request<{ id: string }>("/jobs", {
    method: "POST",
    body: formData,
  });
}

export function listJobs(limit = 10): Promise<{ jobs: JobSummary[] }> {
  return request<{ jobs: JobSummary[] }>(`/jobs?limit=${limit}`);
}

export function getJob(jobId: string): Promise<Job> {
  return request<Job>(`/jobs/${encodeURIComponent(jobId)}`);
}

export function getJobClips(
  jobId: string
): Promise<{ clips: ApiClip[] }> {
  return request<{ clips: ApiClip[] }>(
    `/jobs/${encodeURIComponent(jobId)}/clips`
  );
}

export function getJobTranscript(
  jobId: string
): Promise<Transcript> {
  return request<Transcript>(
    `/jobs/${encodeURIComponent(jobId)}/transcript`
  );
}

export function updateClip(
  clipId: string,
  patch: ClipPatch
): Promise<ApiClip> {
  return request<ApiClip>(`/clips/${encodeURIComponent(clipId)}`, {
    method: "PATCH",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify(patch),
  });
}

/**
 * Amprenta fișierului media (ETag / Last-Modified), fără să-l descarce.
 * Render-ul scrie clipul într-un .tmp și îl mută atomic peste cel vechi,
 * deci amprenta se schimbă abia când clipul nou e complet. null = lipsește.
 */
export async function mediaFingerprint(
  url: string
): Promise<string | null> {
  const bare = url.split("?")[0];
  const response = await fetch(`${bare}?probe=${Date.now()}`, {
    method: "HEAD",
    cache: "no-store",
  });

  if (!response.ok) return null;

  return (
    response.headers.get("etag") ??
    response.headers.get("last-modified") ??
    response.headers.get("content-length")
  );
}

export function resolveMediaUrl(
  path?: string | null
): string | undefined {
  if (!path) return undefined;

  if (/^https?:\/\//i.test(path)) {
    return path;
  }

  return `${MEDIA_BASE_URL}${path.startsWith("/") ? "" : "/"}${path}`;
}