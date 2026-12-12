// Pagina unui job: progresul pipeline-ului (StepProgress) și, când sunt gata, lista de clipuri (ClipCard).
// Responsabil: Persoana 3 (produs).
// TODO: polling pe api.getJob până status="done", apoi api.getJobClips pentru listă

export default function Job() {
  return (
    <div className="flex min-h-screen items-center justify-center bg-gray-50">
      <h1 className="text-2xl font-semibold text-gray-800">Clipper — Job</h1>
    </div>
  );
}
