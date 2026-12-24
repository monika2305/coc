import { useEffect, useRef } from "react";
import { startGlassWall } from "./wallShader";

/** Fixed behind the page; drawn only while its parent section is on screen. */
export default function GlassWall() {
  const canvas = useRef(null);

  useEffect(() => {
    const wall = startGlassWall(canvas.current, {
      still: window.matchMedia("(prefers-reduced-motion: reduce)").matches,
    });
    if (!wall) return undefined;
    const sight = new IntersectionObserver(([entry]) => wall.setVisible(entry.isIntersecting));
    sight.observe(canvas.current.parentElement);
    return () => {
      sight.disconnect();
      wall.destroy();
    };
  }, []);

  return <canvas ref={canvas} className="glass-wall" aria-hidden="true" />;
}
