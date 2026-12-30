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

// --------------------------------------------------------------- the settings

export interface FolderPath {
  name: string;
  path: string;
  exists: boolean;
}

export interface AutonomySettingsState {
  enabled: boolean;
  mode: 'ask' | 'allowed';
  folders: string[];
  folder_paths?: FolderPath[];
  quiet_only?: boolean;
  scheduled_counts_as_unattended?: boolean;
}

export async function fetchAutonomySettings(): Promise<AutonomySettingsState> {
  const res = await apiFetch('/v1/autonomy/settings');
  if (!res.ok) throw new Error(`Could not read the autonomy settings (HTTP ${res.status})`);
  return (await res.json()) as AutonomySettingsState;
}

export async function saveAutonomySettings(patch: Partial<AutonomySettingsState>): Promise<AutonomySettingsState> {
  const res = await apiFetch('/v1/autonomy/settings', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(patch),
  });
  if (!res.ok) {
    const detail = await res.json().catch(() => null);
    throw new Error(detail?.detail || `Could not save the autonomy settings (HTTP ${res.status})`);
  }
  return (await res.json()) as AutonomySettingsState;
}

// ------------------------------------------------------------- the cards

export interface ApprovalCard {
  id: string;
  ts: string;
  expires_at: string;
  kind: string;
  target: string;
  summary: string;
  reason: string;
  seconds_left: number;
}

export async function fetchApprovals(): Promise<ApprovalCard[]> {
  const res = await apiFetch('/v1/autonomy/approvals');
  if (!res.ok) throw new Error(`Could not read the approval cards (HTTP ${res.status})`);
  const data = (await res.json()) as { approvals?: ApprovalCard[] };
  return data.approvals ?? [];
}

export interface ApprovalOutcome {
  done: boolean;
  detail: string;
  target?: string;
}

export async function decideApproval(
  id: string,
  decision: 'allow' | 'deny',
): Promise<{ outcome?: ApprovalOutcome | null }> {
  const res = await apiFetch(`/v1/autonomy/approvals/${encodeURIComponent(id)}/decision`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ decision }),
  });
  if (!res.ok) {
    const detail = await res.json().catch(() => null);
    throw new Error(detail?.detail || `That answer was not saved (HTTP ${res.status})`);
  }
  return (await res.json().catch(() => ({}))) as { outcome?: ApprovalOutcome | null };
}

/** "9:41" from a count of seconds, for the ten-minute clock on a card. */
export function clockLeft(seconds: number): string {
  const safe = Math.max(0, Math.floor(seconds));
  return `${Math.floor(safe / 60)}:${String(safe % 60).padStart(2, '0')}`;
}

// ------------------------------------------------------------ the gate check

export interface GateCheck {
  name: string;
  refused: boolean;
  reason: string;
  expected: string;
}

export interface GateReport {
  ok: boolean;
  checks: GateCheck[];
  link_kind: string;
  switch_turned_off: boolean;
  line: string;
}

export async function runGateSelfcheck(): Promise<GateReport> {
  const res = await apiFetch('/v1/autonomy/selfcheck', { method: 'POST' });
  if (!res.ok) throw new Error(`The gate check could not run (HTTP ${res.status})`);
  return (await res.json()) as GateReport;
}

// --------------------------------------------------------------- schedules

export interface AutonomySchedule {
  id: string;
  folder: string;
  every_minutes: number;
  enabled: boolean;
  last_run: string;
}

export interface RunStateView {
  running: boolean;
  folder: string;
  files_read: number;
  started_at: number;
  stopped_by: string;
  last_result?: { files?: number; summary_path?: string; stopped?: string } | null;
}

export async function fetchSchedules(): Promise<{ schedules: AutonomySchedule[]; state: RunStateView }> {
  const res = await apiFetch('/v1/autonomy/schedules');
  if (!res.ok) throw new Error(`Could not read the schedules (HTTP ${res.status})`);
  const data = (await res.json()) as { schedules?: AutonomySchedule[]; state?: RunStateView };
  return {
    schedules: data.schedules ?? [],
    state: data.state ?? { running: false, folder: '', files_read: 0, started_at: 0, stopped_by: '' },
  };
}

export async function addSchedule(folder: string, everyMinutes: number): Promise<void> {
  const res = await apiFetch('/v1/autonomy/schedules', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ folder, every_minutes: everyMinutes }),
  });
  if (!res.ok) {
    const detail = await res.json().catch(() => null);
    throw new Error(detail?.detail || `Could not add the schedule (HTTP ${res.status})`);
  }
}

export async function editSchedule(id: string, folder: string, everyMinutes: number): Promise<void> {
  const res = await apiFetch(`/v1/autonomy/schedules/${encodeURIComponent(id)}/interval`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ folder, every_minutes: everyMinutes }),
  });
  if (!res.ok) throw new Error(`Could not change the schedule (HTTP ${res.status})`);
}

export async function deleteSchedule(id: string): Promise<void> {
  const res = await apiFetch(`/v1/autonomy/schedules/${encodeURIComponent(id)}`, { method: 'DELETE' });
  if (!res.ok) throw new Error(`Could not delete the schedule (HTTP ${res.status})`);
}

export async function stopRun(): Promise<void> {
  const res = await apiFetch('/v1/autonomy/stop', { method: 'POST' });
  if (!res.ok) throw new Error(`The stop did not reach the run (HTTP ${res.status})`);
}
