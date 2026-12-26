import { useState } from 'react';
import { API_BASE, apiFetch } from '../api';

/** Lets an applicant take back their application and everything held about them. */
export default function EraseApplication() {
  const [state, setState] = useState("idle"); // idle | asking | working | done
  const [error, setError] = useState("");
  const [copies, setCopies] = useState(false);

  const erase = async () => {
    setState("working");
    setError("");
    try {
      const res = await apiFetch(`${API_BASE}/application`, { method: "DELETE" });
      if (!res.ok) throw new Error();
      setCopies(Boolean((await res.json()).recovery_copies));
      setState("done");
    } catch {
      setError("Nothing was deleted. Check your connection and try again.");
      setState("asking");
    }
  };

  if (state === "done") {
    return (
      <div role="status" className="fixed inset-0 z-50 bg-page grid place-items-center p-6">
        <div className="max-w-md space-y-4">
          <h2 className="text-3xl display">Your application is erased</h2>
          <p className="text-soft">Your name, contact details, resume and answers are deleted, and your private link no longer works.</p>
          {copies && <p className="text-sm text-mute">The database keeps short-lived recovery copies, which expire by themselves.</p>}
          <a href="/" className="inline-block underline underline-offset-4">Back to GlassBox</a>
        </div>
      </div>
    );
  }

  return (
    <section className="border-t border-line pt-5 text-sm text-soft space-y-3">
      <h2 className="font-semibold text-ink">Changed your mind?</h2>
      {state === "idle" ? (
        <button onClick={() => setState("asking")} className="underline underline-offset-4 hover:text-ink">Withdraw and erase my application</button>
      ) : (
        <>
          <p>
            This deletes your name, contact details, resume, answers and score, and withdraws you from the job. It can&rsquo;t be undone.
            If a recruiter has already decided, that decision and their reason stay in the audit record under your application number.
          </p>
          <div className="flex flex-wrap gap-3">
            <button onClick={erase} disabled={state === "working"} className="px-4 py-2 border border-bad text-bad font-medium hover:bg-bad-tint disabled:opacity-50">
              {state === "working" ? "Erasing" : "Erase everything"}
            </button>
            <button onClick={() => setState("idle")} disabled={state === "working"} className="px-4 py-2 border border-line">Keep it</button>
          </div>
          {error && <p role="alert" className="text-bad">{error}</p>}
        </>
      )}
    </section>
  );
}
