import { getTodayInTimezone } from '../domain/calendar-date';
import type {
  AreaType,
  Category,
  Food,
  FoodItem,
  FoodItemStatus,
  HouseholdDatabaseState,
  InventoryTransaction,
  Recipe,
  RecipeIngredient,
  StorageLocation,
  SystemConfig,
  TransactionActionType,
  Unit,
} from '../domain/food-entities';
import type {
  ConnectedClientSession,
  FaultInjectionMode,
  ProtocolError,
  ProtocolErrorCode,
} from '../domain/protocol-contracts';

export interface PythonRuntimeControlPayload {
  server_running?: boolean;
  db_healthy?: boolean;
  force_next_error?: FaultInjectionMode | string;
}

export interface PythonPacketTracePayload {
  id?: string;
  timestamp?: string;
  direction?: string;
  packet_type?: string;
  seq?: number;
  byte_length?: number;
  header_hex?: string;
  src_endpoint?: string;
  dst_endpoint?: string;
  action?: string;
  status_code?: number;
  status?: string;
  latency_ms?: number;
  client_ip?: string;
  device?: string;
  role?: string;
  payload_summary?: string;
  raw_payload_preview?: string;
}

export interface PythonStatusPayload {
  ok?: boolean;
  data_version?: number;
  simulation_date?: string;
  warning_days_threshold?: number;
  fefo_high_days?: number;
  fefo_medium_days?: number;
  min_quantity_default?: number;
  pairing_pin?: string;
  timezone?: string;
  lan_ip?: string;
  wifi_ssid?: string;
  server_time?: string;
  port?: number;
  tcp_port?: number;
  udp_port?: number;
  protocol?: string;
  wireshark_filter?: string;
  server_url?: string;
  desktop_url?: string;
  web_client_url?: string;
  mobile_url?: string;
  sse_subscribers?: number;
  online_admins?: number;
  connected_clients?: ConnectedClientSession[];
  runtime_control?: PythonRuntimeControlPayload;
  recent_traces?: PythonPacketTracePayload[];
}

export interface PyWebViewTcpApi {
  tcp_request?: (
    method: string,
    path: string,
    payloadJson: string,
    headersJson: string,
  ) => Promise<string> | string;
  register_tcp_stream?: (
    clientId: string,
    deviceLabel: string,
    role: string,
  ) => Promise<unknown> | unknown;
  disconnect_tcp_client?: (clientId: string) => Promise<unknown> | unknown;
  get_device_label?: () => Promise<string> | string;
}

export interface AndroidTcpBridge {
  tcpRequest?: (
    method: string,
    path: string,
    payloadJson: string,
    headersJson: string,
  ) => Promise<string> | string;
  registerTcpStream?: (clientId: string, deviceLabel: string, role: string) => unknown;
  disconnectTcpClient?: (clientId: string) => unknown;
  connectToServer?: (ip: string, port: number) => Promise<string> | string | void;
  scanLan?: () => Promise<string> | string | void;
  openServerSetup?: () => void;
  getDeviceLabel?: () => string;
  getCurrentServerHost?: () => string;
  getCurrentServerPort?: () => number;
}

interface NativeBridgeWindow {
  __FEFO_APP_MODE?: string;
  __FEFO_DEVICE_NAME?: string;
  __FEFO_NATIVE_BRIDGE?: string | boolean;
  __onTcpPush?: (eventName: string, payload: unknown) => void;
  pywebview?: { api?: PyWebViewTcpApi };
  AndroidBridge?: AndroidTcpBridge;
}

export interface PythonHttpResult<T = unknown> {
  ok: boolean;
  status: number;
  data: T | null;
  error?: string;
  code?: string;
  latency_ms: number;
}

export interface AiSuggestedRecipe {
  id: string;
  recipe_name: string;
  cook_time_minutes: number;
  servings: number;
  used_pantry_items: string[];
  extra_needed: string[];
  priority_hint: string;
  steps: string[];
}

export interface AiRecipeSuggestionResponse {
  ok: boolean;
  configured: boolean;
  model?: string;
  recipes: AiSuggestedRecipe[];
  error_message?: string;
}

export interface AdminNotice {
  id: string;
  title: string;
  message: string;
  severity: 'info' | 'warning' | 'critical' | string;
  target_client_id?: string;
  sender?: string;
  created_at?: string;
  timestamp?: string;
}

export interface AdminRestrictedClientInfo {
  client_id: string;
  restricted: boolean;
  reason: string;
  updated_at?: string;
}

export interface AdminClientEntry extends ConnectedClientSession {
  role?: string;
  restricted?: boolean;
  restricted_reason?: string;
  write_locked?: boolean;
}

export interface AdminOverviewData {
  ok: boolean;
  clients: AdminClientEntry[];
  restricted_clients: Record<string, AdminRestrictedClientInfo>;
  global_write_locked?: boolean;
  notices: AdminNotice[];
  online_admins?: number;
  runtime_control?: PythonRuntimeControlPayload;
  pairing_pin?: string;
  lan_ip?: string;
  wifi_ssid?: string;
  tcp_port?: number;
  udp_port?: number;
  recent_traces?: PythonPacketTracePayload[];
}

