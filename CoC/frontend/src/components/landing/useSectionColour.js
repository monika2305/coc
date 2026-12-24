import { useEffect, useRef } from "react";

/**
 * Colours the page after the section crossing the middle of the screen.
 * Each section names its colour with data-colour; landing.css fades between them.
 */
export default function useSectionColour() {
  const page = useRef(null);

  useEffect(() => {
    const middle = new IntersectionObserver((entries) => {
      const current = entries.find((entry) => entry.isIntersecting);
      if (current) page.current.style.setProperty("--page", current.target.dataset.colour);
    }, { rootMargin: "-50% 0px -50% 0px" });
    page.current.querySelectorAll("[data-colour]").forEach((section) => middle.observe(section));
    return () => middle.disconnect();
  }, []);

  return page;
}
