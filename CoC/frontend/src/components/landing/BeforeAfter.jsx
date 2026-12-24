import { ArrowRight, Check, X } from "lucide-react";

const ROWS = [
  ["What you see", "One score", "Points for evidence, assessment and experience"],
  ["Name and college", "May be visible to the model", "Hidden, and never sent to the formula"],
  ["Who sets the score", "A model nobody can inspect", "A locked formula anyone can recompute"],
  ["When a recruiter disagrees", "Often leaves no trace", "Recorded, then checked for patterns"],
  ["What the candidate gets", "A yes or no", "The reasons, and a way to ask for a person"],
];

export default function BeforeAfter({ onNavigate }) {
  return (
    <section id="why-glassbox" className="scroll-mt-20 py-20 sm:py-24 px-6">
      <div className="max-w-6xl mx-auto">
        <h2 className="text-3xl sm:text-4xl font-extrabold text-balance">Same applicant, two very different answers</h2>

        <table className="mt-10 w-full text-left block md:table">
          <thead className="hidden md:table-header-group">
            <tr className="text-lg">
              <td className="w-[24%]" />
              <th scope="col" className="w-[33%] pb-4 pr-6 font-semibold text-[#94A3B8]">Black-box screener</th>
              <th scope="col" className="pb-4 px-6 pt-4 font-semibold rounded-t-2xl bg-[#1A2B52]">GlassBox</th>
            </tr>
          </thead>
          <tbody className="block md:table-row-group">
            {ROWS.map(([topic, before, after], i) => (
              <tr key={topic} className="block md:table-row py-5 md:py-0 border-t border-white/10">
                <th scope="row" className="block md:table-cell md:py-5 pr-6 font-semibold align-top">{topic}</th>
                <td className="block md:table-cell py-3 md:py-5 pr-6 text-[#94A3B8] align-top">
                  <span className="flex gap-2.5">
                    <X className="w-4 h-4 mt-1 shrink-0 text-[#F87171]" aria-hidden="true" />
                    <span><span className="md:hidden">Black box: </span>{before}</span>
                  </span>
                </td>
                <td className={`block md:table-cell p-3 md:px-6 md:py-5 bg-[#1A2B52] rounded-lg md:rounded-none align-top ${i === ROWS.length - 1 ? "md:rounded-b-2xl" : ""}`}>
                  <span className="flex gap-2.5">
                    <Check className="w-4 h-4 mt-1 shrink-0 text-[#4ADE80]" aria-hidden="true" />
                    <span><span className="md:hidden">GlassBox: </span>{after}</span>
                  </span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>

        <button
          onClick={() => onNavigate("/hr")}
          className="mt-10 px-6 py-3.5 rounded-xl font-semibold bg-[#315FCE] hover:bg-[#2563EB] transition flex items-center gap-2"
        >
          See it with 20 sample candidates <ArrowRight className="w-4 h-4" aria-hidden="true" />
        </button>
      </div>
    </section>
  );
}
