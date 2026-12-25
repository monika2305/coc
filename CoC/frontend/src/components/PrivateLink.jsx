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
    <section className="text-left p-4 rounded-xl bg-tint border border-line text-sm text-ink space-y-2">
      <h4 className="font-semibold">Save your private link</h4>
      <p className="text-soft">It opens your application and result later. Anyone who has it can act as you, so do not share it.</p>
      <div className="flex gap-2">
        <input readOnly value={link} aria-label="Your private link" onFocus={(e) => e.target.select()}
          className="flex-1 min-w-0 px-3 py-2 rounded-lg border border-line bg-panel text-xs tabular-nums" />
        <button type="button" onClick={copy} className="px-4 py-2 rounded-lg bg-solid hover:bg-solid-hover text-on-solid text-sm font-medium">Copy</button>
      </div>
      <p role="status" className="text-xs text-mute empty:hidden">{status}</p>
    </section>
  );
}
