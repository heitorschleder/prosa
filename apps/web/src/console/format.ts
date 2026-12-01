const time = new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit" });
const full = new Intl.DateTimeFormat("en-GB", { dateStyle: "medium", timeStyle: "short" });

export function clock(iso: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "—" : time.format(d);
}

export function fullDate(iso: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "" : full.format(d);
}

/** "4 min" since `iso`, for a queue where minutes matter more than the date. */
export function since(iso: string | null, now: number = Date.now()): string {
  if (!iso) return "—";
  const minutes = Math.max(0, Math.floor((now - new Date(iso).getTime()) / 60_000));
  if (minutes < 1) return "under 1 min";
  if (minutes < 60) return `${minutes} min`;
  const hours = Math.floor(minutes / 60);
  return hours < 24 ? `${hours} h ${minutes % 60} min` : `${Math.floor(hours / 24)} d`;
}

/** How urgent a wait looks in the queue: amber from 5 minutes, red from 15. Null when there is no time. */
export function waitTone(iso: string | null, now: number = Date.now()): "neutral" | "warning" | "danger" | null {
  if (!iso) return null;
  const minutes = Math.floor((now - new Date(iso).getTime()) / 60_000);
  if (Number.isNaN(minutes)) return null;
  return minutes >= 15 ? "danger" : minutes >= 5 ? "warning" : "neutral";
}
