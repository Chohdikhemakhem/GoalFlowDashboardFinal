import { forwardRef, useCallback, useLayoutEffect, useState } from "react";

function setForwardedRef(ref, value) {
  if (typeof ref === "function") {
    ref(value);
  } else if (ref) {
    ref.current = value;
  }
}

/** Defers a Recharts mount until its parent has a usable layout box. */
const ChartViewport = forwardRef(function ChartViewport({ children, ...props }, forwardedRef) {
  const [node, setNode] = useState(null);
  const [isMeasured, setIsMeasured] = useState(false);

  const assignNode = useCallback((nextNode) => {
    setForwardedRef(forwardedRef, nextNode);
    setNode(nextNode);
  }, [forwardedRef]);

  useLayoutEffect(() => {
    if (!node) return undefined;

    const update = () => {
      const { width, height } = node.getBoundingClientRect();
      setIsMeasured(width > 0 && height > 0);
    };
    update();

    if (typeof ResizeObserver === "undefined") {
      window.addEventListener("resize", update);
      return () => window.removeEventListener("resize", update);
    }

    const observer = new ResizeObserver(update);
    observer.observe(node);
    return () => observer.disconnect();
  }, [node]);

  return <div ref={assignNode} {...props}>{isMeasured ? children : null}</div>;
});

export default ChartViewport;
