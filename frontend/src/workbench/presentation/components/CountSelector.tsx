/** Offers only the supported batch sizes, including a single result. */
export function CountSelector({ label, maximum, value, disabled, onChange }: {
  label: string; maximum: number; value: number; disabled: boolean; onChange: (value: number) => void;
}) {
  return <label className="wb-field">{label}
    <select value={value} disabled={disabled} onChange={(event) => onChange(Number(event.target.value))}>
      {Array.from({ length: maximum }, (_, i) => <option key={i + 1} value={i + 1}>{i + 1}</option>)}
    </select>
  </label>;
}
