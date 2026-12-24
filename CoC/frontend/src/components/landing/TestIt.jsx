import { useState } from "react";
import XRayToy from "./XRayToy";
import WeightSlider from "./WeightSlider";
import CheatTheLog from "./CheatTheLog";

const TESTS = [
  { id: "name", label: "Change the name", Test: XRayToy },
  { id: "weights", label: "Move the weights", Test: WeightSlider },
  { id: "log", label: "Cheat the log", Test: CheatTheLog },
];

/** Three ways to test GlassBox, one at a time. Each keeps its state. */
export default function TestIt() {
  const [open, setOpen] = useState(0);

  const onKeyDown = (event) => {
    const by = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
    if (!by) return;
    const next = (open + by + TESTS.length) % TESTS.length;
    setOpen(next);
    event.currentTarget.children[next].focus();
  };

  return (
    <section id="test-it" className="scroll-mt-16 px-6 py-14 sm:py-20">
      <div className="max-w-6xl mx-auto">
        <div role="tablist" aria-label="Test GlassBox yourself" onKeyDown={onKeyDown} className="flex border-b border-white/20">
          {TESTS.map(({ id, label }, index) => (
            <button
              key={id}
              role="tab"
              id={`tab-${id}`}
              aria-controls={`test-${id}`}
              aria-selected={index === open}
              tabIndex={index === open ? 0 : -1}
              onClick={() => setOpen(index)}
              className="test-tab"
            >
              {label}
            </button>
          ))}
        </div>
        {TESTS.map(({ id, Test }, index) => (
          <div key={id} role="tabpanel" id={`test-${id}`} aria-labelledby={`tab-${id}`} hidden={index !== open} className="pt-10 lg:min-h-[38rem]">
            <Test />
          </div>
        ))}
      </div>
    </section>
  );
}
