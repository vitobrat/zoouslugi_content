import { useRef } from "react";

/** Filters only the supplied list and keeps keyboard focus on reset. */
export function BriefSearch({ label, value, change, count }: {
  label: string;
  value: string;
  change: (text: string) => void;
  count: number;
}) {
  const input = useRef<HTMLInputElement>(null);
  return <div className="brief-search" role="search" aria-label={label}>
    <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" width="20" height="20">
      <circle cx="10" cy="10" r="7" /><path d="m15 15 6 6" />
    </svg>
    <input type="search" ref={input} value={value} onChange={(event) => change(event.target.value)}
      aria-label={label} placeholder={label} />
    {value && <button type="button" aria-label="Очистить поиск" onClick={() => {
      change("");
      input.current?.focus();
    }}>×</button>}
    <span role="status" aria-atomic="true"><span className="visually-hidden">Найдено: </span>{count}</span>
  </div>;
}
