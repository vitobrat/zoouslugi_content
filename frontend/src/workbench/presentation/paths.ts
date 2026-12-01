/** Hash router owns the fragment; these paths also survive static-host reloads. */
export const paths = {
  home: "/",
  newGeneration: "/generations/new",
  generation: (id: string) => `/generations/${encodeURIComponent(id)}`,
  idea: (id: string) => `/ideas/${encodeURIComponent(id)}`,
  creative: (id: string) => `/creatives/${encodeURIComponent(id)}`,
  archive: "/requests",
} as const;
