import { useEffect, useState } from 'react';
import { API_BASE, apiFetch } from '../api';

/** Shown to a candidate after applying: how the result was reached, and how to question it. */
export default function CandidateExplanation({ candidateId }) {
  const [data, setData] = useState(null);
  const [failed, setFailed] = useState(false);
  const [reason, setReason] = useState("");
  const [status, setStatus] = useState("");

  useEffect(() => {
    let live = true;
    apiFetch(`${API_BASE}/candidate/${candidateId}/explanation`)
      .then((res) => (res.ok ? res.json() : Promise.reject(new Error(res.status))))
      .then((body) => live && setData(body))
      .catch(() => live && setFailed(true));
    return () => { live = false; };
  }, [candidateId]);

  const askForReview = async (e) => {
    e.preventDefault();
    try {
      const res = await apiFetch(`${API_BASE}/candidate/${candidateId}/review-request`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ reason }),
      });
      if (res.ok) setData((d) => ({ ...d, review_requested: true }));
      else setStatus("Your request was not sent. Please try again.");
    } catch {
      setStatus("Your request was not sent. Check your connection and try again.");
    }
  };

  if (failed) return <p className="text-sm text-mute">Your explanation could not be loaded. Your application was still received.</p>;
  if (!data) return <p className="text-sm text-mute">Loading your explanation…</p>;

  return (
    <section className="text-left border-t border-line pt-6 mt-2 space-y-6 text-sm text-soft">
      {data.outcome && (
        <div className={`border-l-2 pl-4 py-1 ${data.outcome.advanced ? "border-good" : "border-line-strong"}`}>
          <h4 className="text-lg font-semibold text-ink">
            {data.outcome.advanced ? "You are moving forward" : "You are not moving forward this time"}
          </h4>
          <p className="mt-1 text-base whitespace-pre-line">{data.outcome.message}</p>
          <p className="mt-2 text-xs text-mute">Written by a person on the hiring team. If something in it is wrong, ask for a review below.</p>
        </div>
      )}
      <div>
        <h4 className="text-base font-semibold text-ink">How your application was read</h4>
        <p className="mt-1">{data.decided_by}</p>
      </div>

      <ul className="space-y-3">
        {data.components.map((c) => (
          <li key={c.key}>
            <div className="flex justify-between gap-3">
              <span className="font-medium text-ink">{c.label}</span>
              <span className="tabular-nums shrink-0">{c.points} of {Math.round(c.weight * 100)} points</span>
            </div>
            <div className="h-2 rounded-full bg-raised mt-1" aria-hidden="true">
              <div className="h-2 rounded-full bg-solid" style={{ width: `${c.value * 100}%` }} />
            </div>
            <p className="text-xs text-mute mt-1">{c.detail}</p>
          </li>
        ))}
      </ul>

      {data.what_would_change_it.length > 0 && (
        <div>
          <h5 className="font-semibold text-ink">What would change it</h5>
          <ul className="mt-2 space-y-1">
            {data.what_would_change_it.map((w) => (
              <li key={w.change} className="flex justify-between gap-3">
                <span>{w.change}</span>
                <span className="tabular-nums shrink-0">+{w.points}</span>
              </li>
            ))}
          </ul>
        </div>
      )}

      <div>
        <h5 className="font-semibold text-ink">Never used in your score</h5>
        <ul className="mt-2 list-disc pl-5 space-y-1">
          {data.not_used.map((n) => <li key={n}>{n}</li>)}
        </ul>
      </div>

      {data.review_answer && !data.review_requested && (
        <div className="border-l-2 border-line-strong pl-4">
          <h5 className="font-semibold text-ink">Answer to your review</h5>
          <p className="mt-1 whitespace-pre-line">{data.review_answer}</p>
        </div>
      )}

      {data.review_requested ? (
        <p role="status" className="p-3 rounded-lg bg-good-tint text-good">Your request for a human review is recorded. The hiring team can see it.</p>
      ) : (
        <form onSubmit={askForReview} className="space-y-2">
          <label htmlFor="review-reason" className="font-semibold text-ink">Something wrong? Ask a person to look again</label>
          <textarea
            id="review-reason"
            required
            minLength={10}
            maxLength={1000}
            rows={3}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            placeholder="For example: my resume lists FastAPI under projects, but it was not found."
            className="w-full border border-line rounded-lg px-3 py-2"
          />
          <button className="px-4 py-2 rounded-lg bg-solid hover:bg-solid-hover text-on-solid text-sm font-medium">Ask for a review</button>
          <p role="status" className="text-bad">{status}</p>
        </form>
      )}
    </section>
  );
}
