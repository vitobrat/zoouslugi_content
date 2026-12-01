import { useEffect, useRef } from "react";
import { useWorkbench, type Kind, type Resources } from "../application/workbench.store";

/** Polls only mounted resources and supersedes pre-mutation reads after a write. */
export function useSnapshot<K extends Kind>(kind: K, id: string, poll = true, enabled = true) {
  const data = useWorkbench((s) => s.cache[kind][id] as Resources[K] | undefined);
  const error = useWorkbench((s) => s.readErrors[`${kind}:${id}`]);
  const epoch = useWorkbench((s) => s.epoch);
  const lastEpoch = useRef(epoch);
  useEffect(() => {
    if (!enabled) return;
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    async function read(force: boolean) {
      await useWorkbench.getState().load(kind, id, force);
      if (!active || !poll) return;
      const { cache, readErrors } = useWorkbench.getState();
      const work: Resources[Kind] | undefined = cache[kind][id];
      const busyStatus = (s: string) => s === "queued" || s === "running";
      const busy = !work || readErrors[`${kind}:${id}`] || ("status" in work && busyStatus(work.status))
        || ("ideas" in work && work.ideas.some((i) => busyStatus(i.status)))
        || ("batches" in work && work.batches.some((b) => b.creatives.some((c) => busyStatus(c.status))))
        || ("messages" in work && work.messages.some((m) => ["pending", "queued", "processing", "running"].includes(m.status)))
        || (Array.isArray(work) && work.some((g) => busyStatus(g.status)));
      timer = setTimeout(() => { void read(false); }, document.hidden ? 12000 : busy ? 1400 : 5500);
    }
    void read(lastEpoch.current !== epoch);
    lastEpoch.current = epoch;
    return () => { active = false; clearTimeout(timer); };
  }, [kind, id, epoch, poll, enabled]);
  return { data, error, refresh: () => useWorkbench.getState().load(kind, id, true) };
}

/** Prevents late responses from navigating away from a different routed page. */
export function useIsMounted() {
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);
  return mounted;
}
