const EU = "https://artificialintelligenceact.eu/article";
const NYC = "https://www.nyc.gov/site/dca/about/automated-employment-decision-tools.page";
const CALIFORNIA = "https://calcivilrights.ca.gov/2025/06/30/civil-rights-council-secures-approval-for-regulations-to-protect-against-employment-discrimination-related-to-artificial-intelligence/";
const INDIA = "https://www.dpdpa.com/dpdpa2023/chapter-3/section12.html";

const YES = "Covered", PART = "Partly", NO = "Not covered";

const RULES = [
  { ask: "A person can overrule the software, and knows people tend to over-trust it", status: YES,
    from: [["EU AI Act, Article 14", `${EU}/14/`, "from December 2027"]],
    here: "Decide first measures how far the score sways each recruiter. Going against it takes a written reason, never permission." },
  { ask: "Applicants can correct their details and have them erased", status: YES,
    from: [["India's DPDP Act, section 12", INDIA, "from May 2027"]],
    here: "They can replace their resume, or erase everything, from their private link. The log records the erasure and still verifies." },
  { ask: "Someone affected by a decision can get it explained", status: PART,
    from: [["EU AI Act, Article 86", `${EU}/86/`]],
    here: "Applicants see how each part of the score was reached, can ask a person to look again, and read what the recruiter wrote to them.",
    gap: "Writing to them is optional for the recruiter." },
  { ask: "Keep the records", status: PART,
    from: [["California, four years", CALIFORNIA, "since October 2025"], ["EU AI Act, Article 26, six months", `${EU}/26/`, "from December 2027"]],
    here: "Every decision is sealed in the log, and GlassBox never deletes old ones by itself. The whole log can be saved, and checked by anyone.",
    gap: "Nobody is reminded to save a copy, and the public demo server is wiped when it restarts." },
  { ask: "Tell applicants before software judges them", status: PART,
    from: [["New York City, Local Law 144, 10 business days ahead", NYC]],
    here: "The application form explains the software and the score before anything is sent.",
    gap: "There is no 10-day wait." },
  { ask: "Publish a yearly bias audit by someone independent", status: NO,
    from: [["New York City, Local Law 144", NYC]],
    here: "The impact ratios on this page use the same arithmetic, so an auditor would have a start.",
    gap: "GlassBox checking itself is not independent, and it does not ask applicants their sex or race." },
];

const tone = { [YES]: "text-good", [PART]: "text-warn", [NO]: "text-bad" };

export default function HiringRules() {
  return (
    <section className="bg-panel border border-line rounded-xl p-5 space-y-4">
      <div>
        <h3 className="text-base font-semibold text-ink">What hiring rules ask for</h3>
        <p className="text-sm text-mute mt-1">Where GlassBox helps, and where it does not.</p>
      </div>
      <ul>
        {RULES.map((rule) => (
          <li key={rule.ask} className="border-t border-line py-4 grid md:grid-cols-[minmax(0,2fr)_minmax(0,3fr)_7rem] gap-x-8 gap-y-2 text-sm">
            <div>
              <h4 className="font-semibold text-ink">{rule.ask}</h4>
              {rule.from.map(([name, url, when]) => (
                <p key={name} className="mt-1 text-xs text-mute">
                  <a href={url} target="_blank" rel="noreferrer" className="underline underline-offset-2 hover:text-ink">{name}</a>{when && `, ${when}`}
                </p>
              ))}
            </div>
            <div className="text-soft space-y-1">
              <p>{rule.here}</p>
              {rule.gap && <p className="text-mute">Missing: {rule.gap}</p>}
            </div>
            <p className={`font-semibold md:text-right ${tone[rule.status]}`}>{rule.status}</p>
          </li>
        ))}
      </ul>
      <p className="text-xs text-mute">Checked in December 2026. This is not legal advice. Which rules apply depends on where you hire.</p>
    </section>
  );
}