export async function verifyAdminPin(pin: string): Promise<PythonHttpResult<{ ok: boolean; authenticated: boolean; message?: string }>> {
  return pythonApiRequest('POST', 'ADMIN_VERIFY_PIN', { pin }, { 'X-Explicit-Action': '1' });
}

export async function fetchAdminOverview(): Promise<PythonHttpResult<AdminOverviewData>> {
  return pythonApiRequest<AdminOverviewData>('GET', 'ADMIN_OVERVIEW');
}

export async function sendAdminWarning(input: {
  title: string;
  message: string;
  severity: 'info' | 'warning' | 'critical';
  target_client_id?: string;
  sender?: string;
}): Promise<PythonHttpResult<{ ok: boolean; notice: AdminNotice; delivered: number }>> {
  return pythonApiRequest('POST', 'ADMIN_WARN', input as unknown as Record<string, unknown>, { 'X-Explicit-Action': '1' });
}

export async function setClientRestriction(input: {
  client_id: string;
  restricted: boolean;
  reason?: string;
}): Promise<PythonHttpResult<{ ok: boolean; client_id: string; restricted: boolean; reason: string }>> {
  return pythonApiRequest('POST', 'ADMIN_RESTRICT_CLIENT', input as unknown as Record<string, unknown>, { 'X-Explicit-Action': '1' });
}

export async function clearAdminNotices(): Promise<PythonHttpResult<{ ok: boolean; cleared: number }>> {
  return pythonApiRequest('POST', 'ADMIN_CLEAR_NOTICES', {}, { 'X-Explicit-Action': '1' });
}

export async function requestAiRecipeSuggestions(
  focusFoodName = '',
  systemDate?: string,
): Promise<AiRecipeSuggestionResponse> {
  const res = await pythonApiRequest<AiRecipeSuggestionResponse>('POST', '/api/ai/suggest-recipes', {
    focus_food_name: focusFoodName,
    ...(systemDate ? { system_date: systemDate } : {}),
  });
  if (!res.ok || !res.data) {
    return {
      ok: false,
      configured: true,
      recipes: [],
      error_message: res.error || 'Không kết nối được dịch vụ gợi ý AI trên Server.',
    };
  }
  return res.data;
}

function isTestRunnerUserAgent(): boolean {
  const ua = typeof navigator !== 'undefined' ? (navigator.userAgent || '').toLowerCase() : '';
  return ua.includes('jsdom') || ua.includes('happy-dom');
}

export function getNativeBridgeWindow(): NativeBridgeWindow | null {
  if (typeof window === 'undefined') return null;
  return window as unknown as NativeBridgeWindow;
}

export function hasNativeBridge(): boolean {
  const win = getNativeBridgeWindow();
  if (!win || isTestRunnerUserAgent()) return false;
  return Boolean(
    win.__FEFO_APP_MODE ||
      win.__FEFO_NATIVE_BRIDGE ||
      win.pywebview?.api?.tcp_request ||
      win.pywebview ||
      win.AndroidBridge?.tcpRequest ||
      win.AndroidBridge,
  );
}

export function isAdminAppRole(): boolean {
  const win = getNativeBridgeWindow();
  if (!win) return false;
  const appMode = String(win.__FEFO_APP_MODE ?? '').trim().toLowerCase();
  if (appMode === 'admin' || appMode === 'admin-console') return true;
  if (appMode === 'server' || appMode === 'server-console' || appMode === 'client' || appMode === 'web-client' || appMode === 'mobile') {
    return false;
  }
  const params = new URLSearchParams(window.location?.search ?? '');
  const qMode = (params.get('mode') ?? '').trim().toLowerCase();
  if (qMode === 'admin') return true;
  if (qMode === 'server' || qMode === 'client') return false;
  const pathname = (window.location?.pathname ?? '/').toLowerCase();
  return pathname.startsWith('/admin');
}

export function isServerAppRole(): boolean {
  const win = getNativeBridgeWindow();
  if (!win) return false;
  const appMode = String(win.__FEFO_APP_MODE ?? '').trim().toLowerCase();
  if (appMode === 'server' || appMode === 'server-console') return true;
  if (appMode === 'admin' || appMode === 'admin-console' || appMode === 'client' || appMode === 'web-client' || appMode === 'mobile') return false;
  const params = new URLSearchParams(window.location?.search ?? '');
  const qMode = (params.get('mode') ?? '').trim().toLowerCase();
  if (qMode === 'server') return true;
  if (qMode === 'admin' || qMode === 'client') return false;
  const pathname = (window.location?.pathname ?? '/').toLowerCase();
  return pathname.startsWith('/server');
}

export async function waitForNativeBridgeReady(timeoutMs = 2500): Promise<void> {
  const win = getNativeBridgeWindow();
  if (!win || isTestRunnerUserAgent()) return;
  if (win.pywebview?.api?.tcp_request || win.AndroidBridge?.tcpRequest) return;

  const proto = window.location?.protocol ?? '';
  const shouldWaitForPywebview =
    Boolean(win.__FEFO_NATIVE_BRIDGE) ||
    Boolean(win.pywebview) ||
    proto === 'about:' ||
    proto === 'file:' ||
    proto === 'data:';
  if (!shouldWaitForPywebview) return;

  await new Promise<void>((resolve) => {
    let settled = false;
    const finish = () => {
      if (settled) return;
      settled = true;
      window.removeEventListener('pywebviewready', onReady);
      clearInterval(pollTimer);
      clearTimeout(timeoutTimer);
      resolve();
    };
    const onReady = () => finish();
    window.addEventListener('pywebviewready', onReady, { once: true });
    const pollTimer = setInterval(() => {
      const current = getNativeBridgeWindow();
      if (current?.pywebview?.api?.tcp_request || current?.AndroidBridge?.tcpRequest) {
        finish();
      }
    }, 25);
    const timeoutTimer = setTimeout(finish, timeoutMs);
  });
}

