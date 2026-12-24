import { useEffect, useRef } from "react";
import { startFloatingBoxes } from "./floatingBoxes";

/** Glass boxes behind the page that visitors can push and throw. */
export default function BoxField() {
  const canvas = useRef(null);

  useEffect(() => {
    const field = startFloatingBoxes(canvas.current, {
      page: canvas.current.closest(".landing"),
      still: window.matchMedia("(prefers-reduced-motion: reduce)").matches,
    });
    return field.destroy;
  }, []);

  return <canvas ref={canvas} className="box-field" aria-hidden="true" />;
}
