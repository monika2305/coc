import { useState } from 'react';
import { applicationLink } from '../api';

/** The candidate's only way back to their application, so say so plainly. */
export default function PrivateLink({ token }) {
  const [status, setStatus] = useState("");
  const link = applicationLink(token);

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(link);
      setStatus("Copied.");
    } catch {
      setStatus("Select the link and copy it.");
    }
  };

  return (
    <section className="text-left p-4 rounded-xl bg-[#EEF2FF] border border-[#E0E7FF] text-sm text-[#172033] space-y-2">
      <h4 className="font-semibold">Save your private link</h4>
      <p className="text-[#334155]">It opens your application and result later. Anyone who has it can act as you, so do not share it.</p>
      <div className="flex gap-2">
        <input readOnly value={link} aria-label="Your private link" onFocus={(e) => e.target.select()}
          className="flex-1 min-w-0 px-3 py-2 rounded-lg border border-[#E4E7EC] bg-white text-xs font-mono" />
        <button type="button" onClick={copy} className="px-4 py-2 rounded-lg bg-[#4F46E5] hover:bg-[#4338CA] text-white text-sm font-medium">Copy</button>
      </div>
      <p role="status" className="text-xs text-[#667085] empty:hidden">{status}</p>
    </section>
  );
}
