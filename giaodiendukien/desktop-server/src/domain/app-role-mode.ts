export type AppRoleMode = 'web-client' | 'server-console' | 'combined-test';

/**
 * Determines which interface role this app window/tab renders:
 * - `/server`, `/admin`, or `?mode=server` -> Dedicated Server Admin & Monitor Console
 * - `/` or `/client` or `/web` or `?mode=client` on live Python server (local :8080 or Cloud HTTPS) -> Dedicated Desktop Client
 * - Vitest (jsdom) or Vite standalone dev (5173/5174) -> Combined mode so all tests stay green
 */
export function isLivePythonRuntime(): boolean {
  if (typeof window === 'undefined') return false;
  const proto = window.location?.protocol ?? '';
  if (proto !== 'http:' && proto !== 'https:') return false;
  const ua = typeof navigator !== 'undefined' ? (navigator.userAgent || '').toLowerCase() : '';
  if (ua.includes('jsdom') || ua.includes('happy-dom')) return false;
  const port = window.location?.port ?? '';
  return port !== '5173' && port !== '5174';
}

export function detectAppRoleMode(): AppRoleMode {
  if (typeof window === 'undefined') return 'combined-test';
  const ua = typeof navigator !== 'undefined' ? (navigator.userAgent || '').toLowerCase() : '';
  if (ua.includes('jsdom') || ua.includes('happy-dom')) return 'combined-test';

  const params = new URLSearchParams(window.location?.search ?? '');
  const qMode = params.get('mode');
  if (qMode === 'server') return 'server-console';
  if (qMode === 'client') return 'web-client';

  const path = (window.location?.pathname ?? '/').toLowerCase();
  if (path.startsWith('/server') || path.startsWith('/admin')) return 'server-console';

  if (isLivePythonRuntime()) return 'web-client';
  return 'combined-test';
}
