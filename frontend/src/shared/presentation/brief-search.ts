const normalize = (text: string) => text.toLowerCase().replaceAll("ё", "е");

/** Matches words across line breaks without changing displayed user text. */
export function briefSearch(query: string) {
  if (!query.trim()) return () => true;
  const terms = normalize(query).trim().split(/\s+/u);
  return (brief: string) => {
    const text = normalize(brief);
    return terms.every((term) => text.includes(term));
  };
}

/** Makes the match visible when the beginning of a long brief is identical. */
export function briefPreview(brief: string, query: string) {
  if (!query.trim()) return brief;
  const text = normalize(brief);
  const positions = normalize(query).trim().split(/\s+/u).map((word) => text.indexOf(word));
  const last = positions.reduce((a, b) => Math.max(a, b));
  const start = positions.reduce((a, b) => last - b <= 32 ? Math.min(a, b) : a, last);
  return start > 32 ? `…${brief.slice(start)}` : brief;
}
