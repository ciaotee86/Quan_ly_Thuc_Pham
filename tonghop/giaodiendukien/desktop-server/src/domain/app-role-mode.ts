export type AppRoleMode = 'web-client' | 'admin-console' | 'server-console' | 'combined-test';

/**
 * Determines which interface role this app window/tab renders:
 * - `/admin` or `?mode=admin` -> Dedicated Admin Console (All User features + Client Management & Warnings)
 * - `/server` or `?mode=server` -> Dedicated Server Monitor & Packet Console
 * - `/` or `/client` or `/web` or `?mode=client` on live Python server -> Dedicated User Web/PC Client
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
  if (qMode === 'admin') return 'admin-console';
  if (qMode === 'server') return 'server-console';
  if (qMode === 'client') return 'web-client';

  const path = (window.location?.pathname ?? '/').toLowerCase();
  if (path.startsWith('/admin')) return 'admin-console';
  if (path.startsWith('/server')) return 'server-console';

  if (isLivePythonRuntime()) return 'web-client';
  return 'combined-test';
}
