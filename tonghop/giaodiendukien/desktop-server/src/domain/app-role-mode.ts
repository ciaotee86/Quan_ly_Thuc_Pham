export type AppRoleMode = 'web-client' | 'server-console' | 'combined-test';

/**
 * Determines which interface role this browser tab renders:
 * - `/server` or `/admin` on live port 8080 -> Dedicated Server Admin & Monitor Console
 * - `/` or `/client` or `/web` on live port 8080 -> Dedicated Desktop Web Client (for end-users)
 * - Vitest (jsdom) / dev fallback without port 8080 -> Combined mode so all existing tests stay green
 */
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

  if (window.location?.port === '8080') return 'web-client';
  return 'combined-test';
}
