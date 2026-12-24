import { useCallback, useEffect, useState } from 'react';
import { API_BASE, apiFetch } from '../api';

const card = "bg-white border border-[#E4E7EC] rounded-xl p-5 space-y-4";
const title = "text-base font-semibold text-[#172033]";
const button = "px-3 py-1.5 rounded-lg text-xs font-medium border border-[#E4E7EC] bg-white hover:bg-[#F8FAFC] text-[#172033]";
const percent = (v) => `${Math.round(v * 100)}%`;

const EMPTY_REASON = {
  INSUFFICIENT_DATA: "Not enough people in at least two groups to compare.",
  NO_POSITIVE_OUTCOMES: "Nobody has this outcome yet.",
};

function RatioTable({ caption, table, threshold }) {
  if (!table.rows.length) {
    return <p className="text-xs text-[#667085]"><strong>{caption}:</strong> {EMPTY_REASON[table.status]}</p>;
  }
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-xs text-left">
        <caption className="text-left font-semibold text-[#334155] pb-1">{caption}</caption>
        <thead className="text-[#667085]">
          <tr>
            <th className="py-1 pr-3 font-medium">Group</th>
            <th className="py-1 pr-3 font-medium text-right">Rate</th>
            <th className="py-1 pr-3 font-medium text-right">Impact ratio</th>
            <th className="py-1 font-medium text-right">p-value</th>
          </tr>
        </thead>
        <tbody className="tabular-nums text-[#172033]">
          {table.rows.map((r) => (
            <tr key={r.group} className="border-t border-[#E4E7EC]">
              <td className="py-1.5 pr-3">{r.group}</td>
              <td className="py-1.5 pr-3 text-right">{r.positive} of {r.applicants} ({percent(r.rate)})</td>
              <td className={`py-1.5 pr-3 text-right ${r.below_four_fifths ? "text-[#A82835] font-semibold" : ""}`}>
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
      {error && <p role="alert" className="p-3 rounded-lg bg-[#FAECEF] text-[#A82835] text-sm">{error}</p>}

      <section className={card}>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h3 className={title}>Audit ledger</h3>
          <button className={button} onClick={load}>Check again</button>
        </div>
        {check && (
          <div className={`p-3 rounded-lg text-sm ${check.intact ? "bg-[#EAF4EC] text-[#1E4620]" : "bg-[#FAECEF] text-[#A82835]"}`} role="status">
            <strong>{check.intact ? `Intact: ${check.entries} entries verified.` : `${check.problems.length} problem(s) found.`}</strong> {check.note}
            {check.problems.length > 0 && (
              <ul className="list-disc pl-5 mt-2">{check.problems.slice(0, 10).map((p, i) => <li key={i}>{p.message}</li>)}</ul>
            )}
            {check.unsealed_events > 0 && <p className="mt-1">{check.unsealed_events} older events predate the ledger and cannot be verified.</p>}
          </div>
        )}
        {check?.head && (
          <p className="text-xs text-[#667085] break-all">Latest entry {check.head.seq}: <code>{check.head.hash}</code></p>
        )}
        <details className="text-xs text-[#334155]">
          <summary className="cursor-pointer font-medium">Check against a saved audit report</summary>
          <form onSubmit={verifyAnchor} className="flex flex-wrap gap-2 mt-2">
            <input required type="number" min="1" aria-label="Entry number" placeholder="Entry number" value={anchor.seq}
              onChange={(e) => setAnchor({ ...anchor, seq: e.target.value })} className="w-28 px-2 py-1.5 border border-[#E4E7EC] rounded-lg" />
            <input required aria-label="Entry hash" placeholder="Hash from the report" value={anchor.hash}
              onChange={(e) => setAnchor({ ...anchor, hash: e.target.value })} className="flex-1 min-w-[12rem] px-2 py-1.5 border border-[#E4E7EC] rounded-lg" />
            <button className={button}>Compare</button>
          </form>
        </details>
        {ledger?.length > 0 && (
          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left">
              <thead className="text-[#667085]"><tr>
                <th className="py-1 pr-3 font-medium">Entry</th><th className="py-1 pr-3 font-medium">When</th>
                <th className="py-1 pr-3 font-medium">Event</th><th className="py-1 pr-3 font-medium">About</th>
                <th className="py-1 font-medium">By</th>
              </tr></thead>
              <tbody className="text-[#172033]">
                {ledger.map((e) => (
                  <tr key={e.seq} className="border-t border-[#E4E7EC]">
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
        {reviews.length === 0 && <p className="text-sm text-[#667085]">No open requests.</p>}
        {reviews.map((r) => (
          <div key={r.candidate_id} className="border-t border-[#E4E7EC] pt-3 text-sm space-y-2">
            <p><strong className="text-[#172033]">Candidate #{r.candidate_id.replace("C", "")}:</strong> {r.reason}</p>
            {can("review") ? <div className="flex flex-wrap gap-2">
              <input aria-label={`Outcome for candidate ${r.candidate_id}`} placeholder="What did you find?" value={outcomes[r.candidate_id] || ""}
                onChange={(e) => setOutcomes({ ...outcomes, [r.candidate_id]: e.target.value })}
                className="flex-1 min-w-[12rem] px-2 py-1.5 text-xs border border-[#E4E7EC] rounded-lg" />
              <button className={button} onClick={() => resolve(r.candidate_id)}>Close review</button>
            </div> : <p className="text-xs text-[#667085]">A reviewer or admin answers this.</p>}
          </div>
        ))}
      </section>

      {impact && (
        <section className={card}>
          <div>
            <h3 className={title}>Impact ratios</h3>
            <p className="text-sm text-[#667085] mt-1">
              {impact.advanced} of {impact.applicants} applicants advanced. Each group is compared with the group that does best.
              {impact.tied_at_median > 1 && ` ${impact.tied_at_median} people score exactly the median, so they are not counted as above it.`}
            </p>
          </div>
          {impact.attributes.map((a) => (
            <div key={a.attribute} className="border-t border-[#E4E7EC] pt-3 space-y-3">
              <h4 className="text-sm font-semibold text-[#172033]">{a.label}</h4>
              <div className="grid lg:grid-cols-2 gap-5">
                <RatioTable caption="Advanced by recruiters" table={a.selection} threshold={impact.threshold} />
                <RatioTable caption="Scored above the median" table={a.scoring} threshold={impact.threshold} />
              </div>
              {a.scoring.groups_withheld > 0 && (
                <p className="text-xs text-[#667085]">Groups with fewer than {impact.min_group_size} people are hidden to protect them.</p>
              )}
            </div>
          ))}
          <p className="text-xs text-[#667085]">{impact.disclaimer}</p>
        </section>
      )}
    </div>
  );
}
