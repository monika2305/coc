import { Check, X } from "lucide-react";

const ROWS = [
  ["What you see", "One score", "Points for evidence, assessment and experience"],
  ["Name and college", "May be visible to the model", "Hidden, and never sent to the formula"],
  ["Who sets the score", "A model nobody can inspect", "A locked formula anyone can recompute"],
  ["When a recruiter disagrees", "Often leaves no trace", "Recorded, then checked for patterns"],
  ["What the candidate gets", "A yes or no", "The reasons, and a way to ask for a person"],
];

export default function BeforeAfter() {
  return (
    <section id="why-glassbox" className="scroll-mt-20 py-24 sm:py-32 px-6">
      <div className="max-w-6xl mx-auto">
        <h2 className="heading">Same applicant, two very different answers</h2>

        <table className="mt-10 w-full text-left block md:table">
          <thead className="hidden md:table-header-group">
            <tr className="text-lg">
              <td className="w-[24%]" />
              <th scope="col" className="w-[33%] pb-4 pr-6 font-semibold text-[#B9BFBC]">Black-box screener</th>
              <th scope="col" className="pb-4 px-6 pt-4 font-semibold bg-[#0D3B2C]">GlassBox</th>
            </tr>
          </thead>
          <tbody className="block md:table-row-group">
            {ROWS.map(([topic, before, after]) => (
              <tr key={topic} className="block md:table-row py-5 md:py-0 border-t border-white/10">
                <th scope="row" className="block md:table-cell md:py-5 pr-6 font-semibold align-top">{topic}</th>
                <td className="block md:table-cell py-3 md:py-5 pr-6 text-[#B9BFBC] align-top">
                  <span className="flex gap-2.5">
                    <X className="w-4 h-4 mt-1 shrink-0 text-[#FF7A6B]" aria-hidden="true" />
                    <span><span className="md:hidden">Black box: </span>{before}</span>
                  </span>
                </td>
                <td className="block md:table-cell p-3 md:px-6 md:py-5 bg-[#0D3B2C] align-top">
                  <span className="flex gap-2.5">
                    <Check className="w-4 h-4 mt-1 shrink-0 text-[#7BD7A0]" aria-hidden="true" />
                    <span><span className="md:hidden">GlassBox: </span>{after}</span>
                  </span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