export function isRealBrowserEnvironment(): boolean {
  if (typeof window === 'undefined' || isTestRunnerUserAgent()) return false;
  if (hasNativeBridge()) return true;
  if (typeof fetch !== 'function') return false;
  const proto = window.location?.protocol ?? '';
  return proto === 'http:' || proto === 'https:';
}

export function isLivePythonServerOrigin(): boolean {
  if (!isRealBrowserEnvironment()) return false;
  if (hasNativeBridge()) return true;
  const port = window.location?.port ?? '';
  // Exclude Vite standalone prototype dev ports (5173/5174);
  // Pure Python TCP Socket (:9000) / native bridges return true.
  return port !== '5173' && port !== '5174';
}

let activePythonClientId = '';

export function setActivePythonClientId(clientId: string): void {
  activePythonClientId = clientId.trim();
}

export function getPythonApiBase(): string {
  if (typeof window === 'undefined') return '';
  return window.location.origin;
}

export async function compressImageFileToBase64(
  file: File,
  maxDim = 1024,
  quality = 0.82,
): Promise<{ base64: string; mimeType: string; previewDataUrl: string }> {
  const readAsDataUrl = (): Promise<string> =>
    new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(typeof reader.result === 'string' ? reader.result : '');
      reader.onerror = () => reject(new Error('Không thể đọc tệp ảnh.'));
      reader.readAsDataURL(file);
    });

  const rawDataUrl = await readAsDataUrl();
  const fallbackMime = file.type || 'image/jpeg';

  if (typeof document === 'undefined' || typeof Image === 'undefined') {
    const rawB64 = rawDataUrl.includes(',') ? rawDataUrl.split(',', 2)[1] : rawDataUrl;
    return { base64: rawB64, mimeType: fallbackMime, previewDataUrl: rawDataUrl };
  }

  return new Promise((resolve) => {
    const img = new Image();
    img.onload = () => {
      try {
        const scale = Math.min(1, maxDim / Math.max(img.width || 1, img.height || 1));
        const targetW = Math.max(1, Math.round((img.width || 1) * scale));
        const targetH = Math.max(1, Math.round((img.height || 1) * scale));
        const canvas = document.createElement('canvas');
        canvas.width = targetW;
        canvas.height = targetH;
        const ctx = canvas.getContext('2d');
        if (!ctx) {
          const rawB64 = rawDataUrl.includes(',') ? rawDataUrl.split(',', 2)[1] : rawDataUrl;
          resolve({ base64: rawB64, mimeType: fallbackMime, previewDataUrl: rawDataUrl });
          return;
        }
        ctx.drawImage(img, 0, 0, targetW, targetH);
        const compressedUrl = canvas.toDataURL('image/jpeg', quality);
        const b64 = compressedUrl.includes(',') ? compressedUrl.split(',', 2)[1] : compressedUrl;
        resolve({ base64: b64, mimeType: 'image/jpeg', previewDataUrl: compressedUrl });
      } catch {
        const rawB64 = rawDataUrl.includes(',') ? rawDataUrl.split(',', 2)[1] : rawDataUrl;
        resolve({ base64: rawB64, mimeType: fallbackMime, previewDataUrl: rawDataUrl });
      }
    };
    img.onerror = () => {
      const rawB64 = rawDataUrl.includes(',') ? rawDataUrl.split(',', 2)[1] : rawDataUrl;
      resolve({ base64: rawB64, mimeType: fallbackMime, previewDataUrl: rawDataUrl });
    };
    img.src = rawDataUrl;
  });
}

function parseNativeBridgeResponse<T>(
  raw: unknown,
  started: number,
): PythonHttpResult<T> {
  let parsed: unknown = raw;
  if (typeof raw === 'string') {
    try {
      parsed = JSON.parse(raw);
    } catch {
      return {
        ok: false,
        status: 500,
        data: null,
        error: raw || 'Phản hồi TCP Bridge không hợp lệ.',
        code: 'NETWORK_DROP',
        latency_ms: Math.max(1, Date.now() - started),
      };
    }
  }
  const obj = parsed && typeof parsed === 'object' ? (parsed as Record<string, unknown>) : {};
  const status = Number(obj.status ?? (obj.ok === false ? 500 : 200));
  const ok = typeof obj.ok === 'boolean' ? obj.ok : status >= 200 && status < 300;
  const latency = Number(obj.latency_ms ?? Math.max(1, Date.now() - started));
  const data = ('data' in obj ? obj.data : obj) as T | null;

  if (!ok) {
    const dataObj = data && typeof data === 'object' ? (data as Record<string, unknown>) : null;
    const errMsg = obj.error
      ? String(obj.error)
      : dataObj && 'error' in dataObj
        ? String(dataObj.error)
        : `TCP ${status}`;
    const errCode = obj.code
      ? String(obj.code)
      : dataObj && 'code' in dataObj
        ? String(dataObj.code)
        : undefined;
    return {
      ok: false,
      status,
      data,
      error: errMsg,
      code: errCode,
      latency_ms: latency,
    };
  }

  return {
    ok: true,
    status,
    data: data as T,
    latency_ms: latency,
  };
}

