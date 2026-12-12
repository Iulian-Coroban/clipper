// Client API pentru backend-ul Clipper (vezi backend/app/api/jobs.py și clips.py).
// Responsabil: Persoana 3 (produs).

const BASE_URL = "/api";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE_URL}${path}`, init);
  if (!res.ok) {
    throw new Error(`Eroare API ${res.status} pe ${path}`);
  }
  return res.json() as Promise<T>;
}

// TODO: createJob(file: File) -> trimite un FormData către POST /api/jobs
// TODO: getJob(jobId: string) -> GET /api/jobs/{jobId}
// TODO: getJobClips(jobId: string) -> GET /api/jobs/{jobId}/clips
// TODO: getJobTranscript(jobId: string) -> GET /api/jobs/{jobId}/transcript
// TODO: updateClip(clipId: string, patch: Partial<{hook: string; caption: string; hashtags: string[]}>) -> PATCH /api/clips/{clipId}

export { request };
