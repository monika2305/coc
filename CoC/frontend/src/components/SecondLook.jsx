const TEST = 0.9;
const GAP = 0.3;

/**
 * People the ranking may have undersold: they did well on the test, but their
 * resume names few of the skills. Points them out only. No score or rank changes.
 */
export default function SecondLook({ ranked, isRecommended, isCloseCall, onOpen }) {
  const missed = ranked.filter((c) => !isRecommended(c) && !isCloseCall(c)
    && c.assessment_score >= TEST && c.assessment_score - c.skill_score >= GAP)
    .sort((a, b) => (b.assessment_score - b.skill_score) - (a.assessment_score - a.skill_score));
  if (!missed.length) return null;

  return (
    <section className="border-l-2 border-warn pl-4 py-1 space-y-2">
      <h3 className="text-base font-semibold text-ink">
        Worth a second look: {missed.length} {missed.length === 1 ? "person" : "people"}
      </h3>
      <p className="text-sm text-soft max-w-2xl">
        They ranked low, but scored {TEST * 100}% or more on the test. Their resume may simply not mention what they can do.
      </p>
      <ul className="flex flex-wrap gap-2">
        {missed.map((c) => (
          <li key={c.candidate_id}>
            <button onClick={() => onOpen(c)} className="px-3 py-2 text-sm text-left bg-panel border border-line hover:bg-hover transition">
              <span className="font-semibold text-ink">{c.blind_label}</span>
              <span className="block text-xs text-mute tabular-nums">Test {Math.round(c.assessment_score * 100)}%, resume {Math.round(c.skill_score * 100)}%</span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
