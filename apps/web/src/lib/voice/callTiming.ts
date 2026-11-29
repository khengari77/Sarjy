/**
 * Cheap call-start marks for measuring where a call spends its time.
 *
 * This is measurement only: every failure is swallowed so timing can never
 * change how a call behaves. Nothing is recorded unless this is a dev build or
 * the owner opted in with `localStorage.setItem('sarjy:call-timing', '1')`.
 */

import { browserStorage } from '../storage';

const TIMING_FLAG = 'sarjy:call-timing';

/** Send the call-start report at the latest this long after the press. */
export const CALL_REPORT_MAX_MS = 30_000;

export interface CallTimingReport {
  marks: Record<string, number>;
  steps: Record<string, number>;
}

export interface CallTimer {
  readonly enabled: boolean;
  /** Record one instant; values are milliseconds since the first mark. First occurrence wins. */
  mark(name: string): void;
  /** Emit and return the report once; later calls (and marks after it) are ignored. */
  report(): CallTimingReport | null;
  /** Report as soon as `markName` is reached, or after `maxMs` from the press. Exactly once. */
  reportOn(markName: string, maxMs: number): void;
  /** Drop a pending timed report (a superseded or cancelled attempt must not emit). */
  cancel(): void;
}

function timingEnabled(): boolean {
  try {
    if (import.meta.env.DEV) return true;
  } catch {
    /* no build environment available */
  }
  return browserStorage().getItem(TIMING_FLAG) === '1';
}

function emitReport(report: CallTimingReport): void {
  const payload = { ...report.marks, steps: report.steps };
  console.info('[Sarjy call-start]', payload);
  try {
    (window as unknown as { __sarjyCallStart?: typeof payload }).__sarjyCallStart = payload;
  } catch {
    /* window is unavailable in tests and non-browser execution */
  }
}

export function createCallTimer(now: () => number = () => performance.now()): CallTimer {
  if (!timingEnabled()) {
    return { enabled: false, mark() {}, report: () => null, reportOn() {}, cancel() {} };
  }

  let anchor: number | null = null;
  let finished = false;
  let markNameToReport: string | null = null;
  let reportTimer: ReturnType<typeof setTimeout> | null = null;
  const marks = new Map<string, number>();

  const emit = (): CallTimingReport | null => {
    try {
      if (finished || anchor === null) return null;
      finished = true;
      if (reportTimer !== null) clearTimeout(reportTimer);
      reportTimer = null;
      const values: Record<string, number> = {};
      const steps: Record<string, number> = {};
      let previous = 0;
      for (const [name, at] of marks) {
        const value = Math.max(0, Math.round(at));
        values[name] = value;
        steps[name] = Math.max(0, value - previous);
        previous = value;
      }
      const result = { marks: values, steps };
      emitReport(result);
      return result;
    } catch {
      return null;
    }
  };

  return {
    enabled: true,
    mark(name) {
      try {
        if (finished || marks.has(name)) return;
        const at = now();
        if (anchor === null) anchor = at;
        marks.set(name, at - anchor);
        if (name === markNameToReport) emit();
      } catch {
        /* timing is best effort */
      }
    },
    report: emit,
    reportOn(markName, maxMs) {
      try {
        if (finished || markNameToReport !== null) return;
        markNameToReport = markName;
        if (marks.has(markName)) {
          emit();
          return;
        }
        if (!(maxMs > 0)) return;
        if (anchor === null) {
          // `press` is the first mark; anchor the deadline without a value yet.
          anchor = now();
          marks.set('press', 0);
        }
        const elapsed = now() - anchor;
        reportTimer = setTimeout(emit, Math.max(0, maxMs - elapsed));
      } catch {
        /* timing is best effort */
      }
    },
    cancel() {
      if (reportTimer !== null) clearTimeout(reportTimer);
      reportTimer = null;
      markNameToReport = null;
    },
  };
}