export async function pythonApiRequest<T = Record<string, unknown>>(
  method: 'GET' | 'POST',
  path: string,
  payload?: Record<string, unknown>,
  extraHeaders?: Record<string, string>,
): Promise<PythonHttpResult<T>> {
  const started = Date.now();
  try {
    const isServerRole = isServerAppRole();
    const isAdminRole = !isServerRole && isAdminAppRole();
    const headers: Record<string, string> = {
      Accept: 'application/json',
      'X-Client-Role': isAdminRole ? 'admin' : isServerRole ? 'server' : 'client',
      ...(activePythonClientId ? { 'X-Client-Id': activePythonClientId } : {}),
      ...extraHeaders,
    };

    const win = getNativeBridgeWindow();
    if (
      win &&
      !win.pywebview?.api?.tcp_request &&
      !win.AndroidBridge?.tcpRequest &&
      (win.__FEFO_NATIVE_BRIDGE || win.pywebview)
    ) {
      await waitForNativeBridgeReady(2000);
    }

    const activeWin = getNativeBridgeWindow();
    const pyTcpRequest = activeWin?.pywebview?.api?.tcp_request;
    if (typeof pyTcpRequest === 'function') {
      const raw = await pyTcpRequest(
        method,
        path,
        JSON.stringify(payload ?? {}),
        JSON.stringify(headers),
      );
      return parseNativeBridgeResponse<T>(raw, started);
    }

    const androidTcpRequest = activeWin?.AndroidBridge?.tcpRequest;
    if (typeof androidTcpRequest === 'function') {
      const raw = await Promise.resolve(
        androidTcpRequest(
          method,
          path,
          JSON.stringify(payload ?? {}),
          JSON.stringify(headers),
        ),
      );
      return parseNativeBridgeResponse<T>(raw, started);
    }

    if (hasNativeBridge() || typeof fetch !== 'function') {
      return {
        ok: false,
        status: 0,
        data: null,
        error: 'Cầu nối TCP Socket nội bộ chưa sẵn sàng.',
        code: 'NETWORK_DROP',
        latency_ms: Math.max(1, Date.now() - started),
      };
    }

    const init: RequestInit = { method, headers };
    if (payload !== undefined) {
      headers['Content-Type'] = 'application/json; charset=utf-8';
      init.body = JSON.stringify(payload);
    }
    const res = await fetch(`${getPythonApiBase()}${path}`, init);
    let parsed: unknown = null;
    try {
      parsed = await res.json();
    } catch {
      parsed = null;
    }
    const latency = Math.max(1, Date.now() - started);
    if (!res.ok) {
      const obj = parsed && typeof parsed === 'object' ? (parsed as Record<string, unknown>) : null;
      const errMsg = obj && 'error' in obj ? String(obj.error) : `HTTP ${res.status}`;
      const errCode = obj && 'code' in obj ? String(obj.code) : undefined;
      return {
        ok: false,
        status: res.status,
        data: parsed as T | null,
        error: errMsg,
        code: errCode,
        latency_ms: latency,
      };
    }
    return { ok: true, status: res.status, data: parsed as T, latency_ms: latency };
  } catch (err) {
    return {
      ok: false,
      status: 0,
      data: null,
      error: err instanceof Error ? err.message : String(err),
      code: 'NETWORK_DROP',
      latency_ms: Math.max(1, Date.now() - started),
    };
  }
}

export function mapPythonErrorToProtocolError(
  res: PythonHttpResult<unknown>,
  fallbackCode: ProtocolErrorCode,
  fallbackMessage: string,
  extra?: Partial<ProtocolError>,
): ProtocolError {
  const rawCode = (res.code || '').trim().toUpperCase();
  let code: ProtocolErrorCode = fallbackCode;
  if (rawCode === 'SERVER_STOPPED') code = 'SERVER_STOPPED';
  else if (rawCode === 'TIMEOUT' || res.status === 504) code = 'TIMEOUT';
  else if (rawCode === 'NETWORK_DROP' || res.status === 502 || res.status === 0) code = 'NETWORK_DROP';
  else if (rawCode === 'DB_ERROR' || res.status === 500) code = 'DB_ERROR';
  else if (rawCode === 'CONFLICT_STALE_STOCK' || res.status === 409) code = 'CONFLICT_STALE_STOCK';
  else if (rawCode === 'ERR_INSUFFICIENT_STOCK') code = 'ERR_INSUFFICIENT_STOCK';
  else if (rawCode === 'ADMIN_RESTRICTED' || res.status === 403) code = 'ADMIN_RESTRICTED';
  return {
    code,
    message: res.error || fallbackMessage,
    ...extra,
  };
}

