import { useEffect, useState } from 'react';

const SLOW_AFTER = 3;

/**
 * Shown while waiting for the server's first answer. The free host sleeps when
 * nobody has used it for a while, and holds the first request until it is awake.
 */
export default function WakingServer({ failed = false, onRetry }) {
  const [seconds, setSeconds] = useState(0);

  useEffect(() => {
    if (failed) return undefined;
    const started = Date.now();
    setSeconds(0);
    const timer = setInterval(() => setSeconds(Math.floor((Date.now() - started) / 1000)), 1000);
    return () => clearInterval(timer);
  }, [failed]);

  if (failed) {
    return (
      <div role="alert" className="space-y-4">
        <h2 className="text-2xl display text-ink">The server is not answering</h2>
        <p className="text-sm text-mute max-w-md">Check your internet connection, then try again.</p>
        <button onClick={onRetry} className="px-4 py-2 rounded-lg text-sm font-medium bg-solid hover:bg-solid-hover text-on-solid">Try again</button>
      </div>
    );
  }
  if (seconds < SLOW_AFTER) return <p role="status" className="text-sm text-mute">Loading GlassBox</p>;
  return (
    <div className="space-y-3">
      <div role="status" className="space-y-3">
        <h2 className="text-2xl display text-ink">Waking up the server</h2>
        <p className="text-sm text-mute max-w-md">
          It sleeps when nobody is using it. This usually takes under a minute, and the page opens by itself.
        </p>
      </div>
      <p className="text-sm text-soft tabular-nums">{seconds} seconds so far</p>
    </div>
  );
}
