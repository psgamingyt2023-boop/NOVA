// NOVA: what this PC's NOVA is, asked of the backend itself.
//
// The panel is only useful if it still says something when the backend is not
// answering, so the caller keeps the last good answer and marks it as old rather
// than blanking the screen.
import { authHeaders, getBase } from './api';

export interface EnvironmentLogFile {
  name: string;
  path: string;
  bytes: number;
  modified: number;
}

export interface EnvironmentError {
  file: string;
  line: string;
  at: number;
}

export interface EnvironmentView {
  answering: boolean;
  product: string;
  version: string;
  desktop: string;
  port: number;
  pid: number;
  started_at: number;
  uptime_s: number;
  log_dir: string;
  log_files: EnvironmentLogFile[];
  last_error: EnvironmentError | null;
  model: string;
  engine: string;
}

export async function fetchEnvironment(): Promise<EnvironmentView> {
  const res = await fetch(`${getBase()}/v1/environment`, { headers: authHeaders() });
  if (!res.ok) throw new Error(`The backend answered ${res.status}`);
  return (await res.json()) as EnvironmentView;
}

/** The port the page itself came from: the one to name when the backend is silent. */
export function pagePort(): string {
  try {
    return window.location.port || (window.location.protocol === 'https:' ? '443' : '80');
  } catch {
    return '';
  }
}