function normalizeAreaType(area: unknown, locationName = ''): AreaType {
  const raw = String(area ?? '').trim().toUpperCase();
  const loc = String(locationName ?? '').toLowerCase();
  if (
    raw === 'TRONG TỦ LẠNH' ||
    raw === 'FREEZER' ||
    raw === 'CHILLER' ||
    raw === 'DOOR' ||
    raw === 'VEG_BOX' ||
    raw === 'FRIDGE' ||
    loc.includes('tủ lạnh') ||
    loc.includes('ngăn đông') ||
    loc.includes('ngăn mát') ||
    loc.includes('hộc rau') ||
    loc.includes('cánh tủ')
  ) {
    return 'Trong tủ lạnh';
  }
  return 'Ngoài tủ lạnh';
}

function normalizeItemStatus(status: unknown, qty: number): FoodItemStatus {
  const raw = String(status ?? '').trim().toUpperCase();
  if (raw === 'DISCARDED' || raw === 'DELETED' || raw === 'ĐÃ HỦY') return 'Đã hủy';
  if (raw === 'CONSUMED' || raw === 'FINISHED' || raw === 'ĐÃ HẾT' || qty <= 0) return 'Đã hết';
  return 'Đang sử dụng';
}

function parseCookingGuideSteps(rawGuide: string): string[] {
  const unescaped = rawGuide.replace(/\\r\\n/g, '\n').replace(/\\n/g, '\n').trim();
  if (!unescaped) return ['Sơ chế nguyên liệu sạch sẽ và chế biến theo khẩu vị gia đình.'];
  const rawLines = unescaped.includes('\n')
    ? unescaped.split(/\r?\n+/)
    : unescaped.split(/(?=(?:^|\s)\d+\.\s+)/);
  const cleaned = rawLines
    .map((line) => line.replace(/^\s*(?:Bước\s*)?\d+\s*[.):-]\s*/i, '').trim())
    .filter((line) => line.length > 1);
  return cleaned.length > 0 ? cleaned : [unescaped];
}

function isPantryStapleName(name: string): boolean {
  const low = name.toLowerCase();
  return (
    low.includes('dầu') ||
    low.includes('nước mắm') ||
    low.includes('bột nêm') ||
    low.includes('hạt nêm') ||
    low.includes('muối') ||
    low.includes('đường') ||
    low.includes('tiêu') ||
    low.includes('hành tỏi')
  );
}

function estimatePortionForUnit(ingredientName: string, unitName: string): number {
  const low = ingredientName.toLowerCase();
  const unit = unitName.toLowerCase();
  if (unit === 'kg') {
    if (isPantryStapleName(low)) return 0.05;
    if (low.includes('thịt') || low.includes('bò') || low.includes('cá') || low.includes('tôm') || low.includes('bắp cải')) {
      return 0.3;
    }
    return 0.25;
  }
  if (unit === 'chai' || unit === 'lít' || unit === 'l') return 0.05;
  if (unit === 'hũ') return 0.25;
  if (unit === 'quả' || unit === 'trái') {
    if (low.includes('trứng')) return 2;
    if (low.includes('cà chua')) return 2;
    return 1;
  }
  if (unit === 'bó' || unit === 'gói' || unit === 'hộp' || unit === 'cây' || unit === 'lon') {
    return 1;
  }
  return 1;
}

function estimateRecipeMeta(recipeName: string, stepCount: number): {
  cook_time_minutes: number;
  servings: number;
  priority_hint: string;
} {
  const low = recipeName.toLowerCase();
  if (low.includes('kho')) {
    return {
      cook_time_minutes: 45,
      servings: 4,
      priority_hint: 'Món kho đậm đà — lý tưởng để tiêu thụ thịt tươi & trứng sắp đến hạn dùng.',
    };
  }
  if (low.includes('rim')) {
    return {
      cook_time_minutes: 25,
      servings: 3,
      priority_hint: 'Món rim đưa cơm — tận dụng nhanh hải sản và thịt tươi theo thứ tự ưu tiên FEFO.',
    };
  }
  if (low.includes('canh')) {
    return {
      cook_time_minutes: 18,
      servings: 4,
      priority_hint: 'Món canh thanh mát dễ nấu — giúp giải cứu rau củ, nấm, cà chua cận hạn trong 15–20 phút.',
    };
  }
  if (low.includes('salad') || low.includes('mì')) {
    return {
      cook_time_minutes: 10,
      servings: 2,
      priority_hint: 'Chế biến siêu nhanh trong 10 phút — tận dụng rau tươi và nguyên liệu sẵn có trong tủ.',
    };
  }
  if (low.includes('xào') || low.includes('áp chảo') || low.includes('chiên') || low.includes('hấp')) {
    return {
      cook_time_minutes: stepCount >= 4 ? 15 : 12,
      servings: 3,
      priority_hint: 'Chế biến nhanh trên lửa lớn — giữ trọn độ tươi ngon cho thực phẩm cần dùng gấp theo FEFO.',
    };
  }
  return {
    cook_time_minutes: 20,
    servings: 3,
    priority_hint: 'Gợi ý tối ưu dựa trên tồn kho thực tế và thứ tự ưu tiên hạn sử dụng FEFO.',
  };
}
function normalizeTxAction(actionType: unknown): TransactionActionType {
  const raw = String(actionType ?? '').trim().toUpperCase();
  if (raw === 'IMPORT' || raw === 'NHẬP THÊM') return 'Nhập thêm';
  if (raw === 'USE' || raw === 'CONSUME' || raw === 'SỬ DỤNG') return 'Sử dụng';
  if (raw === 'DELETE' || raw === 'DISCARD' || raw === 'VỨT HỦY') return 'Vứt hủy';
  return 'Điều chỉnh';
}

