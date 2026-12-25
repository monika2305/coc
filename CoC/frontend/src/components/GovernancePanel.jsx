import { useCallback, useEffect, useState } from 'react';
import { API_BASE, apiFetch } from '../api';
import HiringRules from './HiringRules';

const card = "bg-panel border border-line rounded-xl p-5 space-y-4";
const title = "text-base font-semibold text-ink";
const button = "px-3 py-1.5 rounded-lg text-xs font-medium border border-line bg-panel hover:bg-hover text-ink";
const percent = (v) => `${Math.round(v * 100)}%`;

const EMPTY_REASON = {
  INSUFFICIENT_DATA: "Not enough people in at least two groups to compare.",
  NO_POSITIVE_OUTCOMES: "Nobody has this outcome yet.",
};

function RatioTable({ caption, table, threshold }) {
  if (!table.rows.length) {
    return <p className="text-xs text-mute"><strong>{caption}:</strong> {EMPTY_REASON[table.status]}</p>;
  }
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-xs text-left">
        <caption className="text-left font-semibold text-soft pb-1">{caption}</caption>
        <thead className="text-mute">
          <tr>
            <th className="py-1 pr-3 font-medium">Group</th>
            <th className="py-1 pr-3 font-medium text-right">Rate</th>
            <th className="py-1 pr-3 font-medium text-right">Impact ratio</th>
            <th className="py-1 font-medium text-right">p-value</th>
          </tr>
        </thead>
        <tbody className="tabular-nums text-ink">
          {table.rows.map((r) => (
            <tr key={r.group} className="border-t border-line">
              <td className="py-1.5 pr-3">{r.group}</td>
              <td className="py-1.5 pr-3 text-right">{r.positive} of {r.applicants} ({percent(r.rate)})</td>
              <td className={`py-1.5 pr-3 text-right ${r.below_four_fifths ? "text-bad font-semibold" : ""}`}>
                {r.impact_ratio.toFixed(2)}{r.is_reference ? " (highest)" : r.below_four_fifths ? ` (below ${threshold.toFixed(2)})` : ""}
              </td>
              <td className="py-1.5 text-right">{r.p_value === null ? "" : r.p_value.toFixed(3)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default function GovernancePanel({ jobId, notify, can }) {
  const [ledger, setLedger] = useState(null);
  const [check, setCheck] = useState(null);
  const [impact, setImpact] = useState(null);
  const [reviews, setReviews] = useState([]);
  const [sway, setSway] = useState(null);
  const [outcomes, setOutcomes] = useState({});
  const [anchor, setAnchor] = useState({ seq: "", hash: "" });
  const [error, setError] = useState("");

  const mayReadImpact = can("impact");

  const load = useCallback(async () => {
    setError("");
    try {
      const get = async (path) => {
        const res = await apiFetch(`${API_BASE}${path}`);
        const body = await res.json();
        if (!res.ok) throw new Error(body.detail || "Request failed");
        return body;
      };
      // Reading the ratios is itself recorded, so read them before the ledger.
      if (jobId && mayReadImpact) setImpact(await get(`/job/${jobId}/impact-ratios`));
      setReviews((await get("/review-requests")).open);
      if (jobId) setSway(await get(`/job/${jobId}/decide-first`));
      setLedger((await get("/audit-ledger?limit=15")).entries);
      setCheck(await get("/audit-ledger/verify"));
    } catch (e) {
      setError(e.message);
    }
  }, [jobId, mayReadImpact]);

  useEffect(() => { load(); }, [load]);

  const verifyAnchor = async (e) => {
    e.preventDefault();
    const query = new URLSearchParams({ anchor_seq: anchor.seq, anchor_hash: anchor.hash.trim() });
    const res = await apiFetch(`${API_BASE}/audit-ledger/verify?${query}`);
    if (res.ok) setCheck(await res.json());
    else notify("Enter the entry number and hash printed in the report.", "error");
  };

  const saveLog = async () => {
    const res = await apiFetch(`${API_BASE}/audit-ledger/export`);
    if (!res.ok) return notify("The log could not be saved.", "error");
    const url = URL.createObjectURL(await res.blob());
    Object.assign(document.createElement("a"), { href: url, download: `glassbox-audit-log-${new Date().toISOString().slice(0, 10)}.json` }).click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };

  const resolve = async (candidateId) => {
    const res = await apiFetch(`${API_BASE}/candidate/${candidateId}/review-request/resolve`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ outcome: outcomes[candidateId] || "" }),
    });
    if (res.ok) load();
    else notify("Describe what you found before closing the review.", "error");
  };

  return (
    <div className="space-y-5">
      {error && <p role="alert" className="p-3 rounded-lg bg-bad-tint text-bad text-sm">{error}</p>}

      <section className={card}>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h3 className={title}>Audit ledger</h3>
          <div className="flex gap-2">
            <button className={button} onClick={load}>Check again</button>
            <button className={button} onClick={saveLog}>Save the log</button>
          </div>
        </div>
        {check && (
          <div className={`p-3 rounded-lg text-sm ${check.intact ? "bg-good-tint text-good" : "bg-bad-tint text-bad"}`} role="status">
            <strong>{check.intact ? `Intact: ${check.entries} entries verified.` : `${check.problems.length} problem(s) found.`}</strong> {check.note}
            {check.problems.length > 0 && (
              <ul className="list-disc pl-5 mt-2">{check.problems.slice(0, 10).map((p, i) => <li key={i}>{p.message}</li>)}</ul>
            )}
            {check.unsealed_events > 0 && <p className="mt-1">{check.unsealed_events} older events predate the ledger and cannot be verified.</p>}
          </div>
        )}
        {check?.head && (
          <p className="text-xs text-mute break-all">Latest entry {check.head.seq}: <code>{check.head.hash}</code></p>
        )}
        <p className="text-sm text-mute">
          Keep a saved copy somewhere else. Anyone can <a href="/check-log" target="_blank" rel="noreferrer" className="underline text-soft">check it on their own device</a>, without trusting this server.
        </p>
        <details className="text-xs text-soft">
          <summary className="cursor-pointer font-medium">Check against a saved audit report</summary>
          <form onSubmit={verifyAnchor} className="flex flex-wrap gap-2 mt-2">
            <input required type="number" min="1" aria-label="Entry number" placeholder="Entry number" value={anchor.seq}
              onChange={(e) => setAnchor({ ...anchor, seq: e.target.value })} className="w-28 px-2 py-1.5 border border-line rounded-lg" />
            <input required aria-label="Entry hash" placeholder="Hash from the report" value={anchor.hash}
              onChange={(e) => setAnchor({ ...anchor, hash: e.target.value })} className="flex-1 min-w-[12rem] px-2 py-1.5 border border-line rounded-lg" />
            <button className={button}>Compare</button>
          </form>
        </details>
        {ledger?.length > 0 && (
          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left">
              <thead className="text-mute"><tr>
                <th className="py-1 pr-3 font-medium">Entry</th><th className="py-1 pr-3 font-medium">When</th>
                <th className="py-1 pr-3 font-medium">Event</th><th className="py-1 pr-3 font-medium">About</th>
                <th className="py-1 font-medium">By</th>
              </tr></thead>
              <tbody className="text-ink">
                {ledger.map((e) => (
                  <tr key={e.seq} className="border-t border-line">
                    <td className="py-1.5 pr-3 tabular-nums">{e.seq}</td>
                    <td className="py-1.5 pr-3 whitespace-nowrap">{new Date(e.occurred_at).toLocaleString()}</td>
                    <td className="py-1.5 pr-3">{e.detail.step || e.event_type.replaceAll("_", " ").toLowerCase()}</td>
                    <td className="py-1.5 pr-3">{e.subject || "Workspace"}</td>
                    <td className="py-1.5">{e.actor}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className={card}>
        <h3 className={title}>Candidates asking for a human review</h3>
        {reviews.length === 0 && <p className="text-sm text-mute">No open requests.</p>}
        {reviews.map((r) => (
          <div key={r.candidate_id} className="border-t border-line pt-3 text-sm space-y-2">
            <p><strong className="text-ink">Candidate #{r.candidate_id.replace("C", "")}:</strong> {r.reason}</p>
            {can("review") ? <div className="flex flex-wrap gap-2">
              <input aria-label={`Outcome for candidate ${r.candidate_id}`} placeholder="What did you find? The applicant will read this." value={outcomes[r.candidate_id] || ""}
                onChange={(e) => setOutcomes({ ...outcomes, [r.candidate_id]: e.target.value })}
                className="flex-1 min-w-[12rem] px-2 py-1.5 text-xs border border-line rounded-lg" />
              <button className={button} onClick={() => resolve(r.candidate_id)}>Close review</button>
            </div> : <p className="text-xs text-mute">A reviewer or admin answers this.</p>}
          </div>
        ))}
      </section>

      {sway && (
        <section className={card}>
          <h3 className={title}>Does the score sway recruiters?</h3>
          {sway.disagreed === 0 ? (
            <p className="text-sm text-mute">No disagreements recorded yet. Recruiters add them in the Decide first tab.</p>
          ) : (
            <>
              <p className="text-sm text-soft">
                Recruiters decided on {sway.decided} applicants before seeing the score, and disagreed with it on {sway.disagreed}.
                {sway.close_calls > 0 && ` ${sway.close_calls} more ${sway.close_calls === 1 ? "was" : "were"} too close to call, so not counted.`}
              </p>
              <dl className="grid sm:grid-cols-3 gap-4">
                {[["Kept their choice", sway.kept], ["Switched after finding evidence", sway.missed_evidence], ["Switched because of the score", sway.trusted_score]].map(([name, n]) => (
                  <div key={name} className="border-t border-line-strong pt-3">
                    <dd className="text-2xl font-bold tabular-nums">{n}{sway.enough_to_judge && <span className="text-sm font-normal text-mute"> ({percent(n / sway.disagreed)})</span>}</dd>
                    <dt className="text-sm text-mute">{name}</dt>
                  </div>
                ))}
              </dl>
              {!sway.enough_to_judge && <p className="text-xs text-mute">Percentages appear after {sway.minimum} disagreements. Fewer would mislead.</p>}
            </>
          )}
        </section>
      )}

      {impact && (
        <section className={card}>
          <div>
            <h3 className={title}>Impact ratios</h3>
            <p className="text-sm text-mute mt-1">
              {impact.advanced} of {impact.applicants} applicants advanced. Each group is compared with the group that does best.
              {impact.tied_at_median > 1 && ` ${impact.tied_at_median} people score exactly the median, so they are not counted as above it.`}
            </p>
          </div>
          {impact.attributes.map((a) => (
            <div key={a.attribute} className="border-t border-line pt-3 space-y-3">
              <h4 className="text-sm font-semibold text-ink">{a.label}</h4>
              <div className="grid lg:grid-cols-2 gap-5">
                <RatioTable caption="Advanced by recruiters" table={a.selection} threshold={impact.threshold} />
                <RatioTable caption="Scored above the median" table={a.scoring} threshold={impact.threshold} />
              </div>
              {a.scoring.groups_withheld > 0 && (
                <p className="text-xs text-mute">Groups with fewer than {impact.min_group_size} people are hidden to protect them.</p>
              )}
            </div>
          ))}
          <p className="text-xs text-mute">{impact.disclaimer}</p>
        </section>
      )}

      <HiringRules />
    </div>
  );
}
