"use client";

import { useEffect } from "react";

/**
 * Scrolls to and marks the element named by the URL hash once the list that contains it has rendered.
 * Client-side navigation uses pushState, which never updates CSS :target, so the mark is a class.
 */
export function useHashTarget(ready: boolean) {
  useEffect(() => {
    const mark = () => {
      document.querySelectorAll(".fx-targeted").forEach((element) => element.classList.remove("fx-targeted"));
      const id = decodeURIComponent(window.location.hash.slice(1));
      const target = id ? document.getElementById(id) : null;
      if (!target) return;
      target.classList.add("fx-targeted");
      const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      target.scrollIntoView({ block: "center", behavior: reduce ? "auto" : "smooth" });
    };
    if (ready) mark();
    window.addEventListener("hashchange", mark);
    return () => window.removeEventListener("hashchange", mark);
  }, [ready]);
}