interface PythonSyncStatePayload {
  ok?: boolean;
  unchanged?: boolean;
  data_version?: number;
  lan_ip?: string;
  wifi_ssid?: string;
  tcp_port?: number;
  udp_port?: number;
  wireshark_filter?: string;
  online_admins?: number;
  connected_clients?: ConnectedClientSession[];
  runtime_control?: PythonRuntimeControlPayload;
  recent_traces?: PythonPacketTracePayload[];
  status?: PythonStatusPayload;
  catalogs?: Record<string, unknown>;
  inventory?: Record<string, unknown>[];
  audit_log?: Record<string, unknown>[];
  recipes?: Record<string, unknown>[] | Record<string, unknown>;
}

export async function fetchPythonHydratedState(
  currentDb: HouseholdDatabaseState,
  sinceVersion?: number,
): Promise<{
  ok: boolean;
  unchanged?: boolean;
  dataVersion?: number;
  db?: HouseholdDatabaseState;
  statusPayload?: PythonStatusPayload;
  connectedClients?: ConnectedClientSession[];
  latency_ms: number;
}> {
  const started = Date.now();
  let st: PythonStatusPayload = {};
  let catData: Record<string, unknown> = {};
  let rawInv: Record<string, unknown>[] = [];
  let rawLogs: Record<string, unknown>[] = [];
  let recPayload: unknown = [];
  let dataVersion = 0;

  const syncQuery =
    typeof sinceVersion === 'number' && sinceVersion > 0
      ? `/api/sync-state?since_version=${sinceVersion}&audit_limit=200`
      : '/api/sync-state?audit_limit=200';

  const syncRes = await pythonApiRequest<PythonSyncStatePayload>('GET', syncQuery);
  if (syncRes.ok && syncRes.data) {
    dataVersion = Number(syncRes.data.data_version ?? syncRes.data.status?.data_version ?? 0);
    if (syncRes.data.unchanged) {
      const partialClients: ConnectedClientSession[] | undefined = Array.isArray(syncRes.data.connected_clients)
        ? syncRes.data.connected_clients.map((c) => ({
            client_id: String(c.client_id ?? ''),
            device_name: String(c.device_name ?? 'Client'),
            ip_address: String(c.ip_address ?? '127.0.0.1'),
            ...(c.port !== undefined ? { port: Number(c.port) } : {}),
            ...(c.src_endpoint ? { src_endpoint: String(c.src_endpoint) } : {}),
            connected_at: String(c.connected_at ?? ''),
            last_seen_at: String(c.last_seen_at ?? ''),
            status: c.status === 'Disconnected' ? 'Disconnected' : 'Connected',
          }))
        : undefined;
      return {
        ok: true,
        unchanged: true,
        dataVersion,
        statusPayload: {
          data_version: dataVersion,
          lan_ip: syncRes.data.lan_ip,
          wifi_ssid: syncRes.data.wifi_ssid,
          tcp_port: syncRes.data.tcp_port,
          udp_port: syncRes.data.udp_port,
          wireshark_filter: syncRes.data.wireshark_filter,
          online_admins: syncRes.data.online_admins ?? syncRes.data.status?.online_admins,
          runtime_control: syncRes.data.runtime_control,
          connected_clients: partialClients,
          recent_traces: Array.isArray(syncRes.data.recent_traces)
            ? syncRes.data.recent_traces
            : undefined,
        },
        connectedClients: partialClients,
        latency_ms: Math.max(1, Date.now() - started),
      };
    }
    st = syncRes.data.status ?? {};
    catData = syncRes.data.catalogs ?? {};
    rawInv = Array.isArray(syncRes.data.inventory) ? syncRes.data.inventory : [];
    rawLogs = Array.isArray(syncRes.data.audit_log) ? syncRes.data.audit_log : [];
    recPayload = syncRes.data.recipes ?? [];
  } else if (syncRes.status === 404) {
    // Fallback to legacy 5-endpoint hydration if connecting to an older server binary
    const [stRes, catRes, invRes, logRes, recRes] = await Promise.all([
      pythonApiRequest<PythonStatusPayload>('GET', '/api/status'),
      pythonApiRequest<Record<string, unknown>>('GET', '/api/catalogs'),
      pythonApiRequest<Record<string, unknown>[]>('GET', '/api/inventory'),
      pythonApiRequest<Record<string, unknown>[]>('GET', '/api/audit-log?limit=200'),
      pythonApiRequest<Record<string, unknown>>('GET', '/api/recipes'),
    ]);

    if (!stRes.ok || !catRes.ok || !invRes.ok) {
      return { ok: false, latency_ms: Math.max(1, Date.now() - started) };
    }

    st = stRes.data ?? {};
    dataVersion = Number(st.data_version ?? 0);
    catData = catRes.data ?? {};
    rawInv = Array.isArray(invRes.data) ? invRes.data : [];
    rawLogs = Array.isArray(logRes.data) ? logRes.data : [];
    recPayload = recRes.data;
  } else {
    return { ok: false, latency_ms: Math.max(1, Date.now() - started) };
  }

  const rawCats = Array.isArray(catData.categories) ? (catData.categories as Record<string, unknown>[]) : [];
  const rawUnits = Array.isArray(catData.units) ? (catData.units as Record<string, unknown>[]) : [];
  const rawLocs = Array.isArray(catData.storage_locations)
    ? (catData.storage_locations as Record<string, unknown>[])
    : Array.isArray(catData.locations)
      ? (catData.locations as Record<string, unknown>[])
      : [];
  const rawFoods = Array.isArray(catData.foods) ? (catData.foods as Record<string, unknown>[]) : [];
  const rawRecipes = Array.isArray(recPayload)
    ? (recPayload as Record<string, unknown>[])
    : recPayload && typeof recPayload === 'object' && Array.isArray((recPayload as Record<string, unknown>).data)
      ? ((recPayload as Record<string, unknown>).data as Record<string, unknown>[])
      : [];

  const categories: Category[] = rawCats.map((c) => ({
    category_id: Number(c.category_id),
    category_name: String(c.category_name ?? ''),
    description: c.description != null ? String(c.description) : null,
  }));

  const units: Unit[] = rawUnits.map((u) => ({
    unit_id: Number(u.unit_id),
    unit_name: String(u.unit_name ?? ''),
    description: u.description != null ? String(u.description) : null,
  }));

  const storage_locations: StorageLocation[] = rawLocs.map((l) => ({
    location_id: Number(l.location_id),
    area_type: normalizeAreaType(l.area_type, String(l.location_name ?? '')),
    location_name: String(l.location_name ?? ''),
    description: l.description != null ? String(l.description) : null,
  }));

  const firstUnitByFood = new Map<number, { unit_id: number; min_threshold: number }>();
  for (const it of rawInv) {
    const fid = Number(it.food_id);
    if (!firstUnitByFood.has(fid)) {
      firstUnitByFood.set(fid, {
        unit_id: Number(it.unit_id || 1),
        min_threshold: Number(it.min_threshold ?? 1),
      });
    }
  }

  const simDate = String(st.simulation_date || currentDb.system_config.simulated_date).slice(0, 10);

  const foods: Food[] = rawFoods.map((f) => {
    const fid = Number(f.food_id);
    const meta = firstUnitByFood.get(fid);
    return {
      food_id: fid,
      food_code: String(f.food_code ?? `TP${String(fid).padStart(3, '0')}`),
      food_name: String(f.food_name ?? ''),
      category_id: Number(f.category_id || 1),
      default_unit_id: meta?.unit_id ?? (units[0]?.unit_id || 1),
      min_quantity: meta?.min_threshold ?? 1,
      brand: f.brand != null ? String(f.brand) : null,
      image_url: f.image_url != null ? String(f.image_url) : null,
      description: f.description != null ? String(f.description) : null,
      created_at: `${simDate} 07:00:00`,
    };
  });

  const food_items: FoodItem[] = rawInv.map((it) => {
    const itemId = Number(it.item_id);
    const qty = Number(it.current_quantity ?? 0);
    const minTh = Number(it.min_threshold ?? 0);
    const impDate = String(it.import_date ?? simDate).slice(0, 10);
    const expDate = String(it.expiration_date ?? simDate).slice(0, 10);
    return {
      item_id: itemId,
      food_id: Number(it.food_id),
      item_code: `LO-${String(itemId).padStart(3, '0')}`,
      location_id: Number(it.location_id),
      unit_id: Number(it.unit_id),
      initial_quantity: Math.max(qty, minTh * 2, 1),
      current_quantity: qty,
      min_threshold: minTh,
      import_date: impDate,
      expiry_date: expDate,
      status: normalizeItemStatus(it.status, qty),
      note: it.notes != null ? String(it.notes) : null,
      updated_at: `${impDate} 08:00:00`,
    };
  });

  const inventory_transactions: InventoryTransaction[] = rawLogs.map((lg) => {
    const rawReason = lg.reason != null ? String(lg.reason) : null;
    let actorDevice = 'Python TCP Server';
    let cleanReason = rawReason;
    if (rawReason) {
      const m = /^\[([^\]]{2,48})\]\s*(.*)$/.exec(rawReason.trim());
      if (m) {
        actorDevice = m[1].trim();
        cleanReason = m[2].trim() || rawReason;
      }
    }
    return {
      transaction_id: Number(lg.transaction_id),
      item_id: Number(lg.item_id),
      action_type: normalizeTxAction(lg.action_type),
      change_quantity: Number(lg.change_quantity ?? 0),
      remaining_quantity: Number(lg.remaining_quantity ?? 0),
      reason: cleanReason,
      transaction_date: String(lg.transaction_time ?? `${simDate} 08:00:00`),
      actor_device: actorDevice,
    };
  });

  const unitNameById = new Map<number, string>(units.map((u) => [u.unit_id, u.unit_name]));
  const foodByLowerName = new Map<string, Food>(
    foods.map((f) => [f.food_name.trim().toLowerCase(), f]),
  );

  const recipes: Recipe[] = rawRecipes.map((r) => {
    const rid = Number(r.recipe_id);
    const names = Array.isArray(r.required_ingredient_names)
      ? (r.required_ingredient_names as unknown[]).map(String)
      : Array.isArray(r.required_ingredients)
        ? (r.required_ingredients as unknown[]).map(String)
        : [];
    const ingredients: RecipeIngredient[] = names.map((name, idx) => {
      const cleanName = name.trim();
      const matchedFood =
        foodByLowerName.get(cleanName.toLowerCase()) ??
        foods.find((f) => {
          const fl = f.food_name.toLowerCase();
          const nl = cleanName.toLowerCase();
          return fl.includes(nl) || nl.includes(fl);
        });
      const resolvedUnitName = matchedFood
        ? (unitNameById.get(matchedFood.default_unit_id) ?? 'phần')
        : 'phần';
      return {
        ingredient_id: rid * 100 + idx + 1,
        food_id: null,
        ingredient_name: cleanName,
        quantity: estimatePortionForUnit(cleanName, resolvedUnitName),
        unit_name: resolvedUnitName,
        is_essential: !isPantryStapleName(cleanName),
      };
    });
    const steps = parseCookingGuideSteps(String(r.cooking_guide ?? ''));
    const recipeName = String(r.recipe_name ?? `Món #${rid}`);
    const fallbackMeta = estimateRecipeMeta(recipeName, steps.length);
    const cookTime = Number(r.cook_time_minutes);
    const servingsNum = Number(r.servings);
    const customHint = typeof r.priority_hint === 'string' && r.priority_hint.trim() ? r.priority_hint.trim() : '';
    return {
      recipe_id: rid,
      recipe_name: recipeName,
      cook_time_minutes: Number.isFinite(cookTime) && cookTime > 0 ? cookTime : fallbackMeta.cook_time_minutes,
      servings: Number.isFinite(servingsNum) && servingsNum > 0 ? servingsNum : fallbackMeta.servings,
      priority_hint: customHint || fallbackMeta.priority_hint,
      ingredients,
      steps,
    };
  });

  const serverIp =
    (typeof st.lan_ip === 'string' && st.lan_ip.trim()) ||
    (typeof window !== 'undefined' && window.location?.hostname && window.location.hostname !== ''
      ? window.location.hostname
      : '') ||
    currentDb.system_config.server_ip;
  const serverPort = Number(st.tcp_port || st.port || 9000);

  const resolvedTz =
    typeof st.timezone === 'string' && st.timezone.trim()
      ? st.timezone
      : currentDb.system_config.timezone;
  const todayInTz = getTodayInTimezone(resolvedTz);
  const isUsingRealToday = simDate === todayInTz;

  const system_config: SystemConfig = {
    ...currentDb.system_config,
    simulated_date: isUsingRealToday ? '2026-11-15' : simDate,
    use_simulated_date: !isUsingRealToday,
    timezone: resolvedTz,
    warning_days_threshold: Number(st.warning_days_threshold ?? currentDb.system_config.warning_days_threshold),
    fefo_high_days: Number(st.fefo_high_days ?? currentDb.system_config.fefo_high_days),
    fefo_medium_days: Number(st.fefo_medium_days ?? currentDb.system_config.fefo_medium_days),
    min_quantity_default: Number(st.min_quantity_default ?? currentDb.system_config.min_quantity_default),
    pairing_pin:
      typeof st.pairing_pin === 'string' && st.pairing_pin.trim()
        ? st.pairing_pin.trim()
        : currentDb.system_config.pairing_pin,
    server_ip: serverIp,
    server_port: serverPort,
  };

  const connectedClients: ConnectedClientSession[] = Array.isArray(st.connected_clients)
    ? st.connected_clients.map((c) => ({
        client_id: String(c.client_id ?? ''),
        device_name: String(c.device_name ?? 'Client'),
        ip_address: String(c.ip_address ?? '127.0.0.1'),
        ...(c.port !== undefined ? { port: Number(c.port) } : {}),
        ...(c.src_endpoint ? { src_endpoint: String(c.src_endpoint) } : {}),
        connected_at: String(c.connected_at ?? ''),
        last_seen_at: String(c.last_seen_at ?? ''),
        status: c.status === 'Disconnected' ? 'Disconnected' : 'Connected',
      }))
    : [];

  const maxId = (nums: number[]): number => (nums.length > 0 ? Math.max(...nums) + 1 : 1);

  const hydrated: HouseholdDatabaseState = {
    categories: categories.length > 0 ? categories : currentDb.categories,
    units: units.length > 0 ? units : currentDb.units,
    storage_locations: storage_locations.length > 0 ? storage_locations : currentDb.storage_locations,
    foods: foods.length > 0 ? foods : currentDb.foods,
    food_items,
    inventory_transactions,
    system_settings: currentDb.system_settings,
    system_config,
    recipes: recipes.length > 0 ? recipes : currentDb.recipes,
    next_ids: {
      category: maxId(categories.map((c) => c.category_id)),
      unit: maxId(units.map((u) => u.unit_id)),
      location: maxId(storage_locations.map((l) => l.location_id)),
      food: maxId(foods.map((f) => f.food_id)),
      item: maxId(food_items.map((i) => i.item_id)),
      transaction: maxId(inventory_transactions.map((t) => t.transaction_id)),
      recipe: maxId(recipes.map((r) => r.recipe_id)),
    },
  };

  return {
    ok: true,
    unchanged: false,
    dataVersion,
    db: hydrated,
    statusPayload: st,
    connectedClients,
    latency_ms: Math.max(1, Date.now() - started),
  };
}
