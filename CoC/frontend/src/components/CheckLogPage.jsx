import { useState } from "react";
import { checkLog } from "../checkLog";

const day = (iso) => new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "long", year: "numeric" });

/** For anyone handed a saved audit log. Works without an account or the server. */
export default function CheckLogPage() {
  const [file, setFile] = useState(null);
  const [hash, setHash] = useState("");
  const result = file && checkLog(file.text, hash);

  const open = async (e) => {
    const picked = e.target.files?.[0];
    if (picked) setFile({ name: picked.name, text: await picked.text() });
  };

  return (
    <div className="workspace min-h-screen">
      <main className="max-w-2xl mx-auto px-5 py-14 space-y-8">
        <a href="/" className="display text-lg text-ink">GlassBox</a>
        <div className="space-y-3">
          <h1 className="display text-3xl text-ink">Check a saved audit log</h1>
          <p className="text-soft">
            You don&apos;t have to trust GlassBox. This page recalculates every seal in the file on your own device, and the file never leaves it.
          </p>
        </div>

        <div className="space-y-2">
          <label htmlFor="log-file" className="block text-sm font-semibold text-ink">The log file</label>
          <input id="log-file" type="file" accept=".json,application/json" onChange={open}
            className="block w-full text-sm text-soft border border-line bg-panel p-3 file:mr-4 file:border-0 file:bg-solid file:text-on-solid file:px-4 file:py-2 file:font-semibold" />
        </div>
        <div className="space-y-2">
          <label htmlFor="log-hash" className="block text-sm font-semibold text-ink">A hash from an earlier audit report (optional)</label>
          <input id="log-hash" value={hash} onChange={(e) => setHash(e.target.value)} spellCheck="false"
            className="w-full bg-panel border border-line p-3 text-sm text-ink" />
          <p className="text-sm text-mute">Without one, a log that was rebuilt from scratch would still pass.</p>
        </div>

        <div role="status">
          {result && !result.readable && (
            <p className="border-l-2 border-warn pl-4 text-warn">{file.name} is not a GlassBox audit log.</p>
          )}
          {result?.readable && (
            <section className={`border-l-2 pl-4 space-y-2 ${result.intact ? "border-good" : "border-bad"}`}>
              <h2 className={`text-xl font-semibold ${result.intact ? "text-good" : "text-bad"}`}>
                {result.intact ? "Every seal matches" : "This log has been changed"}
              </h2>
              {result.intact ? (
                <p className="text-soft">
                  {result.count} entries, from {day(result.from)} to {day(result.to)}.
                  {result.anchored ? " It also contains the hash you saved, so it wasn't rebuilt before that point." : ""}
                </p>
              ) : (
                <ul className="list-disc pl-5 text-soft space-y-1">
                  {result.problems.slice(0, 10).map((p) => <li key={p}>{p}</li>)}
                  {result.problems.length > 10 && <li>And {result.problems.length - 10} more.</li>}
                </ul>
              )}
              <p className="text-xs text-mute break-all">Last hash in this file: {result.last}</p>
            </section>
          )}
        </div>
      </main>
    </div>
  );
}
