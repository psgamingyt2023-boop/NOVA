// NOVA: the action log, as the Settings screen reads it.
//
// Every action NOVA takes while Poorav is away lands in the log with the exact
// path, address or app. Some of them can be taken back; the ones that cannot
// say so instead of offering a button that would do nothing.

import { apiFetch } from './api';

export type AutonomyActionKind = 'read' | 'write' | 'delete' | 'open';

export interface AutonomyAction {
  id: string;
  ts: string;
  kind: AutonomyActionKind | string;
  target: string;
  summary: string;
  undoable: boolean;
  undone_at: string | null;
  undo_note: string;
}

const KIND_WORD: Record<string, string> = {
  read: 'Read',
  write: 'Wrote',
  delete: 'Deleted',
  open: 'Opened',
};

/** The verb for a row, in words rather than a machine code. */
export function actionVerb(kind: string): string {
  return KIND_WORD[kind] ?? kind;
}

/** "07:36" for today, "29 Dec 07:36" for anything older, from the log's own stamp. */
export function actionWhen(ts: string, now: Date = new Date()): string {
  const parsed = parseStamp(ts);
  if (!parsed) return ts;
  const hh = String(parsed.getHours()).padStart(2, '0');
  const mm = String(parsed.getMinutes()).padStart(2, '0');
  const sameDay =
    parsed.getFullYear() === now.getFullYear() &&
    parsed.getMonth() === now.getMonth() &&
    parsed.getDate() === now.getDate();
  if (sameDay) return `${hh}:${mm}`;
  const day = parsed.getDate();
  const month = parsed.toLocaleString('en-GB', { month: 'short' });
  return `${day} ${month} ${hh}:${mm}`;
}

function parseStamp(ts: string): Date | null {
  // The log writes local time with a +0530-style offset, which Safari refuses in
  // Date.parse unless the offset has a colon. Normalise it rather than lose the row.
  const fixed = ts.replace(/([+-]\d{2})(\d{2})$/, '$1:$2');
  const date = new Date(fixed);
  return Number.isNaN(date.getTime()) ? null : date;
}

/** One line describing a row, used by tests and by the log tail. */
export function describeAction(action: AutonomyAction): string {
  const state = action.undone_at ? 'undone' : action.undoable ? 'can be undone' : action.undo_note || 'cannot be undone';
  return `${actionVerb(action.kind)} ${action.target} (${state})`;
}

export async function fetchAutonomyActions(limit = 20): Promise<AutonomyAction[]> {
  const res = await apiFetch(`/v1/autonomy/actions?limit=${limit}`);
  if (!res.ok) throw new Error(`Could not read the action log (HTTP ${res.status})`);
  const data = (await res.json()) as { actions?: AutonomyAction[] };
  return data.actions ?? [];
}

export async function undoAutonomyAction(id: string): Promise<string> {
  const res = await apiFetch(`/v1/autonomy/actions/${encodeURIComponent(id)}/undo`, { method: 'POST' });
  if (!res.ok) {
    const detail = await res.json().catch(() => null);
    throw new Error(detail?.detail || `Undo failed (HTTP ${res.status})`);
  }
  const data = (await res.json()) as { outcome?: string };
  return data.outcome || 'undone';
}
