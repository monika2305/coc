import { useEffect, useRef } from 'react';

const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), summary, [tabindex="0"]';

/** Backdrop for a pop-up: Escape closes it, Tab stays inside, and focus goes back afterwards. */
export default function Modal({ label, onClose, children }) {
  const box = useRef(null);

  useEffect(() => {
    const before = document.activeElement;
    box.current.focus();
    return () => before?.focus?.({ preventScroll: true });
  }, []);

  const onKeyDown = (event) => {
    if (event.key === "Escape") {
      event.stopPropagation();
      return onClose();
    }
    if (event.key !== "Tab") return;
    const items = [...box.current.querySelectorAll(FOCUSABLE)].filter((el) => el.offsetParent);
    if (!items.length) return;
    const edge = event.shiftKey ? items[0] : items.at(-1);
    if (document.activeElement === edge || document.activeElement === box.current && event.shiftKey) {
      event.preventDefault();
      (event.shiftKey ? items.at(-1) : items[0]).focus();
    }
  };

  return (
    <div ref={box} role="dialog" aria-modal="true" aria-label={label} tabIndex={-1} onKeyDown={onKeyDown}
      className="fixed inset-0 z-50 bg-black/70 flex items-center justify-center p-4 outline-none">
      {children}
    </div>
  );
}
