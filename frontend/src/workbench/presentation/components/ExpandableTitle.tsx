import { useId, useLayoutEffect, useRef, useState } from "react";

/** Keep the result in view while making long titles discoverable. */
export function ExpandableTitle({ children }: { children: string }) {
  const id = useId();
  const heading = useRef<HTMLHeadingElement>(null);
  const text = useRef<HTMLSpanElement>(null);
  const toggle = useRef<HTMLButtonElement>(null);
  const [long, setLong] = useState(false);
  const [expanded, setExpanded] = useState(false);

  useLayoutEffect(() => {
    if (heading.current) heading.current.scrollTop = 0;
    setExpanded(false);
  }, [children]);

  useLayoutEffect(() => {
    const node = text.current!;
    // Measure the full text, including after font loading or a size change.
    function measure() {
      const line = parseFloat(getComputedStyle(node).lineHeight);
      const overflow = node.getBoundingClientRect().height > line * 3 + 1;
      setLong(overflow);
      if (!overflow) setExpanded(false);
    }
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(node);
    return () => observer.disconnect();
  }, [children, expanded]);

  useLayoutEffect(() => {
    const button = toggle.current;
    if (!button || document.activeElement !== button) return;
    if (expanded && button.getBoundingClientRect().bottom > window.innerHeight) {
      heading.current?.focus({ preventScroll: true });
    } else if (!expanded && heading.current) {
      heading.current.scrollTop = 0;
      heading.current.scrollIntoView({ block: "nearest" });
    }
  }, [expanded]);

  return <>
    {/* A pending native End scroll must not resume in the collapsed heading. */}
    <h1 key={expanded ? "full" : "preview"} id={id} ref={heading} tabIndex={long ? (expanded ? -1 : 0) : undefined}
      style={long && !expanded ? { maxHeight: "3lh", overflow: "auto", scrollMarginTop: "12px" } : undefined}>
      <span ref={text} style={{ display: "block" }}>{children}</span>
    </h1>
    {long && <button type="button" ref={toggle} className="wb-link" aria-controls={id}
      aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
      {expanded ? "Свернуть название" : "Показать всё название"}
    </button>}
  </>;
}
