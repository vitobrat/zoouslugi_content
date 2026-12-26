import { useId } from "react";
import "../brief.css";

/** Keep every count one tap away, with native arrow-key navigation. */
export function CountSelector({ label, maximum, value, disabled, onChange }: {
  label: string; maximum: number; value: number; disabled: boolean; onChange: (value: number) => void;
}) {
  const name = useId();
  return <fieldset className="wb-formats brief-count" disabled={disabled}>
    <legend>{label}</legend>
    <div className={maximum === 10 ? "brief-ten" : "brief-four"}>
      {Array.from({ length: maximum }, (_, i) => i + 1).map((count) => <label key={count}>
        <input type="radio" name={name} data-count={count} value={count} checked={value === count}
          onChange={() => onChange(count)} />
        <span>{count}</span>
      </label>)}
    </div>
  </fieldset>;
}
