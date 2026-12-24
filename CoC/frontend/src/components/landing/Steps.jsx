// Who does what, in order. The right-hand column is the point of the product.
const STEPS = [
  ["Read the job", "Gemini turns the job description into a list of requirements.", "AI"],
  ["Read the resume", "Name and contact details are set aside first. Then Gemini looks for evidence of each skill.", "AI"],
  ["Compare the two", "A language model matches meaning, so different words for the same skill still count.", "AI"],
  ["Score", "Evidence 50, assessment 30, experience 20. The formula is locked, and no AI can change it.", "Rule"],
  ["Test the score", "Decision X-Ray swaps details like college and career gap, then scores again.", "Rule"],
  ["Decide", "A recruiter selects or rejects. The choice goes in the audit log, with who made it.", "Person"],
  ["Check the recruiter", "The Override Auditor looks for groups that keep being overruled.", "Rule"],
];

const TONE = { AI: "text-[#8FB8AA]", Rule: "text-white", Person: "text-[#FF7A6B]" };

export default function Steps() {
  return (
    <section id="how-it-works" className="scroll-mt-20 py-24 sm:py-32 px-6">
      <div className="max-w-6xl mx-auto">
        <h2 className="heading max-w-[18ch]">AI interprets. Rules decide. Humans remain accountable.</h2>
        <ol className="mt-14">
          {STEPS.map(([title, text, who]) => (
            <li key={title} className="grid grid-cols-[1fr_auto] md:grid-cols-[1fr_1.4fr_5rem] gap-x-8 gap-y-2 py-6 border-t border-white/15 items-baseline">
              <h3 className="text-xl sm:text-2xl font-semibold">{title}</h3>
              <p className="order-3 md:order-none col-span-2 md:col-span-1 text-[#A3A8A6] text-base leading-relaxed max-w-[52ch]">{text}</p>
              <span className={`font-semibold md:text-right ${TONE[who]}`}>{who}</span>
            </li>
          ))}
        </ol>
      </div>
    </section>
  );
}
