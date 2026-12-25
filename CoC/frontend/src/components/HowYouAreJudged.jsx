const pct = (weight) => `${Math.round(weight * 1000) / 10}%`;

/** Told to applicants before they send anything: what software does, and what a person does. */
export default function HowYouAreJudged({ weights }) {
  return (
    <section aria-labelledby="judged" className="border-l-2 border-accent pl-4 space-y-2 text-sm text-soft">
      <h3 id="judged" className="font-semibold text-ink">Before you apply: how software is used</h3>
      <ul className="space-y-1 list-disc pl-4">
        <li>
          Software reads your resume and gives a score: {pct(weights.skills)} the skills this role asks for,{" "}
          {pct(weights.assessment)} your answers to the role questions, {pct(weights.experience)} years of experience.
        </li>
        <li>Your name, contact details and college stay hidden from the recruiter while they compare applicants.</li>
        <li>The score is a suggestion. A person makes the decision.</li>
        <li>You will see how your score was reached, and can ask a person to look again.</li>
      </ul>
    </section>
  );
}
