import { useRef, useState } from "react";
import XRayToy from "./XRayToy";
import WeightSlider from "./WeightSlider";
import CheatTheLog from "./CheatTheLog";

const TESTS = [
  { id: "name", label: "Change the name", colour: "#0c2f52", Test: XRayToy },
  { id: "weights", label: "Move the weights", colour: "#0d3b2c", Test: WeightSlider },
  { id: "log", label: "Cheat the log", colour: "#43100a", Test: CheatTheLog },
];

/** Three ways to test GlassBox, one at a time. Each keeps its state and its page colour. */
export default function TestIt() {
  const [open, setOpen] = useState(0);
  const section = useRef(null);

  const show = (index) => {
    setOpen(index);
    section.current.closest(".landing").style.setProperty("--page", TESTS[index].colour);
  };
  const onKeyDown = (event) => {
    const by = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
    if (!by) return;
    const next = (open + by + TESTS.length) % TESTS.length;
    show(next);
    event.currentTarget.children[next].focus();
  };

  return (
    <section ref={section} id="test-it" data-colour={TESTS[open].colour} className="scroll-mt-16 px-6 py-14 sm:py-20">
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
              onClick={() => show(index)}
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
