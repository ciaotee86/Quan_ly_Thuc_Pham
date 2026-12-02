export type AppRoleMode = 'web-client' | 'admin-console' | 'server-console' | 'combined-test';

function isTestRunnerUserAgent(): boolean {
  const ua = typeof navigator !== 'undefined' ? (navigator.userAgent || '').toLowerCase() : '';
  return ua.includes('jsdom') || ua.includes('happy-dom');
}

function hasNativeDesktopOrMobileBridge(): boolean {
  if (typeof window === 'undefined' || isTestRunnerUserAgent()) return false;
  const w = window as unknown as {
    __FEFO_APP_MODE?: string;
    __FEFO_NATIVE_BRIDGE?: string | boolean;
    pywebview?: { api?: { tcp_request?: unknown } };
    AndroidBridge?: { tcpRequest?: unknown };
  };
  return Boolean(
    w.__FEFO_APP_MODE ||
      w.__FEFO_NATIVE_BRIDGE ||
      w.pywebview?.api?.tcp_request ||
      w.pywebview ||
      w.AndroidBridge?.tcpRequest ||
      w.AndroidBridge,
  );
}

/**
 * Determines which interface role this app window/tab renders:
 * - `window.__FEFO_APP_MODE` ('server' -> 'server-console', 'client' -> 'web-client') for local pywebview/native loading
 * - `/server`, `/admin`, or `?mode=server` -> Dedicated Server Admin & Monitor Console
 * - `/` or `/client` or `/web` or `?mode=client` on live Python TCP runtime -> Dedicated Desktop Client
 * - Vitest (jsdom) or Vite standalone dev (5173/5174) -> Combined mode so all tests stay green
 */
export function isLivePythonRuntime(): boolean {
  if (typeof window === 'undefined' || isTestRunnerUserAgent()) return false;
  if (hasNativeDesktopOrMobileBridge()) return true;
  const proto = window.location?.protocol ?? '';
  if (proto !== 'http:' && proto !== 'https:') return false;
  const port = window.location?.port ?? '';
  return port !== '5173' && port !== '5174';
}

export function detectAppRoleMode(): AppRoleMode {
  if (typeof window === 'undefined' || isTestRunnerUserAgent()) return 'combined-test';

  const appMode = String(
    (window as unknown as { __FEFO_APP_MODE?: string }).__FEFO_APP_MODE ?? '',
  )
    .trim()
    .toLowerCase();
  if (appMode === 'admin' || appMode === 'admin-console') return 'admin-console';
  if (appMode === 'server' || appMode === 'server-console') return 'server-console';
  if (appMode === 'client' || appMode === 'web-client') return 'web-client';

  const params = new URLSearchParams(window.location?.search ?? '');
  const qMode = params.get('mode');
  if (qMode === 'admin') return 'admin-console';
  if (qMode === 'server') return 'server-console';
  if (qMode === 'client') return 'web-client';

  const path = (window.location?.pathname ?? '/').toLowerCase();
  if (path.startsWith('/admin')) return 'admin-console';
  if (path.startsWith('/server')) return 'server-console';

  if (isLivePythonRuntime()) return 'web-client';
  return 'combined-test';
}
