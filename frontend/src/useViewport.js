import { useLayoutEffect, useState } from "react";

const compactQuery = "(max-width: 960px)";

export function useCompactLayout() {
  const [compact, setCompact] = useState(() => window.matchMedia(compactQuery).matches);
  useLayoutEffect(() => {
    const query = window.matchMedia(compactQuery);
    const change = () => setCompact(query.matches);
    query.addEventListener("change", change);
    return () => query.removeEventListener("change", change);
  }, []);
  return compact;
}

// iOS can pan the visual viewport instead of resizing the layout viewport
// when the keyboard opens. Leave pinch zoom under the browser's control.
export function useVisualViewport() {
  useLayoutEffect(() => {
    const view = window.visualViewport;
    if (!view) return;
    const root = document.documentElement;
    let frame;
    function update() {
      if (Math.abs(view.scale - 1) > 0.01) return;
      root.style.setProperty("--view-height", `${view.height}px`);
      root.style.setProperty("--view-top", `${view.offsetTop}px`);
      const input = document.activeElement;
      if (input?.matches("input, textarea")) {
        const rect = input.getBoundingClientRect();
        if (rect.bottom > view.offsetTop + view.height || rect.top < view.offsetTop) {
          input.scrollIntoView({ block: "nearest" });
        }
      }
    }
    function schedule() {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(update);
    }
    update();
    view.addEventListener("resize", schedule);
    view.addEventListener("scroll", schedule);
    return () => {
      cancelAnimationFrame(frame);
      view.removeEventListener("resize", schedule);
      view.removeEventListener("scroll", schedule);
      root.style.removeProperty("--view-height");
      root.style.removeProperty("--view-top");
    };
  }, []);
}
