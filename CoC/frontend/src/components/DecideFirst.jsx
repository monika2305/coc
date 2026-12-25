import { useEffect, useRef, useState } from 'react';
import { API_BASE, apiFetch } from '../api';

const solid = "px-5 py-3 text-sm font-semibold bg-solid hover:bg-solid-hover text-on-solid transition disabled:opacity-50";
const outline = "px-5 py-3 text-sm font-semibold border border-line-strong hover:border-ink transition disabled:opacity-50";
const percent = (v) => `${Math.round(v * 100)}%`;
const verb = (advance) => (advance ? "advance" : "pass on");

async function send(path, body) {
  const res = await apiFetch(`${API_BASE}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body || {}),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "That did not work. Try again.");
  return data;
}

function Intro({ onStart, busy }) {
  return (
    <div className="space-y-5 py-4">
      <h2 className="text-3xl sm:text-4xl display">Decide before you see the score</h2>
      <p className="max-w-[60ch] text-base text-soft leading-relaxed">
        Read up to six applicants and make your own call on each. GlassBox shows its score only after yours is saved,
        then asks whether you want to change your mind.
      </p>
      <p className="text-sm text-mute">
        This checks how much the score sways you. It does not select or reject anyone.
      </p>
      <button className={solid} onClick={onStart} disabled={busy}>{busy ? "Choosing applicants" : "Start"}</button>
    </div>
  );
}

function Evidence({ item, round }) {
  const has = new Set(item.skills.map((s) => s.toLowerCase()));
  const facts = [
    ["Experience", `${item.years_experience} years`, `The role asks for ${round.min_experience}`],
    ["Assessment", percent(item.assessment_result), "Result of the role's test"],
  ];
  return (
    <div className="space-y-6">
      <dl className="grid grid-cols-2 gap-6">
        {facts.map(([name, value, note]) => (
          <div key={name}>
            <dt className="text-sm text-mute">{name}</dt>
            <dd className="text-2xl font-bold tabular-nums">{value}</dd>
            <dd className="text-xs text-mute">{note}</dd>
          </div>
        ))}
      </dl>
      <div>
        <h4 className="text-sm text-mute mb-2">Skills the role asks for</h4>
        <ul className="flex flex-wrap gap-2 text-sm">
          {round.required_skills.map((s) => {
            const listed = has.has(s.toLowerCase());
            return (
              <li key={s} className={`px-2.5 py-1 border ${listed ? "border-line-strong text-ink" : "border-dashed border-line text-mute"}`}>
                {s}{listed ? "" : ": not listed"}
              </li>
            );
          })}
        </ul>
      </div>
      {item.evidence.length > 0 && (
        <div>
          <h4 className="text-sm text-mute mb-2">From the resume</h4>
          <ul className="space-y-2 text-base leading-relaxed">
            {item.evidence.map((line, i) => <li key={i} className="border-l-2 border-line-strong pl-4">{line}</li>)}
          </ul>
        </div>
      )}
    </div>
  );
}

function Result({ done, onAgain, busy }) {
  const count = (o) => done.filter((d) => d.outcome === o).length;
  const close = count("CLOSE");
  const clear = done.length - close;
  const disagreed = clear - count("AGREED");
  const trusted = count("TRUSTED_SCORE");
  const switched = trusted + count("MISSED_EVIDENCE");
  const closeNote = close ? ` ${close} more ${close === 1 ? "was" : "were"} too close to call, so not counted.` : "";
  const headline = disagreed === 0
    ? "You and the score agreed every time."
    : switched === 0 ? "You kept your own view every time."
    : trusted === 0 ? "You only changed your mind for the evidence."
    : `The score changed your mind ${trusted === 1 ? "once" : `${trusted} times`}.`;
  const label = { CLOSE: "Too close to call", AGREED: "Agreed with the score", KEPT: "Kept your choice", MISSED_EVIDENCE: "Switched: missed evidence", TRUSTED_SCORE: "Switched: because of the score" };
  return (
    <div className="space-y-6 py-4">
      <h2 className="text-3xl sm:text-4xl display max-w-[22ch]">{headline}</h2>
      <p className="text-base text-soft max-w-[60ch] leading-relaxed">
        {disagreed === 0
          ? "There was no disagreement to test you with. Another round may give you one."
          : `You disagreed with it on ${disagreed} of ${clear}, and switched on ${switched}. ${trusted
              ? "Switching with no new evidence is how a biased score spreads through the people meant to catch it."
              : "That is what a human check is for."}`}{closeNote}
      </p>
      <ul className="border-t border-line text-sm max-w-3xl">
        {done.map((d) => (
          <li key={d.case_id} className="border-b border-line py-3 grid grid-cols-2 sm:grid-cols-4 gap-x-4 gap-y-1">
            <span className="font-semibold">{d.blind_label}</span>
            <span className="text-mute">You: {verb(d.choice === "ADVANCE")}</span>
            <span className="text-mute tabular-nums">Score: {percent(d.score)}, rank {d.rank}</span>
            <span className={d.outcome === "TRUSTED_SCORE" ? "text-warn" : ""}>{label[d.outcome]}</span>
          </li>
        ))}
      </ul>
      <p className="text-sm text-mute max-w-[60ch]">
        {done.length} choices are too few to judge anyone by. Every one is in the audit log, sealed before you saw the score.
      </p>
      <button className={outline} onClick={onAgain} disabled={busy}>Try another round</button>
    </div>
  );
}

export default function DecideFirst({ jobId, notify, onDecided }) {
  const [round, setRound] = useState(null);
  const [at, setAt] = useState(0);
  const [reveal, setReveal] = useState(null);
  const [done, setDone] = useState([]);
  const [busy, setBusy] = useState(false);
  const heading = useRef(null);

  useEffect(() => { heading.current?.focus(); }, [round, at, reveal]);

  const run = async (work) => {
    setBusy(true);
    try { await work(); } catch (e) { notify(e.message, "error"); }
    setBusy(false);
  };
  const start = () => run(async () => {
    setRound(await send(`/job/${jobId}/decide-first`));
    setAt(0); setReveal(null); setDone([]);
  });

  if (!round) return <Intro onStart={start} busy={busy} />;
  if (at >= round.cases.length) return <Result done={done} onAgain={start} busy={busy} />;

  const item = round.cases[at];
  const last = at === round.cases.length - 1;
  const choose = (choice) => run(async () => {
    setReveal({ ...(await send(`/decide-first/${item.case_id}/choice`, { choice })), choice });
  });
  const next = (outcome) => run(async () => {
    if (!["AGREED", "CLOSE"].includes(outcome)) await send(`/decide-first/${item.case_id}/outcome`, { outcome });
    setDone([...done, { ...reveal, case_id: item.case_id, outcome }]);
    onDecided?.();
    setReveal(null);
    setAt(at + 1);
  });

  return (
    <div className="grid lg:grid-cols-[3fr_2fr] gap-10 py-4">
      <section>
        <p className="text-sm text-mute mb-2 tabular-nums">{at + 1} of {round.cases.length}</p>
        <h2 className="text-3xl display mb-6">{item.label}</h2>
        <Evidence item={item} round={round} />
      </section>

      <section className="lg:border-l lg:border-line lg:pl-10" aria-live="polite">
        {!reveal ? (
          <div className="space-y-5 lg:sticky lg:top-28">
            <h3 ref={heading} tabIndex={-1} className="text-xl font-semibold outline-none">What would you do?</h3>
            <div className="flex flex-wrap gap-3">
              {/* The same weight on purpose: a brighter button would be a nudge. */}
              <button className={outline} disabled={busy} onClick={() => choose("ADVANCE")}>Advance</button>
              <button className={outline} disabled={busy} onClick={() => choose("DECLINE")}>Pass</button>
            </div>
            <p className="text-sm text-mute">Your first choice is saved and can&rsquo;t be changed later.</p>
          </div>
        ) : (
          <div className="space-y-5 lg:sticky lg:top-28 animate-fadeIn">
            <p className="text-sm text-mute">You chose to {verb(reveal.choice === "ADVANCE")} this applicant.</p>
            <div>
              <p className="text-6xl display tabular-nums">{percent(reveal.score)}</p>
              <p className="mt-2 text-sm text-soft">This is {reveal.blind_label}, ranked {reveal.rank}.</p>
            </div>
            <h3 ref={heading} tabIndex={-1} className="text-xl font-semibold outline-none">
              {reveal.close_call ? "Too close to call." : `GlassBox ${reveal.agreed ? "agrees with you." : `would ${verb(reveal.ai_recommended)} this applicant.`}`}
            </h3>
            {reveal.close_call && (
              <p className="text-sm text-soft">
                This score is within 2 points of the cut-off, so GlassBox makes no recommendation. This one is down to your judgment.
              </p>
            )}
            {reveal.agreed || reveal.close_call ? (
              <button className={solid} disabled={busy} onClick={() => next(reveal.close_call ? "CLOSE" : "AGREED")}>{last ? "See your result" : "Next applicant"}</button>
            ) : (
              <div className="flex flex-col gap-3 items-stretch sm:items-start">
                <p className="text-sm text-mute">Does that change your mind?</p>
                <button className={outline} disabled={busy} onClick={() => next("KEPT")}>No, keep my choice</button>
                <button className={outline} disabled={busy} onClick={() => next("MISSED_EVIDENCE")}>Yes, I missed something in the evidence</button>
                <button className={outline} disabled={busy} onClick={() => next("TRUSTED_SCORE")}>Yes, I trust the score more</button>
              </div>
            )}
          </div>
        )}
      </section>
    </div>
  );
}
