import { listAiScanPresets, runSimulatedAiScan } from '../data/ai-scan-presets';
import { createInitialDatabaseState } from '../data/sql-seed-dataset';
import { formatIsoTimestampInTimezone, getTodayInTimezone, shiftIsoDate } from '../domain/calendar-date';
import {
  fetchPythonHydratedState,
  getNativeBridgeWindow,
  getPythonApiBase,
  hasNativeBridge,
  isAdminAppRole,
  isLivePythonServerOrigin,
  isRealBrowserEnvironment,
  isServerAppRole,
  mapPythonErrorToProtocolError,
  pythonApiRequest,
  setActivePythonClientId,
  waitForNativeBridgeReady,
  type PythonPacketTracePayload,
  type PythonRuntimeControlPayload,
} from './python-live-bridge';
import type {
  AiScanPreset,
  CatalogBundle,
  HouseholdDatabaseState,
  SystemConfig,
} from '../domain/food-entities';
import type {
  ConnectedClientSession,
  FaultInjectionMode,
  PacketDirection,
  PacketLogEntry,
  ProtocolAction,
  ProtocolError,
  ProtocolRequestMap,
  ServerPushEvent,
  ServerResponse,
  ServerRuntimeConfig,
  ServerStatusSnapshot,
  WirePushMessage,
  WireRpcEnvelope,
  WireRpcReply,
} from '../domain/protocol-contracts';
import { calculateAlertsSummary } from '../engine/alerts-calculator';
import { aggregateAnalytics } from '../engine/analytics-aggregator';
import {
  generateFefoRecommendations,
  resolveEffectiveDate,
  suggestRecipesForPantry,
} from '../engine/fefo-recommender';
import {
  adjustFood,
  cancelFoodItem,
  checkFoodDuplicate,
  cookRecipe,
  createFoodItem,
  deleteCategory,
  deleteLocation,
  deleteRecipe,
  deleteUnit,
  getAuditLogs,
  getCatalogMetadata,
  getItemDetail,
  moveFoodLocation,
  restockFood,
  saveCategory,
  saveLocation,
  saveRecipe,
  saveUnit,
  searchFoodItems,
  shiftSimulatedDate,
  updateFoodItem,
  updateSystemConfig,
  useFood,
} from '../engine/inventory-ledger';

export const BROADCAST_CHANNEL_NAME = 'food_mgmt_cs_v1';
const DB_STORAGE_KEY = 'food_mgmt_sim_db_v1';
const RUNTIME_STORAGE_KEY = 'food_mgmt_sim_runtime_v1';
const MAX_PACKET_LOGS = 150;
const SERVER_VERSION = '1.0.0-sim';

export interface SimulatedServerNodeOptions {
  persistToStorage?: boolean;
  enableBroadcastChannel?: boolean;
  storageKeyPrefix?: string;
}

interface PersistedRuntimePayload {
  runtime: ServerRuntimeConfig;
  connected_clients: ConnectedClientSession[];
  packet_logs: PacketLogEntry[];
}

function safeGetStorage(): Storage | null {
  try {
    if (typeof window !== 'undefined' && window.localStorage) {
      return window.localStorage;
    }
  } catch {
    return null;
  }
  return null;
}

function createInitialRuntimeState(): PersistedRuntimePayload {
  const initialDate = createInitialDatabaseState().system_config.simulated_date;
  return {
    runtime: {
      server_running: true,
      db_healthy: true,
      simulated_latency_ms: 40,
      force_next_error: 'NONE',
      minimized_to_tray: false,
    },
    connected_clients: [
      {
        client_id: 'mob-kitchen-01',
        device_name: 'Điện thoại Bếp (Demo)',
        ip_address: '192.168.1.24',
        connected_at: `${initialDate} 07:15:00`,
        last_seen_at: `${initialDate} 08:02:10`,
        status: 'Connected',
      },
    ],
    packet_logs: [
      {
        id: 'pkt-init-1',
        timestamp: `${initialDate} 07:15:00`,
        direction: 'CLIENT->SERVER',
        device: 'Điện thoại Bếp (Demo)',
        action: 'PING_HANDSHAKE',
        status: 'OK',
        latency_ms: 18,
        payload_summary: '192.168.1.10:9000 · Frame FEFO 14B Handshake ACK (v1.0.0-sim)',
        packet_type: 'PING',
        seq: 1,
        byte_length: 62,
        header_hex: '46 45 46 4F 01 04 00 00 00 01 00 00 00 30',
        src_endpoint: '192.168.1.24:51420',
        dst_endpoint: '192.168.1.10:9000',
        raw_payload_preview: '{"action":"PING","device":"Điện thoại Bếp (Demo)"}',
      },
      {
        id: 'pkt-init-2',
        timestamp: `${initialDate} 07:15:01`,
        direction: 'SERVER->CLIENT',
        device: 'Điện thoại Bếp (Demo)',
        action: 'GET_FEFO_LIST',
        status: 'OK',
        latency_ms: 24,
        payload_summary: 'Trả 12 lô đủ điều kiện FEFO (loại 2 lô quá hạn)',
        packet_type: 'RES',
        seq: 2,
        byte_length: 1420,
        header_hex: '46 45 46 4F 01 02 00 00 00 02 00 00 05 7E',
        src_endpoint: '192.168.1.10:9000',
        dst_endpoint: '192.168.1.24:51420',
        raw_payload_preview: '{"ok":true,"items_count":12}',
      },
      {
        id: 'pkt-init-3',
        timestamp: `${initialDate} 08:02:10`,
        direction: 'SERVER->PUSH',
        device: 'Broadcast All',
        action: 'ALERTS_UPDATED',
        status: 'PUSH',
        latency_ms: 5,
        payload_summary: 'Đồng bộ cảnh báo: 2 quá hạn, 1 cận hạn, 5 sắp hết',
        packet_type: 'PUSH',
        seq: 3,
        byte_length: 128,
        header_hex: '46 45 46 4F 01 03 00 00 00 03 00 00 00 72',
        src_endpoint: '192.168.1.10:9000',
        dst_endpoint: '192.168.1.24:51420',
        raw_payload_preview: '{"event":"ALERTS_UPDATED","expired":2,"expiring":1,"low":5}',
      },
    ],
  };
}

function delay(ms: number): Promise<void> {
  if (ms <= 0) return Promise.resolve();
  return new Promise((resolve) => setTimeout(resolve, ms));
}

export class SimulatedServerNode {
  private db: HouseholdDatabaseState;
  private runtime: ServerRuntimeConfig;
  private connectedClients: ConnectedClientSession[];
  private packetLogs: PacketLogEntry[];
  private stickyFault = false;
  private seqCounter = 1;

  private readonly persistToStorage: boolean;
  private readonly dbStorageKey: string;
  private readonly runtimeStorageKey: string;

  private readonly statusListeners = new Set<(snapshot: ServerStatusSnapshot) => void>();
  private readonly pushListeners = new Set<(event: ServerPushEvent) => void>();
  private broadcastChannel: BroadcastChannel | null = null;

  private pythonLiveEnabled = false;
  private sseSource: EventSource | null = null;
  private nativePushRegistered = false;
  private statusPollTimer: ReturnType<typeof setInterval> | null = null;
  private backgroundSyncTimer: ReturnType<typeof setInterval> | null = null;
  private syncRetryTimer: ReturnType<typeof setTimeout> | null = null;
  private syncRetryCount = 0;
  private lifecycleListenersAttached = false;
  private lastSyncedDataVersion = 0;
  private pythonSyncPromise: Promise<boolean> | null = null;
  private pendingPythonResync = false;
  private pendingPythonEmitPush = false;
  private pendingPythonPushSummary: string | undefined = undefined;
  private pendingPythonPushSource: string | undefined = undefined;
  private liveClientsVersion = 0;
  private wifiSsid = '';
  private onlineAdmins = 0;
  private kickedByServerMessage: string | null = null;
  private lastCookRecipeSummary: { deducted_count: number; skipped_missing: number } | null = null;

  constructor(options: SimulatedServerNodeOptions = {}) {
    this.persistToStorage = options.persistToStorage ?? true;
    const prefix = options.storageKeyPrefix ? `${options.storageKeyPrefix}_` : '';
    this.dbStorageKey = `${prefix}${DB_STORAGE_KEY}`;
    this.runtimeStorageKey = `${prefix}${RUNTIME_STORAGE_KEY}`;

    const loadedDb = this.loadDbFromStorage();
    this.db = loadedDb ?? createInitialDatabaseState();

    const loadedRuntime = this.loadRuntimeFromStorage();
    const initialRt = createInitialRuntimeState();
    this.runtime = loadedRuntime?.runtime ?? initialRt.runtime;
    this.connectedClients = loadedRuntime?.connected_clients ?? initialRt.connected_clients;
    this.packetLogs = loadedRuntime?.packet_logs ?? initialRt.packet_logs;

    const livePythonOrigin = isLivePythonServerOrigin();
    if (livePythonOrigin) {
      this.runtime.simulated_latency_ms = 0;
    }

    if (options.enableBroadcastChannel && !livePythonOrigin && typeof BroadcastChannel !== 'undefined') {
      this.attachBroadcastChannel();
    }

    if (isRealBrowserEnvironment()) {
      void this.initPythonLiveBridge();
    }
  }

  private async initPythonLiveBridge(): Promise<void> {
    await waitForNativeBridgeReady(2500);
    // Attach TCP Push / SSE & self-healing version-check safety net immediately
    this.connectPythonSse();
    this.attachBackgroundSyncSafetyNet();
    const ok = await this.syncFromPythonServer(false);
    if (!ok) return;
    this.pythonLiveEnabled = true;
    this.runtime.simulated_latency_ms = 0;
    // Remove mock prototype init packet rows so Packet Log reflects 100% live Python TCP Socket traffic
    this.packetLogs = this.packetLogs.filter((p) => !p.id.startsWith('pkt-init-'));
    this.appendPacketLog({
      direction: 'SERVER->PUSH',
      device: 'Python TCP Server (SQLite)',
      action: 'PYTHON_BRIDGE_CONNECTED',
      status: 'OK',
      latency_ms: 2,
      payload_summary: `Kết nối trực tiếp Python TCP Socket + SQLite 3NF WAL tại ${this.db.system_config.server_ip}:${this.db.system_config.server_port}${this.wifiSsid ? ` (Wi-Fi: ${this.wifiSsid})` : ''}`,
    });
    this.emitPushEvent({
      type: 'INVENTORY_CHANGED',
      timestamp: this.nowFormatted(),
      source_device: 'Python TCP Server',
      summary: 'Đã nạp dữ liệu thực tế từ CSDL SQLite (TCP :9000)',
    });
    this.notifyStatusSubscribers();
  }

  private attachBackgroundSyncSafetyNet(): void {
    if (this.lifecycleListenersAttached || typeof window === 'undefined') return;
    this.lifecycleListenersAttached = true;

    let lastTimerCheckAt = 0;
    const checkIfChanged = (fromTimer = false) => {
      if (!this.pythonLiveEnabled || this.kickedByServerMessage || this.pythonSyncPromise) return;
      if (typeof document !== 'undefined' && document.visibilityState === 'hidden') return;
      if (fromTimer) {
        const nowMs = Date.now();
        if (this.nativePushRegistered && nowMs - lastTimerCheckAt < 30000) {
          return;
        }
        lastTimerCheckAt = nowMs;
      }
      if (this.lastSyncedDataVersion <= 0) {
        void this.syncFromPythonServer(true, 'Tự động đồng bộ dữ liệu mới từ máy chủ', 'Thiết bị gia đình');
        return;
      }
      void this.syncFromPythonServer(
        true,
        'Tự động đồng bộ thay đổi mới từ thiết bị khác',
        'Thiết bị gia đình',
        this.lastSyncedDataVersion,
      );
    };

    if (!this.backgroundSyncTimer) {
      const intervalMs = this.nativePushRegistered ? 30000 : 5000;
      this.backgroundSyncTimer = setInterval(() => checkIfChanged(true), intervalMs);
    }

    if (typeof document !== 'undefined') {
      document.addEventListener('visibilitychange', () => {
        if (document.visibilityState === 'visible') {
          checkIfChanged(false);
        }
      });
    }
    window.addEventListener('focus', () => checkIfChanged(false));
    window.addEventListener('online', () => checkIfChanged(false));
    window.addEventListener('fefo:resume', () => checkIfChanged(false));
  }

  private async syncFromPythonServer(
    emitPush = false,
    pushSummary?: string,
    pushSourceDevice?: string,
    sinceVersion?: number,
  ): Promise<boolean> {
    if (this.pythonSyncPromise) {
      // Never lose an explicit full resync behind a conditional background check
      if (sinceVersion === undefined) {
        this.pendingPythonResync = true;
        if (emitPush) {
          this.pendingPythonEmitPush = true;
          this.pendingPythonPushSummary = pushSummary ?? this.pendingPythonPushSummary;
          this.pendingPythonPushSource = pushSourceDevice ?? this.pendingPythonPushSource;
        }
      }
      return this.pythonSyncPromise;
    }
    this.pythonSyncPromise = (async () => {
      try {
        const clientsVerBefore = this.liveClientsVersion;
        const res = await fetchPythonHydratedState(this.db, sinceVersion);
        if (!res.ok) {
          // If an SSE-triggered sync failed due to a transient network blip, auto-retry up to 3 times
          if (emitPush && sinceVersion === undefined && this.syncRetryCount < 3) {
            this.syncRetryCount += 1;
            if (this.syncRetryTimer) clearTimeout(this.syncRetryTimer);
            this.syncRetryTimer = setTimeout(() => {
              this.syncRetryTimer = null;
              void this.syncFromPythonServer(true, pushSummary, pushSourceDevice);
            }, 1400);
          }
          return false;
        }

        if (res.unchanged) {
          let metaChanged = false;
          if (typeof res.statusPayload?.wifi_ssid === 'string' && res.statusPayload.wifi_ssid !== this.wifiSsid) {
            this.wifiSsid = res.statusPayload.wifi_ssid;
            metaChanged = true;
          }
          if (typeof res.statusPayload?.online_admins === 'number' && res.statusPayload.online_admins !== this.onlineAdmins) {
            this.onlineAdmins = res.statusPayload.online_admins;
            metaChanged = true;
          }
          if (res.statusPayload?.runtime_control) {
            const prevSig = JSON.stringify(this.runtime);
            this.applyLiveRuntimeControl(res.statusPayload.runtime_control, false);
            if (JSON.stringify(this.runtime) !== prevSig) metaChanged = true;
          }
          if (Array.isArray(res.connectedClients) && this.liveClientsVersion === clientsVerBefore) {
            const prevSig = JSON.stringify(this.connectedClients);
            this.connectedClients = res.connectedClients;
            if (JSON.stringify(this.connectedClients) !== prevSig) metaChanged = true;
          }
          if (Array.isArray(res.statusPayload?.recent_traces) && res.statusPayload.recent_traces.length > 0) {
            if (this.mergeRecentTraces(res.statusPayload.recent_traces)) {
              metaChanged = true;
            }
          }
          if (metaChanged) {
            this.notifyStatusSubscribers();
          }
          return true;
        }

        if (!res.db) return false;
        this.syncRetryCount = 0;
        if (this.syncRetryTimer) {
          clearTimeout(this.syncRetryTimer);
          this.syncRetryTimer = null;
        }

        if (typeof res.dataVersion === 'number' && res.dataVersion > 0) {
          this.lastSyncedDataVersion = res.dataVersion;
        }
        this.db = res.db;
        this.pythonLiveEnabled = true;
        this.runtime.simulated_latency_ms = 0;
        if (typeof res.statusPayload?.wifi_ssid === 'string') {
          this.wifiSsid = res.statusPayload.wifi_ssid;
        }
        if (typeof res.statusPayload?.online_admins === 'number') {
          this.onlineAdmins = res.statusPayload.online_admins;
        }
        if (res.statusPayload?.runtime_control) {
          this.applyLiveRuntimeControl(res.statusPayload.runtime_control, false);
        }
        if (Array.isArray(res.statusPayload?.recent_traces) && res.statusPayload.recent_traces.length > 0) {
          this.mergeRecentTraces(res.statusPayload.recent_traces);
        }
        // Only apply polled connected_clients if no newer real-time push clients_changed arrived mid-flight
        if (Array.isArray(res.connectedClients) && this.liveClientsVersion === clientsVerBefore) {
          this.connectedClients = res.connectedClients;
        }
        this.persistState();
        if (emitPush) {
          this.emitPushEvent({
            type: 'INVENTORY_CHANGED',
            timestamp: this.nowFormatted(),
            source_device: pushSourceDevice || 'Thiết bị gia đình',
            summary: pushSummary ?? 'Đồng bộ dữ liệu thời gian thực từ máy chủ',
          });
        }
        this.notifyStatusSubscribers();
        return true;
      } finally {
        this.pythonSyncPromise = null;
        if (this.pendingPythonResync) {
          const nextEmit = this.pendingPythonEmitPush;
          const nextSummary = this.pendingPythonPushSummary;
          const nextSource = this.pendingPythonPushSource;
          this.pendingPythonResync = false;
          this.pendingPythonEmitPush = false;
          this.pendingPythonPushSummary = undefined;
          this.pendingPythonPushSource = undefined;
          void this.syncFromPythonServer(nextEmit, nextSummary, nextSource);
        }
      }
    })();
    return this.pythonSyncPromise;
  }

  private applyLiveRuntimeControl(ctrl: PythonRuntimeControlPayload, emitStatusPush = true): void {
    const prevRunning = this.runtime.server_running;
    if (typeof ctrl.server_running === 'boolean') {
      this.runtime.server_running = ctrl.server_running;
    }
    if (typeof ctrl.db_healthy === 'boolean') {
      this.runtime.db_healthy = ctrl.db_healthy;
    }
    if (typeof ctrl.force_next_error === 'string') {
      const m = ctrl.force_next_error.trim().toUpperCase();
      if (
        m === 'NONE' ||
        m === 'TIMEOUT' ||
        m === 'NETWORK_DROP' ||
        m === 'DB_ERROR' ||
        m === 'CONFLICT_STALE_STOCK'
      ) {
        this.runtime.force_next_error = m;
      }
    }
    if (emitStatusPush && prevRunning !== this.runtime.server_running) {
      this.emitPushEvent({
        type: 'SERVER_STATUS_CHANGED',
        timestamp: this.nowFormatted(),
        source_device: 'Server Console',
        summary: this.runtime.server_running
          ? 'Desktop Server đã khởi động lại'
          : 'Desktop Server đã tạm dừng',
      });
    }
  }

  private customDeviceLabel: string | null = null;
  private activeSseClientId: string | null = null;

  public disconnectPythonSse(): void {
    const cid = this.activeSseClientId;
    this.activeSseClientId = null;
    this.nativePushRegistered = false;
    if (this.sseSource) {
      this.sseSource.close();
      this.sseSource = null;
    }
    const win = getNativeBridgeWindow();
    if (win) {
      try {
        if (typeof win.pywebview?.api?.disconnect_tcp_client === 'function') {
          void Promise.resolve(win.pywebview.api.disconnect_tcp_client(cid ?? '')).catch(() => {});
          return;
        }
        if (typeof win.AndroidBridge?.disconnectTcpClient === 'function') {
          win.AndroidBridge.disconnectTcpClient(cid ?? '');
          return;
        }
      } catch {
        // Ignore bridge disconnect error
      }
    }
    if (cid && isRealBrowserEnvironment() && !hasNativeBridge()) {
      void pythonApiRequest('POST', '/api/system/disconnect-client', { client_id: cid });
    }
  }

  public async reconnectToPythonServer(deviceLabel?: string): Promise<boolean> {
    if (deviceLabel && deviceLabel.trim()) {
      this.customDeviceLabel = deviceLabel.trim();
    }
    if (!isRealBrowserEnvironment()) {
      this.kickedByServerMessage = null;
      this.notifyStatusSubscribers();
      return true;
    }
    const st = await pythonApiRequest<{
      online_admins?: number;
      runtime_control?: PythonRuntimeControlPayload;
    }>('GET', '/api/status');
    if (!st.ok || !st.data) {
      return false;
    }
    if (typeof st.data.online_admins === 'number') {
      this.onlineAdmins = st.data.online_admins;
    }
    if (st.data.runtime_control) {
      this.applyLiveRuntimeControl(st.data.runtime_control, false);
    }
    if (!this.runtime.server_running) {
      this.notifyStatusSubscribers();
      return false;
    }
    const wasKicked = this.kickedByServerMessage !== null;
    this.kickedByServerMessage = null;
    this.pythonLiveEnabled = true;
    const streamDisconnected = hasNativeBridge()
      ? !this.nativePushRegistered
      : !this.sseSource ||
        (typeof EventSource !== 'undefined' && this.sseSource.readyState === EventSource.CLOSED);
    if (wasKicked || streamDisconnected || Boolean(deviceLabel && deviceLabel.trim())) {
      if (this.sseSource) {
        this.sseSource.close();
        this.sseSource = null;
      }
      this.connectPythonSse();
    }
    await this.syncFromPythonServer(true, 'Đã kết nối lại với Python TCP Server');
    this.notifyStatusSubscribers();
    return true;
  }

  private mapTraceToPacketLogEntry(t: PythonPacketTracePayload): PacketLogEntry {
    const rawDir = String(t.direction || '').toUpperCase();
    const direction: PacketDirection =
      rawDir === 'SERVER->CLIENT' || rawDir === 'SERVER->PUSH' || rawDir === 'CLIENT->SERVER'
        ? (rawDir as PacketDirection)
        : t.packet_type === 'PUSH'
          ? 'SERVER->PUSH'
          : t.packet_type === 'RES' || t.packet_type === 'PONG'
            ? 'SERVER->CLIENT'
            : 'CLIENT->SERVER';
    const rawStatus = String(t.status || '').toUpperCase();
    const status: PacketLogEntry['status'] =
      rawStatus === 'ERROR' || t.packet_type === 'ERR'
        ? 'ERROR'
        : rawStatus === 'PUSH' || t.packet_type === 'PUSH'
          ? 'PUSH'
          : 'OK';
    return {
      id: String(t.id || `srv-trace-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`),
      timestamp: String(t.timestamp || this.nowFormatted()),
      direction,
      device: String(t.device || 'Client'),
      action: String(t.action || 'TCP'),
      status,
      latency_ms: Number(t.latency_ms ?? 1),
      payload_summary: String(t.payload_summary || ''),
      ...(t.packet_type ? { packet_type: String(t.packet_type) } : {}),
      ...(t.seq !== undefined ? { seq: Number(t.seq) } : {}),
      ...(t.byte_length !== undefined ? { byte_length: Number(t.byte_length) } : {}),
      ...(t.header_hex ? { header_hex: String(t.header_hex) } : {}),
      ...(t.src_endpoint ? { src_endpoint: String(t.src_endpoint) } : {}),
      ...(t.dst_endpoint ? { dst_endpoint: String(t.dst_endpoint) } : {}),
      ...(t.raw_payload_preview ? { raw_payload_preview: String(t.raw_payload_preview) } : {}),
      ...(t.role ? { role: String(t.role) } : {}),
    };
  }

  private mergeRecentTraces(rawTraces: PythonPacketTracePayload[]): boolean {
    if (!Array.isArray(rawTraces) || rawTraces.length === 0) return false;
    const existingIds = new Set(this.packetLogs.map((p) => p.id));
    const incoming = rawTraces
      .filter((t) => t && t.id && !existingIds.has(String(t.id)))
      .map((t) => this.mapTraceToPacketLogEntry(t));
    if (incoming.length === 0) return false;
    this.packetLogs = [...incoming, ...this.packetLogs].slice(0, MAX_PACKET_LOGS);
    return true;
  }

  private applyLiveClientsList(rawClients: unknown): void {
    if (!Array.isArray(rawClients)) return;
    this.liveClientsVersion += 1;
    this.connectedClients = rawClients.map((c: Record<string, unknown>) => ({
      client_id: String(c.client_id ?? ''),
      device_name: String(c.device_name ?? 'Client'),
      ip_address: String(c.ip_address ?? '127.0.0.1'),
      ...(c.port !== undefined ? { port: Number(c.port) } : {}),
      ...(c.src_endpoint ? { src_endpoint: String(c.src_endpoint) } : {}),
      connected_at: String(c.connected_at ?? ''),
      last_seen_at: String(c.last_seen_at ?? ''),
      status: c.status === 'Disconnected' ? 'Disconnected' : 'Connected',
    }));
  }

  private async refreshLiveStatusOnly(): Promise<void> {
    const clientsVerBefore = this.liveClientsVersion;
    const res = await pythonApiRequest<{
      lan_ip?: string;
      wifi_ssid?: string;
      online_admins?: number;
      connected_clients?: unknown;
      recent_traces?: PythonPacketTracePayload[];
    }>('GET', '/api/status');
    if (!res.ok || !res.data) return;
    let changed = false;
    if (typeof res.data.lan_ip === 'string' && res.data.lan_ip.trim() && res.data.lan_ip.trim() !== this.db.system_config.server_ip) {
      this.db.system_config.server_ip = res.data.lan_ip.trim();
      changed = true;
    }
    if (typeof res.data.wifi_ssid === 'string' && res.data.wifi_ssid !== this.wifiSsid) {
      this.wifiSsid = res.data.wifi_ssid;
      changed = true;
    }
    if (typeof res.data.online_admins === 'number' && res.data.online_admins !== this.onlineAdmins) {
      this.onlineAdmins = res.data.online_admins;
      changed = true;
    }
    if (Array.isArray(res.data.connected_clients) && this.liveClientsVersion === clientsVerBefore) {
      const prevSig = JSON.stringify(this.connectedClients);
      this.applyLiveClientsList(res.data.connected_clients);
      if (JSON.stringify(this.connectedClients) !== prevSig) {
        changed = true;
      }
    }
    if (Array.isArray(res.data.recent_traces) && res.data.recent_traces.length > 0) {
      if (this.mergeRecentTraces(res.data.recent_traces)) {
        changed = true;
      }
    }
    if (changed) {
      this.notifyStatusSubscribers();
    }
  }

  private handlePythonPushEvent(eventName: string, rawPayload: unknown): void {
    try {
      let parsedObj: Record<string, unknown>;
      if (typeof rawPayload === 'string') {
        parsedObj = JSON.parse(rawPayload || '{}') as Record<string, unknown>;
      } else if (rawPayload && typeof rawPayload === 'object') {
        parsedObj = rawPayload as Record<string, unknown>;
      } else {
        parsedObj = {};
      }
      // Unwrap outer PUSH envelope `{ event, action, timestamp, data }` if bridge passed it verbatim
      if (
        typeof parsedObj.event === 'string' &&
        parsedObj.data &&
        typeof parsedObj.data === 'object' &&
        !Array.isArray(parsedObj.data) &&
        !('header_hex' in parsedObj)
      ) {
        parsedObj = parsedObj.data as Record<string, unknown>;
      }

      const evt = eventName.trim();
      if (evt === 'connected') {
        const parsed = parsedObj as {
          data_version?: number;
          online_admins?: number;
          connected_clients?: unknown;
          lan_ip?: string;
          wifi_ssid?: string;
          runtime_control?: PythonRuntimeControlPayload;
          recent_traces?: PythonPacketTracePayload[];
        };
        if (typeof parsed.online_admins === 'number') {
          this.onlineAdmins = parsed.online_admins;
        }
        if (Array.isArray(parsed.connected_clients)) {
          this.applyLiveClientsList(parsed.connected_clients);
        }
        if (typeof parsed.lan_ip === 'string' && parsed.lan_ip.trim()) {
          this.db.system_config.server_ip = parsed.lan_ip.trim();
        }
        if (typeof parsed.wifi_ssid === 'string') {
          this.wifiSsid = parsed.wifi_ssid;
        }
        if (parsed.runtime_control) {
          this.applyLiveRuntimeControl(parsed.runtime_control, false);
        }
        if (Array.isArray(parsed.recent_traces) && parsed.recent_traces.length > 0) {
          this.mergeRecentTraces(parsed.recent_traces);
        }
        this.notifyStatusSubscribers();
        if (
          this.pythonLiveEnabled &&
          typeof parsed.data_version === 'number' &&
          parsed.data_version > 0 &&
          parsed.data_version !== this.lastSyncedDataVersion
        ) {
          void this.syncFromPythonServer(true, 'Tự đồng bộ dữ liệu mới nhất sau khi kết nối lại', 'Server Console');
        }
        return;
      }

      if (evt === 'server_trace') {
        const t = parsedObj as PythonPacketTracePayload;
        const entry = this.mapTraceToPacketLogEntry(t);
        if (this.packetLogs.some((p) => p.id === entry.id)) return;
        this.packetLogs.unshift(entry);
        if (this.packetLogs.length > MAX_PACKET_LOGS) {
          this.packetLogs.length = MAX_PACKET_LOGS;
        }
        this.notifyStatusSubscribers();
        return;
      }

      if (evt === 'kicked') {
        const msg =
          typeof parsedObj.message === 'string' && parsedObj.message
            ? parsedObj.message
            : 'Phiên của bạn đã bị ngắt kết nối từ Server Console.';
        if (this.sseSource) {
          this.sseSource.close();
          this.sseSource = null;
        }
        this.nativePushRegistered = false;
        this.kickedByServerMessage = msg;
        this.appendPacketLog({
          direction: 'SERVER->PUSH',
          device: 'Server Console',
          action: 'CLIENT_KICKED',
          status: 'ERROR',
          latency_ms: 1,
          payload_summary: msg,
          packet_type: 'PUSH',
        });
        this.emitPushEvent({
          type: 'CLIENT_DISCONNECTED',
          timestamp: this.nowFormatted(),
          source_device: 'Server Console',
          summary: msg,
          target_client_id: '*',
        });
        this.notifyStatusSubscribers();
        return;
      }

      if (evt === 'runtime_changed') {
        const parsed = parsedObj as {
          action?: string;
          fault?: string;
          path?: string;
          runtime_control?: PythonRuntimeControlPayload;
        };
        if (parsed.runtime_control) {
          this.applyLiveRuntimeControl(parsed.runtime_control, true);
        }
        if (parsed.action === 'fault_triggered') {
          this.appendPacketLog({
            direction: 'SERVER->CLIENT',
            device: 'Fault Injector',
            action: `FAULT:${parsed.fault || 'ERROR'}`,
            status: 'ERROR',
            latency_ms: 1,
            payload_summary: `Đã kích hoạt tiêm lỗi ${parsed.fault} cho yêu cầu ${parsed.path || '/api/...'}`,
            packet_type: 'ERR',
          });
        } else {
          this.appendPacketLog({
            direction: 'SERVER->PUSH',
            device: 'Server Console',
            action: 'RUNTIME_CONTROL',
            status: this.runtime.server_running && this.runtime.db_healthy ? 'PUSH' : 'ERROR',
            latency_ms: 1,
            payload_summary: `Listener=${this.runtime.server_running ? 'ON' : 'PAUSED'} · DB=${this.runtime.db_healthy ? 'OK' : 'DOWN'} · Fault=${this.runtime.force_next_error}`,
            packet_type: 'PUSH',
          });
        }
        this.notifyStatusSubscribers();
        return;
      }

      if (evt === 'admin_notice') {
        const notice = parsedObj as {
          id?: string;
          title?: string;
          message?: string;
          severity?: string;
          target_client_id?: string;
          sender?: string;
          created_at?: string;
        };
        const targetCid = String(notice.target_client_id || '').trim();
        const isTarget = !targetCid || (this.activeSseClientId && targetCid === this.activeSseClientId);
        if (isTarget && typeof window !== 'undefined') {
          window.dispatchEvent(new CustomEvent('fefo:admin-notice', { detail: notice }));
        }
        if (typeof window !== 'undefined') {
          window.dispatchEvent(new CustomEvent('fefo:admin-overview'));
        }
        this.appendPacketLog({
          direction: 'SERVER->PUSH',
          device: String(notice.sender || 'Admin App'),
          action: 'PUSH:admin_notice',
          status: 'PUSH',
          latency_ms: 1,
          payload_summary: `${notice.title || 'Thông báo Admin'}: ${notice.message || ''}`,
          packet_type: 'PUSH',
        });
        this.notifyStatusSubscribers();
        return;
      }

      if (evt === 'client_restriction_changed') {
        const info = parsedObj as {
          client_id?: string;
          restricted?: boolean;
          reason?: string;
        };
        const targetCid = String(info.client_id || '').trim();
        const appliesToMe =
          targetCid === '*' || (Boolean(this.activeSseClientId) && targetCid === this.activeSseClientId);
        if (appliesToMe && typeof window !== 'undefined') {
          window.dispatchEvent(
            new CustomEvent('fefo:client-restriction', {
              detail: {
                restricted: Boolean(info.restricted),
                reason: String(info.reason || ''),
              },
            }),
          );
        }
        if (typeof window !== 'undefined') {
          window.dispatchEvent(new CustomEvent('fefo:admin-overview'));
        }
        this.appendPacketLog({
          direction: 'SERVER->PUSH',
          device: 'Admin App',
          action: info.restricted ? 'PUSH:client_restricted' : 'PUSH:client_unrestricted',
          status: info.restricted ? 'ERROR' : 'PUSH',
          latency_ms: 1,
          payload_summary: info.restricted
            ? `Admin khóa thao tác ghi đối với ${targetCid || 'Client'}`
            : `Admin đã mở lại quyền ghi cho ${targetCid || 'Client'}`,
          packet_type: 'PUSH',
        });
        this.notifyStatusSubscribers();
        return;
      }

      if (evt === 'admin_state_changed') {
        if (typeof parsedObj.online_admins === 'number' && parsedObj.online_admins !== this.onlineAdmins) {
          this.onlineAdmins = parsedObj.online_admins;
          this.notifyStatusSubscribers();
        }
        if (typeof window !== 'undefined') {
          window.dispatchEvent(new CustomEvent('fefo:admin-overview'));
        }
        return;
      }

      if (evt === 'clients_changed') {
        const parsed = parsedObj as {
          action?: string;
          device_name?: string;
          ip_address?: string;
          online_admins?: number;
          connected_clients?: unknown;
        };
        if (typeof parsed.online_admins === 'number') {
          this.onlineAdmins = parsed.online_admins;
        }
        if (Array.isArray(parsed.connected_clients)) {
          this.applyLiveClientsList(parsed.connected_clients);
        }
        if (typeof window !== 'undefined') {
          window.dispatchEvent(new CustomEvent('fefo:admin-overview'));
        }
        const isJoin = parsed.action === 'client_connected';
        const ipLabel = parsed.ip_address ? ` (${parsed.ip_address})` : '';
        this.appendPacketLog({
          direction: 'SERVER->PUSH',
          device: parsed.device_name || 'Client LAN',
          action: isJoin ? 'CLIENT_CONNECTED' : 'CLIENT_DISCONNECTED',
          status: isJoin ? 'OK' : 'ERROR',
          latency_ms: 1,
          payload_summary: isJoin
            ? `Vừa kết nối vào Server${ipLabel}`
            : `Đã ngắt kết nối khỏi Server${ipLabel}`,
          packet_type: 'PUSH',
        });
        this.notifyStatusSubscribers();
        return;
      }

      if (evt === 'network_changed') {
        const parsed = parsedObj as {
          lan_ip?: string;
          wifi_ssid?: string;
        };
        if (typeof parsed.lan_ip === 'string' && parsed.lan_ip.trim()) {
          this.db.system_config.server_ip = parsed.lan_ip.trim();
        }
        if (typeof parsed.wifi_ssid === 'string') {
          this.wifiSsid = parsed.wifi_ssid;
        }
        this.appendPacketLog({
          direction: 'SERVER->PUSH',
          device: 'Network Watcher',
          action: 'NETWORK_CHANGED',
          status: 'PUSH',
          latency_ms: 1,
          payload_summary: `Tự cập nhật IP LAN mới: ${this.db.system_config.server_ip}:${this.db.system_config.server_port}${this.wifiSsid ? ` (Wi-Fi: ${this.wifiSsid})` : ''}`,
          packet_type: 'PUSH',
        });
        this.notifyStatusSubscribers();
        return;
      }

      if (evt === 'inventory_updated' || evt === 'INVENTORY_CHANGED' || evt === 'DATE_CHANGED') {
        const parsed = parsedObj as {
          action?: string;
          data_version?: number;
          source_client_id?: string;
          actor_device?: string;
        };
        const action = parsed.action || 'inventory_updated';
        const dataVersion = typeof parsed.data_version === 'number' ? parsed.data_version : 0;
        const sourceClientId = typeof parsed.source_client_id === 'string' ? parsed.source_client_id : '';
        const actorDevice = typeof parsed.actor_device === 'string' ? parsed.actor_device : '';
        if (sourceClientId && this.activeSseClientId && sourceClientId === this.activeSseClientId) {
          return;
        }
        if (dataVersion > 0 && dataVersion === this.lastSyncedDataVersion) {
          return;
        }
        const actionLabels: Record<string, string> = {
          food_added: 'Vừa thêm thực phẩm mới vào kho',
          food_used: 'Vừa xuất dùng thực phẩm',
          food_updated: 'Vừa cập nhật thông tin thực phẩm',
          food_adjusted: 'Vừa kiểm kê / điều chỉnh tồn kho',
          food_deleted: 'Vừa hủy / xóa thực phẩm khỏi kho',
          catalog_updated: 'Vừa cập nhật danh mục kho',
          recipe_updated: 'Vừa cập nhật công thức món ăn',
          simulation_date: 'Vừa đổi mốc ngày FEFO',
          config_updated: 'Vừa cập nhật cấu hình hệ thống',
          system_reset: 'Vừa khôi phục dữ liệu kho',
        };
        const summary = actionLabels[action] || `Cập nhật kho theo thời gian thực (${action})`;
        this.appendPacketLog({
          direction: 'SERVER->PUSH',
          device: 'TCP Push Stream (:9000)',
          action: `PUSH:${action}`,
          status: 'PUSH',
          latency_ms: 1,
          payload_summary: `${summary}${actorDevice ? ` · ${actorDevice}` : ''}`,
          packet_type: 'PUSH',
        });
        void this.syncFromPythonServer(true, summary, actorDevice || 'Thiết bị khác');
      }
    } catch {
      if (eventName === 'runtime_changed') {
        void this.refreshLiveStatusOnly();
      } else if (eventName === 'clients_changed' || eventName === 'network_changed') {
        void this.syncFromPythonServer(false);
      }
    }
  }

  public connectPythonSse(): void {
    this.attachPythonSse();
  }

  private attachPythonSse(): void {
    try {
      const win = getNativeBridgeWindow();
      const nativeBridgeActive = hasNativeBridge();
      const pathname = typeof window !== 'undefined' ? (window.location?.pathname ?? '/') : '/';
      const appMode = String(win?.__FEFO_APP_MODE ?? '').trim().toLowerCase();
      const isServerRole = isServerAppRole();
      const isAdminRole = !isServerRole && isAdminAppRole();
      const isMobileContext =
        !isServerRole &&
        !isAdminRole &&
        (appMode === 'mobile' ||
          Boolean(win?.AndroidBridge) ||
          pathname.startsWith('/mobile'));
      const ua = typeof navigator !== 'undefined' ? (navigator.userAgent || '').toLowerCase() : '';
      const params =
        typeof window !== 'undefined' ? new URLSearchParams(window.location?.search ?? '') : null;
      const queryDevice = params?.get('device')?.trim() || '';
      const injectedDeviceName = String(win?.__FEFO_DEVICE_NAME ?? '').trim();
      let deviceLabel = queryDevice || injectedDeviceName || 'Desktop Client (PC)';
      let role: 'client' | 'server' | 'admin' = isAdminRole
        ? 'admin'
        : isServerRole
          ? 'server'
          : 'client';
      let prefix = 'web';
      if (isMobileContext) {
        prefix = 'mob';
        const nativeApkDevice = win?.AndroidBridge?.getDeviceLabel?.() ?? '';
        if (this.customDeviceLabel) deviceLabel = this.customDeviceLabel;
        else if (injectedDeviceName) deviceLabel = injectedDeviceName;
        else if (nativeApkDevice && nativeApkDevice.trim()) deviceLabel = nativeApkDevice.trim();
        else if (ua.includes('iphone')) deviceLabel = 'iPhone (Mobile Client)';
        else if (ua.includes('ipad')) deviceLabel = 'iPad (Mobile Client)';
        else if (ua.includes('android')) deviceLabel = 'Android (Mobile Client)';
        else deviceLabel = 'Mobile Client';
      } else if (isAdminRole) {
        prefix = 'adm';
        role = 'admin';
        deviceLabel = injectedDeviceName || 'FEFO-Admin (.EXE)';
      } else if (isServerRole) {
        prefix = 'srv';
        role = 'server';
        deviceLabel = injectedDeviceName || 'Server Console';
      } else if (nativeBridgeActive) {
        prefix = 'dsk';
        deviceLabel = this.customDeviceLabel || queryDevice || injectedDeviceName || 'FEFO-Client (.EXE)';
      }

      let cid = `${prefix}-${Math.random().toString(36).slice(2, 8)}`;
      try {
        if (typeof window !== 'undefined') {
          const storage = isMobileContext ? window.localStorage : window.sessionStorage;
          const key = `fefo_sse_cid_${prefix}_v1`;
          const saved = storage?.getItem(key)?.trim();
          if (saved && saved.startsWith(`${prefix}-`)) {
            cid = saved;
          } else {
            storage?.setItem(key, cid);
          }
        }
      } catch {
        // Ignore storage errors in restricted WebViews
      }
      this.activeSseClientId = cid;
      setActivePythonClientId(cid);

      if (nativeBridgeActive && win) {
        win.__onTcpPush = (eventName: string, payload: unknown) => {
          this.handlePythonPushEvent(eventName, payload);
        };
        this.nativePushRegistered = true;
        const applyHelloBootstrap = (rawRes: unknown) => {
          try {
            const parsed = typeof rawRes === 'string' ? JSON.parse(rawRes) : rawRes;
            const hello = parsed && typeof parsed === 'object' ? (parsed as Record<string, unknown>).hello : null;
            if (!hello || typeof hello !== 'object') return;
            const h = hello as Record<string, unknown>;
            if (typeof h.restricted === 'boolean' && h.restricted) {
              window.dispatchEvent(
                new CustomEvent('fefo:client-restriction', {
                  detail: {
                    restricted: true,
                    reason: String(h.restricted_reason || ''),
                  },
                }),
              );
            }
            if (Array.isArray(h.active_notices) && h.active_notices.length > 0 && role === 'client') {
              const latest = h.active_notices[0] as Record<string, unknown>;
              const targetCid = String(latest?.target_client_id || '').trim();
              if (!targetCid || targetCid === cid) {
                window.dispatchEvent(new CustomEvent('fefo:admin-notice', { detail: latest }));
              }
            }
          } catch {
            // ignore hello parse errors
          }
        };
        if (typeof win.pywebview?.api?.register_tcp_stream === 'function') {
          void Promise.resolve(
            win.pywebview.api.register_tcp_stream(cid, deviceLabel, role),
          )
            .then(applyHelloBootstrap)
            .catch(() => {});
        } else if (typeof win.AndroidBridge?.registerTcpStream === 'function') {
          try {
            const androidHello = win.AndroidBridge.registerTcpStream(cid, deviceLabel, role);
            applyHelloBootstrap(androidHello);
          } catch {
            // ignore
          }
        }
        if ((isServerRole || isAdminRole) && !this.statusPollTimer && typeof window !== 'undefined') {
          setTimeout(() => void this.refreshLiveStatusOnly(), 600);
          this.statusPollTimer = setInterval(() => {
            void this.refreshLiveStatusOnly();
          }, 10000);
        }
        return;
      }

      if (this.sseSource || typeof EventSource === 'undefined') return;
      const sseUrl = `${getPythonApiBase()}/api/events?client_id=${encodeURIComponent(cid)}&device=${encodeURIComponent(deviceLabel)}&role=${role}`;
      const es = new EventSource(sseUrl);
      this.sseSource = es;

      // Instant server disconnect when closing tab
      if (role !== 'server' && typeof window !== 'undefined') {
        const notifyUnload = () => {
          const activeId = this.activeSseClientId;
          if (!activeId) return;
          this.activeSseClientId = null;
          try {
            if (typeof navigator !== 'undefined' && typeof navigator.sendBeacon === 'function') {
              navigator.sendBeacon(
                `${getPythonApiBase()}/api/system/disconnect-client`,
                new Blob([JSON.stringify({ client_id: activeId })], { type: 'application/json' }),
              );
            }
          } catch {
            // ignore
          }
        };
        window.addEventListener('pagehide', notifyUnload, { once: true });
        window.addEventListener('beforeunload', notifyUnload, { once: true });
      }

      for (const evtName of [
        'connected',
        'server_trace',
        'kicked',
        'runtime_changed',
        'clients_changed',
        'network_changed',
        'inventory_updated',
        'INVENTORY_CHANGED',
        'DATE_CHANGED',
      ]) {
        es.addEventListener(evtName, (evt: MessageEvent) => {
          this.handlePythonPushEvent(evtName, String(evt.data || '{}'));
        });
      }

      // On Server Console, keep live client timestamps & network info freshly reconciled every 10s
      if (isServerRole && !this.statusPollTimer && typeof window !== 'undefined') {
        setTimeout(() => void this.refreshLiveStatusOnly(), 800);
        this.statusPollTimer = setInterval(() => {
          void this.refreshLiveStatusOnly();
        }, 10000);
      }
    } catch {
      // Ignore stream initialization errors in unsupported environments
    }
  }

  private loadDbFromStorage(): HouseholdDatabaseState | null {
    if (!this.persistToStorage) return null;
    const storage = safeGetStorage();
    if (!storage) return null;
    try {
      const raw = storage.getItem(this.dbStorageKey);
      if (!raw) return null;
      const parsed = JSON.parse(raw) as HouseholdDatabaseState;
      if (!parsed || !Array.isArray(parsed.food_items) || !parsed.system_config) {
        return null;
      }
      return parsed;
    } catch {
      return null;
    }
  }

  private loadRuntimeFromStorage(): PersistedRuntimePayload | null {
    if (!this.persistToStorage) return null;
    const storage = safeGetStorage();
    if (!storage) return null;
    try {
      const raw = storage.getItem(this.runtimeStorageKey);
      if (!raw) return null;
      const parsed = JSON.parse(raw) as PersistedRuntimePayload;
      if (!parsed || !parsed.runtime) return null;
      return parsed;
    } catch {
      return null;
    }
  }

  private persistState(): void {
    if (!this.persistToStorage) return;
    const storage = safeGetStorage();
    if (!storage) return;
    try {
      storage.setItem(this.dbStorageKey, JSON.stringify(this.db));
      const rtPayload: PersistedRuntimePayload = {
        runtime: this.runtime,
        connected_clients: this.connectedClients,
        packet_logs: this.packetLogs,
      };
      storage.setItem(this.runtimeStorageKey, JSON.stringify(rtPayload));
    } catch {
      // Ignore storage quota errors in prototype mode
    }
  }

  private attachBroadcastChannel(): void {
    if (this.broadcastChannel) return;
    this.broadcastChannel = new BroadcastChannel(BROADCAST_CHANNEL_NAME);
    this.broadcastChannel.onmessage = (event: MessageEvent<WireRpcEnvelope | { kind: string }>) => {
      const data = event.data;
      if (!data || typeof data !== 'object') return;
      if (data.kind === 'RPC_REQUEST') {
        const env = data as WireRpcEnvelope;
        void this.handleClientAction(env.action, env.payload, {
          client_id: env.client_id,
          device_name: env.device_name,
        }).then((response) => {
          const reply: WireRpcReply = {
            kind: 'RPC_RESPONSE',
            request_id: env.request_id,
            action: env.action,
            response,
          };
          this.broadcastChannel?.postMessage(reply);
        });
      }
    };
  }

  public dispose(): void {
    if (this.statusPollTimer) {
      clearInterval(this.statusPollTimer);
      this.statusPollTimer = null;
    }
    if (this.sseSource) {
      this.sseSource.close();
      this.sseSource = null;
    }
    if (this.broadcastChannel) {
      this.broadcastChannel.close();
      this.broadcastChannel = null;
    }
    this.statusListeners.clear();
    this.pushListeners.clear();
  }

  public subscribeStatus(listener: (snapshot: ServerStatusSnapshot) => void): () => void {
    this.statusListeners.add(listener);
    return () => {
      this.statusListeners.delete(listener);
    };
  }

  public subscribePush(listener: (event: ServerPushEvent) => void): () => void {
    this.pushListeners.add(listener);
    return () => {
      this.pushListeners.delete(listener);
    };
  }

  private notifyStatusSubscribers(): void {
    const snap = this.getStatusSnapshot();
    for (const listener of this.statusListeners) {
      listener(snap);
    }
  }

  private emitPushEvent(event: ServerPushEvent): void {
    for (const listener of this.pushListeners) {
      listener(event);
    }
    if (this.broadcastChannel) {
      const msg: WirePushMessage = { kind: 'SERVER_PUSH', event };
      this.broadcastChannel.postMessage(msg);
    }
  }

  private nowFormatted(): string {
    return formatIsoTimestampInTimezone(new Date(), this.db.system_config.timezone);
  }

  private appendPacketLog(entry: Omit<PacketLogEntry, 'id' | 'timestamp'>): void {
    const logEntry: PacketLogEntry = {
      id: `pkt-${Date.now()}-${this.seqCounter++}`,
      timestamp: this.nowFormatted(),
      ...entry,
    };
    this.packetLogs = [logEntry, ...this.packetLogs].slice(0, MAX_PACKET_LOGS);
  }

  public clearPacketLogs(): void {
    this.packetLogs = [];
    this.persistState();
    this.notifyStatusSubscribers();
  }

  public getStatusSnapshot(): ServerStatusSnapshot {
    return {
      runtime: { ...this.runtime },
      system_config: { ...this.db.system_config },
      effective_date: resolveEffectiveDate(this.db.system_config),
      server_version: this.pythonLiveEnabled ? '1.0.0-python-sqlite' : SERVER_VERSION,
      wifi_ssid: this.wifiSsid || undefined,
      kicked_message: this.kickedByServerMessage,
      online_admins: this.onlineAdmins,
      connected_clients: this.connectedClients.map((c) => ({ ...c })),
      packet_logs: this.packetLogs.map((l) => ({ ...l })),
      alerts_summary: calculateAlertsSummary(this.db),
    };
  }

  /** @deprecated (test-only) Do not call from production client code; use protocol RPC actions instead. */
  public getDatabaseSnapshot(): HouseholdDatabaseState {
    return structuredClone(this.db);
  }

  public getCatalogsBundle(): CatalogBundle {
    return {
      categories: this.db.categories.map((c) => ({ ...c })),
      units: this.db.units.map((u) => ({ ...u })),
      storage_locations: this.db.storage_locations.map((l) => ({ ...l })),
      recipes: this.db.recipes.map((r) => ({
        ...r,
        ingredients: r.ingredients.map((i) => ({ ...i })),
        steps: [...r.steps],
      })),
    };
  }

  public getAiScanPresets(): AiScanPreset[] {
    return listAiScanPresets(resolveEffectiveDate(this.db.system_config));
  }

  // Runtime Server Simulation Controls
  public setServerRunning(running: boolean): void {
    this.runtime.server_running = running;
    if (this.pythonLiveEnabled) {
      void pythonApiRequest('POST', '/api/system/runtime-control', { server_running: running });
    }
    this.appendPacketLog({
      direction: 'SERVER->PUSH',
      device: 'Server Console',
      action: running ? 'SERVER_STARTED' : 'SERVER_STOPPED',
      status: running ? 'OK' : 'ERROR',
      latency_ms: 0,
      payload_summary: running
        ? `Listener lắng nghe tại ${this.db.system_config.server_ip}:${this.db.system_config.server_port}`
        : 'Dịch vụ Server Listener đã tạm dừng — Client không thể thao tác kho',
    });
    this.persistState();
    this.emitPushEvent({
      type: 'SERVER_STATUS_CHANGED',
      timestamp: this.nowFormatted(),
      source_device: 'Server Console',
      summary: running ? 'Desktop Server đã khởi động lại' : 'Desktop Server đã tạm dừng',
    });
    this.notifyStatusSubscribers();
  }

  public setDbHealthy(healthy: boolean): void {
    this.runtime.db_healthy = healthy;
    if (this.pythonLiveEnabled) {
      void pythonApiRequest('POST', '/api/system/runtime-control', { db_healthy: healthy });
    }
    this.appendPacketLog({
      direction: 'SERVER->PUSH',
      device: 'SQLite Engine',
      action: healthy ? 'DB_RECONNECTED' : 'DB_CONNECTION_LOST',
      status: healthy ? 'OK' : 'ERROR',
      latency_ms: 0,
      payload_summary: healthy
        ? 'Kết nối CSDL food_management.db hoạt động bình thường'
        : 'Mất kết nối CSDL SQLite — khóa mọi thao tác đọc/ghi kho trên toàn bộ Client',
    });
    this.persistState();
    this.notifyStatusSubscribers();
  }

  public setSimulatedLatencyMs(ms: number): void {
    const safeMs = Number.isFinite(ms) ? Math.min(5000, Math.max(0, Math.round(ms))) : 0;
    this.runtime.simulated_latency_ms = safeMs;
    this.persistState();
    this.notifyStatusSubscribers();
  }

  public setForceNextError(mode: FaultInjectionMode, sticky = false): void {
    this.runtime.force_next_error = mode;
    this.stickyFault = sticky;
    if (this.pythonLiveEnabled) {
      void pythonApiRequest('POST', '/api/system/runtime-control', { force_next_error: mode });
    }
    this.persistState();
    this.notifyStatusSubscribers();
  }

  public setMinimizedToTray(minimized: boolean): void {
    this.runtime.minimized_to_tray = minimized;
    this.persistState();
    this.notifyStatusSubscribers();
  }

  public disconnectClient(clientId: string): void {
    if (this.pythonLiveEnabled) {
      void pythonApiRequest('POST', '/api/system/disconnect-client', { client_id: clientId }).then(() =>
        this.syncFromPythonServer(false),
      );
      return;
    }
    const target = this.connectedClients.find((c) => c.client_id === clientId);
    if (!target) return;
    target.status = 'Disconnected';
    target.last_seen_at = this.nowFormatted();
    this.appendPacketLog({
      direction: 'SERVER->PUSH',
      device: target.device_name,
      action: 'CLIENT_DISCONNECTED',
      status: 'PUSH',
      latency_ms: 0,
      payload_summary: `Quản trị viên đã ngắt kết nối phiên ${target.device_name} (${target.ip_address})`,
    });
    this.persistState();
    this.emitPushEvent({
      type: 'CLIENT_DISCONNECTED',
      timestamp: this.nowFormatted(),
      source_device: 'Desktop Server',
      summary: `Phiên ${target.device_name} đã bị ngắt kết nối từ Desktop Server`,
      target_client_id: clientId,
    });
    this.notifyStatusSubscribers();
  }

  public async createDatabaseSnapshot(): Promise<{ ok: boolean; backup_path?: string; error?: string }> {
    if (this.pythonLiveEnabled) {
      const res = await pythonApiRequest<{ ok?: boolean; backup_path?: string; error?: string }>(
        'POST',
        '/api/system/snapshot',
        {},
      );
      if (!res.ok) {
        return { ok: false, error: res.error || 'Không thể tạo bản sao lưu SQLite.' };
      }
      const backupPath = String(res.data?.backup_path ?? 'database/seed_backup.db');
      this.appendPacketLog({
        direction: 'SERVER->PUSH',
        device: 'Desktop Server',
        action: 'CREATE_SNAPSHOT',
        status: 'OK',
        latency_ms: res.latency_ms,
        payload_summary: `Đã tạo bản sao lưu SQLite Online Backup: ${backupPath}`,
      });
      this.notifyStatusSubscribers();
      return { ok: true, backup_path: backupPath };
    }
    this.persistState();
    return { ok: true, backup_path: 'localStorage snapshot' };
  }

  public async resetDatabaseToSeedAsync(): Promise<boolean> {
    if (this.pythonLiveEnabled) {
      const res = await pythonApiRequest('POST', '/api/system/reset', { force_from_seed: true });
      if (!res.ok) return false;
      await this.syncFromPythonServer(true, 'Đã khôi phục CSDL SQLite mẫu 1 chạm (Quick Reset)');
      return true;
    }
    this.resetDatabaseToSeed();
    return true;
  }

  public resetDatabaseToSeed(): void {
    if (this.pythonLiveEnabled) {
      void pythonApiRequest('POST', '/api/system/reset', { force_from_seed: true }).then(() =>
        this.syncFromPythonServer(true, 'Đã khôi phục CSDL SQLite mẫu 1 chạm (Quick Reset)'),
      );
      return;
    }
    this.db = createInitialDatabaseState();
    const initialRt = createInitialRuntimeState();
    this.runtime = initialRt.runtime;
    this.connectedClients = initialRt.connected_clients;
    this.packetLogs = initialRt.packet_logs;
    this.stickyFault = false;
    this.persistState();
    this.emitPushEvent({
      type: 'INVENTORY_CHANGED',
      timestamp: this.nowFormatted(),
      source_device: 'Desktop Server',
      summary: 'Khôi phục dữ liệu mẫu SQL ban đầu',
    });
    this.notifyStatusSubscribers();
  }

  public async executeDesktopAction<A extends ProtocolAction>(
    action: A,
    payload: ProtocolRequestMap[A]['req'],
  ): Promise<ServerResponse<ProtocolRequestMap[A]['res']>> {
    const isServerRoute = isServerAppRole();
    const queryDevice =
      typeof window !== 'undefined'
        ? new URLSearchParams(window.location?.search ?? '').get('device')?.trim() || ''
        : '';
    const injectedDeviceName = String(getNativeBridgeWindow()?.__FEFO_DEVICE_NAME ?? '').trim();
    const deviceLabel = this.pythonLiveEnabled
      ? isServerRoute
        ? injectedDeviceName || 'Server Console'
        : queryDevice || injectedDeviceName || (hasNativeBridge() ? 'FEFO-Client (.EXE)' : 'Desktop Client (PC)')
      : 'Desktop Server';
    return this.dispatchInternal(action, payload, {
      source: 'desktop',
      client_id: isServerRoute ? 'server-console' : 'web-client-pc',
      device_name: deviceLabel,
    });
  }

  public async handleClientAction<A extends ProtocolAction>(
    action: A,
    payload: ProtocolRequestMap[A]['req'],
    meta: { client_id: string; device_name: string } = {
      client_id: 'mobile-client',
      device_name: 'Mobile Client',
    },
  ): Promise<ServerResponse<ProtocolRequestMap[A]['res']>> {
    return this.dispatchInternal(action, payload, {
      source: 'client',
      client_id: meta.client_id,
      device_name: meta.device_name,
    });
  }

  private failResponse<T>(
    error: ProtocolError,
    requestId: string,
    latencyMs: number,
  ): ServerResponse<T> {
    return {
      ok: false,
      error,
      request_id: requestId,
      timestamp: this.nowFormatted(),
      latency_ms: latencyMs,
    };
  }

  private okResponse<T>(data: T, requestId: string, latencyMs: number): ServerResponse<T> {
    return {
      ok: true,
      data,
      request_id: requestId,
      timestamp: this.nowFormatted(),
      latency_ms: latencyMs,
    };
  }

  private async dispatchInternal<A extends ProtocolAction>(
    action: A,
    payload: ProtocolRequestMap[A]['req'],
    caller: { source: 'desktop' | 'client'; client_id: string; device_name: string },
  ): Promise<ServerResponse<ProtocolRequestMap[A]['res']>> {
    const requestId = `req-${Date.now()}-${this.seqCounter++}`;
    const startMs = Date.now();
    const configuredLatency =
      !this.pythonLiveEnabled && caller.source === 'client'
        ? this.runtime.simulated_latency_ms
        : 0;

    if (configuredLatency > 0) {
      await delay(configuredLatency);
    }

    // 0. If this client session was kicked by Server Console, block until explicit reconnect
    if (this.pythonLiveEnabled && this.kickedByServerMessage && action !== 'PING_HANDSHAKE') {
      const elapsed = Date.now() - startMs;
      const err: ProtocolError = {
        code: 'SERVER_STOPPED',
        message: this.kickedByServerMessage,
      };
      return this.failResponse(err, requestId, elapsed);
    }

    // 1. Check Listener state for client calls (including Desktop Client in live TCP :9000 mode)
    const isClientRole =
      caller.source === 'client' ||
      (this.pythonLiveEnabled && caller.client_id !== 'server-console');
    if (isClientRole && !this.runtime.server_running) {
      const elapsed = Date.now() - startMs;
      const err: ProtocolError = {
        code: 'SERVER_STOPPED',
        message: 'Không thể kết nối tới TCP Server. Dịch vụ Server Listener đang tạm dừng từ Server Console.',
      };
      this.appendPacketLog({
        direction: 'CLIENT->SERVER',
        device: caller.device_name,
        action,
        status: 'ERROR',
        latency_ms: elapsed,
        payload_summary: err.message,
      });
      this.notifyStatusSubscribers();
      return this.failResponse(err, requestId, elapsed);
    }

    // 2. Check fault injection for client calls (in live Python mode, real faults are executed on Python TCP server!)
    if (!this.pythonLiveEnabled && caller.source === 'client' && this.runtime.force_next_error !== 'NONE') {
      const fault = this.runtime.force_next_error;
      const faultAppliesToAction = fault !== 'CONFLICT_STALE_STOCK' || action === 'USE_FOOD';
      if (faultAppliesToAction && !this.stickyFault) {
        this.runtime.force_next_error = 'NONE';
      }
      const elapsed = Date.now() - startMs;

      if (fault === 'TIMEOUT') {
        await delay(180);
        const timeoutErr: ProtocolError = {
          code: 'TIMEOUT',
          message: 'Hết thời gian chờ phản hồi từ Desktop Server (Request Timeout). Vui lòng thử lại.',
        };
        this.appendPacketLog({
          direction: 'CLIENT->SERVER',
          device: caller.device_name,
          action,
          status: 'ERROR',
          latency_ms: Date.now() - startMs,
          payload_summary: timeoutErr.message,
        });
        this.persistState();
        this.notifyStatusSubscribers();
        return this.failResponse(timeoutErr, requestId, Date.now() - startMs);
      }

      if (fault === 'NETWORK_DROP') {
        const dropErr: ProtocolError = {
          code: 'NETWORK_DROP',
          message: 'Mất kết nối mạng LAN tới Desktop Server giữa chừng.',
        };
        this.appendPacketLog({
          direction: 'CLIENT->SERVER',
          device: caller.device_name,
          action,
          status: 'ERROR',
          latency_ms: elapsed,
          payload_summary: dropErr.message,
        });
        this.persistState();
        this.notifyStatusSubscribers();
        return this.failResponse(dropErr, requestId, elapsed);
      }

      if (fault === 'DB_ERROR') {
        const dbErr: ProtocolError = {
          code: 'DB_ERROR',
          message: 'Lỗi kết nối CSDL SQLite giả lập trên Desktop Server.',
        };
        this.appendPacketLog({
          direction: 'CLIENT->SERVER',
          device: caller.device_name,
          action,
          status: 'ERROR',
          latency_ms: elapsed,
          payload_summary: dbErr.message,
        });
        this.persistState();
        this.notifyStatusSubscribers();
        return this.failResponse(dbErr, requestId, elapsed);
      }

      if (fault === 'CONFLICT_STALE_STOCK' && action === 'USE_FOOD') {
        const usePayload = payload as ProtocolRequestMap['USE_FOOD']['req'];
        const currentLot = this.db.food_items.find((i) => i.item_id === usePayload.item_id);
        const unitName = currentLot
          ? (this.db.units.find((u) => u.unit_id === currentLot.unit_id)?.unit_name ?? 'đơn vị')
          : 'đơn vị';
        const conflictErr: ProtocolError = {
          code: 'CONFLICT_STALE_STOCK',
          sql_state: '45000',
          message:
            'Xung đột tồn kho: Thiết bị khác vừa xuất dùng lô này trước khi yêu cầu của bạn tới Server.',
          latest_quantity: currentLot?.current_quantity ?? 0,
          unit_name: unitName,
        };
        this.appendPacketLog({
          direction: 'SERVER->CLIENT',
          device: caller.device_name,
          action,
          status: 'ERROR',
          latency_ms: elapsed,
          payload_summary: conflictErr.message,
        });
        this.persistState();
        this.notifyStatusSubscribers();
        return this.failResponse(conflictErr, requestId, elapsed);
      }
    }

    // 3. Check DB Health (allow config changes on desktop even when DB down so user can recover)
    const dbExemptActions: ProtocolAction[] = ['UPDATE_SYSTEM_CONFIG'];
    if (!this.runtime.db_healthy && !(caller.source === 'desktop' && dbExemptActions.includes(action))) {
      const elapsed = Date.now() - startMs;
      const err: ProtocolError = {
        code: 'DB_ERROR',
        message: 'Không thể truy vấn CSDL SQLite (food_management) giả lập. Kiểm tra kết nối DB trên Server.',
      };
      this.appendPacketLog({
        direction: 'CLIENT->SERVER',
        device: caller.device_name,
        action,
        status: 'ERROR',
        latency_ms: elapsed,
        payload_summary: err.message,
      });
      this.notifyStatusSubscribers();
      return this.failResponse(err, requestId, elapsed);
    }

    // Update client last_seen if tracked
    if (caller.source === 'client' && action !== 'PING_HANDSHAKE') {
      const session = this.connectedClients.find((c) => c.client_id === caller.client_id);
      if (session && session.status === 'Connected') {
        session.last_seen_at = this.nowFormatted();
      }
    }

    // 4. Forward write mutations (and explicit fault-probed reads / reconnects) to live Python TCP Server
    if (
      this.pythonLiveEnabled ||
      (action === 'PING_HANDSHAKE' && (isLivePythonServerOrigin() || hasNativeBridge()))
    ) {
      if (action === 'PING_HANDSHAKE') {
        const hp = payload as ProtocolRequestMap['PING_HANDSHAKE']['req'];
        const reconnected = await this.reconnectToPythonServer(hp?.device_name);
        if (!reconnected) {
          const elapsed = Math.max(1, Date.now() - startMs);
          return this.failResponse(
            {
              code: 'SERVER_STOPPED',
              message: this.runtime.server_running
                ? 'Không thể kết nối tới Python TCP Server (:9000).'
                : 'Server Listener đang tạm dừng từ Server Console. Vui lòng bật lại Server.',
            },
            requestId,
            elapsed,
          );
        }
        this.pythonLiveEnabled = true;
      }

      if (action === 'SCAN_FOOD_IMAGE') {
        const sp = payload as ProtocolRequestMap['SCAN_FOOD_IMAGE']['req'];
        if (sp?.image_base64 && !sp.simulated_blur) {
          const aiRes = await pythonApiRequest<{
            recognized?: boolean;
            confidence?: number;
            source_label?: string;
            raw_ocr_lines?: string[];
            suggested_fields?: ProtocolRequestMap['SCAN_FOOD_IMAGE']['res']['suggested_fields'];
            error_message?: string;
          }>('POST', '/api/ai/scan', {
            image_base64: sp.image_base64,
            mime_type: sp.image_mime_type || 'image/jpeg',
            file_name: sp.file_name || '',
            system_date: resolveEffectiveDate(this.db.system_config),
            actor_device: caller.device_name,
          });
          const elapsed = Math.max(1, Date.now() - startMs);
          if (!aiRes.ok || !aiRes.data || !aiRes.data.recognized || !aiRes.data.suggested_fields) {
            const errMsg =
              aiRes.data?.error_message ||
              aiRes.error ||
              'Không thể nhận diện hình ảnh. Vui lòng chụp rõ hơn hoặc nhập tay.';
            return this.failResponse(
              { code: 'AI_UNREADABLE', message: errMsg },
              requestId,
              elapsed,
            );
          }
          const resultData: ProtocolRequestMap['SCAN_FOOD_IMAGE']['res'] = {
            recognized: true,
            confidence: Number(aiRes.data.confidence ?? 0.85),
            source_label: String(aiRes.data.source_label || 'Gemini Vision'),
            raw_ocr_lines: Array.isArray(aiRes.data.raw_ocr_lines) ? aiRes.data.raw_ocr_lines : [],
            suggested_fields: aiRes.data.suggested_fields,
          };
          return this.okResponse(resultData as ProtocolRequestMap[A]['res'], requestId, elapsed);
        }
      }

      if (
        !this.isPythonBackedMutation(action) &&
        caller.client_id !== 'server-console' &&
        this.runtime.force_next_error !== 'NONE' &&
        this.runtime.force_next_error !== 'CONFLICT_STALE_STOCK' &&
        (action === 'GET_ALERTS' || action === 'GET_FEFO_LIST' || action === 'SEARCH_FOOD_ITEMS')
      ) {
        const probeRes = await pythonApiRequest('GET', '/api/fefo', undefined, {
          'X-Explicit-Action': '1',
        });
        if (!probeRes.ok) {
          const elapsed = Math.max(1, Date.now() - startMs);
          const probeErr = mapPythonErrorToProtocolError(
            probeRes,
            'NETWORK_DROP',
            'Lỗi kết nối tới Python TCP Server.',
          );
          this.appendPacketLog({
            direction: 'CLIENT->SERVER',
            device: caller.device_name,
            action,
            status: 'ERROR',
            latency_ms: elapsed,
            payload_summary: probeErr.message,
          });
          this.notifyStatusSubscribers();
          return this.failResponse(probeErr, requestId, elapsed);
        }
      }

      const pyErr = await this.forwardMutationToPython(action, payload, caller.device_name);
      if (pyErr) {
        const elapsed = Math.max(1, Date.now() - startMs);
        this.appendPacketLog({
          direction: 'CLIENT->SERVER',
          device: caller.device_name,
          action,
          status: 'ERROR',
          latency_ms: elapsed,
          payload_summary: pyErr.message,
        });
        this.notifyStatusSubscribers();
        return this.failResponse(pyErr, requestId, elapsed);
      }
      if (this.isPythonBackedMutation(action)) {
        await this.syncFromPythonServer(false);
        const syncedResult = this.buildPostPythonResponse(action, payload, caller.device_name);
        const elapsed = Math.max(1, Date.now() - startMs);
        this.appendPacketLog({
          direction: 'CLIENT->SERVER',
          device: caller.device_name,
          action,
          status: 'OK',
          latency_ms: elapsed,
          payload_summary: `[SQLite TCP :9000] ${syncedResult.summary}`,
        });
        for (const push of syncedResult.pushEvents) {
          this.emitPushEvent(push);
        }
        this.notifyStatusSubscribers();
        return this.okResponse(syncedResult.data as ProtocolRequestMap[A]['res'], requestId, elapsed);
      }
    }

    // 5. Execute requested domain action (reads & local simulation fallback)
    const result = this.executeActionSync(action, payload, caller.device_name);
    const elapsed = Math.max(1, Date.now() - startMs);
    const direction: PacketDirection = 'CLIENT->SERVER';

    if (!result.ok) {
      this.appendPacketLog({
        direction,
        device: caller.device_name,
        action,
        status: 'ERROR',
        latency_ms: elapsed,
        payload_summary: result.error.message,
      });
      this.notifyStatusSubscribers();
      return this.failResponse(result.error, requestId, elapsed);
    }

    // In live Python mode, skip logging internal Server Console read refreshes so real Client->Server->DB traffic stands out
    const isInternalServerConsoleRead =
      this.pythonLiveEnabled &&
      caller.client_id === 'server-console' &&
      !result.mutated &&
      action !== 'PING_HANDSHAKE';

    if (!isInternalServerConsoleRead) {
      this.appendPacketLog({
        direction,
        device: caller.device_name,
        action,
        status: 'OK',
        latency_ms: elapsed,
        payload_summary: result.summary,
      });
    }

    if (result.mutated) {
      this.persistState();
      for (const push of result.pushEvents ?? []) {
        this.emitPushEvent(push);
      }
    } else if (action === 'PING_HANDSHAKE') {
      this.persistState();
    }

    this.notifyStatusSubscribers();
    return this.okResponse(result.data, requestId, elapsed);
  }

  private executeActionSync<A extends ProtocolAction>(
    action: A,
    rawPayload: ProtocolRequestMap[A]['req'],
    deviceName: string,
  ):
    | {
        ok: true;
        data: ProtocolRequestMap[A]['res'];
        summary: string;
        mutated: boolean;
        pushEvents?: ServerPushEvent[];
      }
    | { ok: false; error: ProtocolError } {
    const now = this.nowFormatted();
    const push = (type: ServerPushEvent['type'], summary: string): ServerPushEvent => ({
      type,
      timestamp: now,
      source_device: deviceName,
      summary,
    });

    switch (action) {
      case 'PING_HANDSHAKE': {
        const p = rawPayload as ProtocolRequestMap['PING_HANDSHAKE']['req'];
        const cleanIp = p.ip.trim();
        const cfgIp = this.db.system_config.server_ip.trim();
        const isLiveOrigin = isLivePythonServerOrigin();
        const browserHost =
          typeof window !== 'undefined' && window.location?.hostname
            ? window.location.hostname.trim()
            : '';
        const browserPort =
          typeof window !== 'undefined'
            ? Number(window.location?.port) || (window.location?.protocol === 'https:' ? 443 : 80)
            : this.db.system_config.server_port;
        const ipMatches =
          cleanIp === cfgIp ||
          cleanIp === '127.0.0.1' ||
          cleanIp.toLowerCase() === 'localhost' ||
          ((this.pythonLiveEnabled || isLiveOrigin) && browserHost !== '' && cleanIp === browserHost);
        const portNum = Number(p.port);
        const portMatches =
          portNum === this.db.system_config.server_port ||
          (isLiveOrigin && (portNum === browserPort || portNum === 9000));
        if (!ipMatches || !portMatches) {
          return {
            ok: false,
            error: {
              code: 'INVALID_ADDRESS',
              message: `Không tìm thấy Desktop Server tại ${cleanIp}:${p.port} (Server đang lắng nghe tại ${isLiveOrigin && browserHost ? `${browserHost}:${browserPort}` : `${cfgIp}:${this.db.system_config.server_port}`}).`,
            },
          };
        }
        if (p.pairing_pin.trim() !== this.db.system_config.pairing_pin.trim()) {
          return {
            ok: false,
            error: {
              code: 'INVALID_PAIRING_PIN',
              message: 'Mã ghép nối (Pairing PIN) không chính xác.',
              field_errors: { pairing_pin: 'Sai mã ghép nối.' },
            },
          };
        }

        let session = this.connectedClients.find((c) => c.client_id === p.client_id);
        if (!session) {
          session = {
            client_id: p.client_id,
            device_name: p.device_name.trim() || 'Mobile Client',
            ip_address: p.client_ip?.trim() || '192.168.1.35',
            connected_at: now,
            last_seen_at: now,
            status: 'Connected',
          };
          this.connectedClients.unshift(session);
        } else {
          session.device_name = p.device_name.trim() || session.device_name;
          session.last_seen_at = now;
          session.status = 'Connected';
        }

        const data: ProtocolRequestMap['PING_HANDSHAKE']['res'] = {
          server_version: SERVER_VERSION,
          server_ip: this.db.system_config.server_ip,
          server_port: this.db.system_config.server_port,
          effective_date: resolveEffectiveDate(this.db.system_config),
          system_config: { ...this.db.system_config },
          catalogs: this.getCatalogsBundle(),
          alerts_summary: calculateAlertsSummary(this.db),
          client_session: { ...session },
        };
        return {
          ok: true,
          data: data as ProtocolRequestMap[A]['res'],
          summary: `Handshake ACK cho ${session.device_name} (${session.ip_address})`,
          mutated: false,
        };
      }

      case 'GET_FEFO_LIST': {
        const p = rawPayload as ProtocolRequestMap['GET_FEFO_LIST']['req'];
        const data = generateFefoRecommendations(this.db, p);
        return {
          ok: true,
          data: data as ProtocolRequestMap[A]['res'],
          summary: `FEFO trả ${data.items.length} lô (loại ${data.expired_excluded_count} quá hạn)`,
          mutated: false,
        };
      }

      case 'GET_RECIPES': {
        const p = rawPayload as ProtocolRequestMap['GET_RECIPES']['req'];
        const data = suggestRecipesForPantry(this.db, p?.focus_item_id);
        return {
          ok: true,
          data: data as ProtocolRequestMap[A]['res'],
          summary: `Gợi ý ${data.length} công thức món ăn`,
          mutated: false,
        };
      }

      case 'SEARCH_FOOD_ITEMS': {
        const p = rawPayload as ProtocolRequestMap['SEARCH_FOOD_ITEMS']['req'];
        const data = searchFoodItems(this.db, p);
        return {
          ok: true,
          data: data as ProtocolRequestMap[A]['res'],
          summary: `Truy vấn kho: ${data.total_count} lô khớp bộ lọc`,
          mutated: false,
        };
      }

      case 'GET_ITEM_DETAIL': {
        const p = rawPayload as ProtocolRequestMap['GET_ITEM_DETAIL']['req'];
        const outcome = getItemDetail(this.db, p.item_id);
        if (!outcome.ok) return outcome;
        return {
          ok: true,
          data: outcome.data as ProtocolRequestMap[A]['res'],
          summary: `Đọc chi tiết lô #${p.item_id} (${outcome.data.item.food_name})`,
          mutated: false,
        };
      }

      case 'SCAN_FOOD_IMAGE': {
        const p = rawPayload as ProtocolRequestMap['SCAN_FOOD_IMAGE']['req'];
        const effectiveDate = resolveEffectiveDate(this.db.system_config);
        const result = runSimulatedAiScan(p, effectiveDate);
        if (!result.recognized) {
          return {
            ok: false,
            error: {
              code: 'AI_UNREADABLE',
              message: result.error_message ?? 'Không thể nhận diện hình ảnh. Vui lòng nhập tay.',
            },
          };
        }
        return {
          ok: true,
          data: result as ProtocolRequestMap[A]['res'],
          summary: `AI Vision nhận diện "${result.suggested_fields?.food_name}" (${Math.round(result.confidence * 100)}%)`,
          mutated: false,
        };
      }

      case 'CHECK_FOOD_DUPLICATE': {
        const p = rawPayload as ProtocolRequestMap['CHECK_FOOD_DUPLICATE']['req'];
        const data = checkFoodDuplicate(this.db, p);
        return {
          ok: true,
          data: data as ProtocolRequestMap[A]['res'],
          summary: `Kiểm tra trùng mã/tên (${data.has_code_conflict ? 'Trùng mã' : data.has_name_conflict ? 'Trùng tên' : 'Hợp lệ'})`,
          mutated: false,
        };
      }

      case 'CREATE_FOOD_ITEM': {
        const p = rawPayload as ProtocolRequestMap['CREATE_FOOD_ITEM']['req'];
        const outcome = createFoodItem(this.db, { ...p, actor_device: p.actor_device ?? deviceName });
        if (!outcome.ok) return outcome;
        return {
          ok: true,
          data: outcome.data as ProtocolRequestMap[A]['res'],
          summary: `Thêm lô ${outcome.data.item.item_code} · ${outcome.data.food.food_name} (${outcome.data.item.current_quantity} ${outcome.data.item.unit_name})`,
          mutated: true,
          pushEvents: [
            push('INVENTORY_CHANGED', `Đã thêm lô ${outcome.data.food.food_name}`),
            push('ALERTS_UPDATED', 'Cập nhật lại FEFO và Cảnh báo sau khi nhập lô mới'),
          ],
        };
      }

      case 'USE_FOOD': {
        const p = rawPayload as ProtocolRequestMap['USE_FOOD']['req'];
        const outcome = useFood(this.db, { ...p, actor_device: p.actor_device ?? deviceName });
        if (!outcome.ok) return outcome;
        const alerts = calculateAlertsSummary(this.db);
        const data: ProtocolRequestMap['USE_FOOD']['res'] = {
          item: outcome.data.item,
          transaction: outcome.data.transaction,
          alerts_summary: alerts,
        };
        return {
          ok: true,
          data: data as ProtocolRequestMap[A]['res'],
          summary: `sp_use_food: ${outcome.data.item.food_name} -${p.quantity_used} → còn ${outcome.data.item.current_quantity} ${outcome.data.item.unit_name}`,
          mutated: true,
          pushEvents: [
            push(
              'INVENTORY_CHANGED',
              `Đã xuất dùng ${p.quantity_used} ${outcome.data.item.unit_name} ${outcome.data.item.food_name}`,
            ),
            push('ALERTS_UPDATED', 'Cập nhật lại cảnh báo tồn kho & FEFO'),
          ],
        };
      }

      case 'RESTOCK_FOOD': {
        const p = rawPayload as ProtocolRequestMap['RESTOCK_FOOD']['req'];
        const outcome = restockFood(this.db, { ...p, actor_device: p.actor_device ?? deviceName });
        if (!outcome.ok) return outcome;
        const alerts = calculateAlertsSummary(this.db);
        const data: ProtocolRequestMap['RESTOCK_FOOD']['res'] = {
          item: outcome.data.item,
          transaction: outcome.data.transaction,
          alerts_summary: alerts,
        };
        return {
          ok: true,
          data: data as ProtocolRequestMap[A]['res'],
          summary: `Nhập thêm ${outcome.data.item.food_name} +${p.quantity_added} → tồn ${outcome.data.item.current_quantity} ${outcome.data.item.unit_name}`,
          mutated: true,
          pushEvents: [
            push('INVENTORY_CHANGED', `Đã nhập thêm ${outcome.data.item.food_name}`),
            push('ALERTS_UPDATED', 'Cập nhật danh sách cần mua bổ sung'),
          ],
        };
      }

      case 'ADJUST_FOOD': {
        const p = rawPayload as ProtocolRequestMap['ADJUST_FOOD']['req'];
        const outcome = adjustFood(this.db, { ...p, actor_device: p.actor_device ?? deviceName });
        if (!outcome.ok) return outcome;
        const alerts = calculateAlertsSummary(this.db);
        const data: ProtocolRequestMap['ADJUST_FOOD']['res'] = {
          item: outcome.data.item,
          transaction: outcome.data.transaction,
          alerts_summary: alerts,
        };
        return {
          ok: true,
          data: data as ProtocolRequestMap[A]['res'],
          summary: `Kiểm kê ${outcome.data.item.food_name} → ${outcome.data.item.current_quantity} ${outcome.data.item.unit_name}`,
          mutated: true,
          pushEvents: [
            push('INVENTORY_CHANGED', `Đã kiểm kê ${outcome.data.item.food_name}`),
            push('ALERTS_UPDATED', 'Cập nhật lại cảnh báo kho'),
          ],
        };
      }

      case 'MOVE_LOCATION': {
        const p = rawPayload as ProtocolRequestMap['MOVE_LOCATION']['req'];
        const outcome = moveFoodLocation(this.db, { ...p, actor_device: p.actor_device ?? deviceName });
        if (!outcome.ok) return outcome;
        const alerts = calculateAlertsSummary(this.db);
        const data: ProtocolRequestMap['MOVE_LOCATION']['res'] = {
          item: outcome.data.item,
          transaction: outcome.data.transaction,
          alerts_summary: alerts,
        };
        return {
          ok: true,
          data: data as ProtocolRequestMap[A]['res'],
          summary: `Đổi vị trí ${outcome.data.item.food_name} → ${outcome.data.item.location_name}`,
          mutated: true,
          pushEvents: [push('INVENTORY_CHANGED', `Đã chuyển vị trí ${outcome.data.item.food_name}`)],
        };
      }

      case 'UPDATE_FOOD_ITEM': {
        const p = rawPayload as ProtocolRequestMap['UPDATE_FOOD_ITEM']['req'];
        const outcome = updateFoodItem(this.db, p.item_id, {
          ...p.input,
          actor_device: p.input.actor_device ?? deviceName,
        });
        if (!outcome.ok) return outcome;
        const alerts = calculateAlertsSummary(this.db);
        const dummyTx = outcome.data.transaction ?? {
          transaction_id: 0,
          item_id: outcome.data.item.item_id,
          action_type: 'Điều chỉnh' as const,
          change_quantity: 0,
          remaining_quantity: outcome.data.item.current_quantity,
          reason: 'Cập nhật thông tin hồ sơ thực phẩm',
          transaction_date: now,
          actor_device: deviceName,
        };
        const data: ProtocolRequestMap['UPDATE_FOOD_ITEM']['res'] = {
          item: outcome.data.item,
          transaction: dummyTx,
          alerts_summary: alerts,
        };
        return {
          ok: true,
          data: data as ProtocolRequestMap[A]['res'],
          summary: `Cập nhật hồ sơ ${outcome.data.item.food_name} (HSD ${outcome.data.item.expiry_date})`,
          mutated: true,
          pushEvents: [
            push('INVENTORY_CHANGED', `Đã cập nhật thông tin ${outcome.data.item.food_name}`),
            push('ALERTS_UPDATED', 'Tính lại FEFO và Cảnh báo'),
          ],
        };
      }

      case 'CANCEL_FOOD_ITEM': {
        const p = rawPayload as ProtocolRequestMap['CANCEL_FOOD_ITEM']['req'];
        const outcome = cancelFoodItem(this.db, { ...p, actor_device: p.actor_device ?? deviceName });
        if (!outcome.ok) return outcome;
        const alerts = calculateAlertsSummary(this.db);
        const data: ProtocolRequestMap['CANCEL_FOOD_ITEM']['res'] = {
          item: outcome.data.item,
          transaction: outcome.data.transaction,
          alerts_summary: alerts,
        };
        return {
          ok: true,
          data: data as ProtocolRequestMap[A]['res'],
          summary: `Thanh lý (Đã hủy) ${outcome.data.item.food_name} — bảo toàn Audit Log`,
          mutated: true,
          pushEvents: [
            push('INVENTORY_CHANGED', `Đã thanh lý ${outcome.data.item.food_name}`),
            push('ALERTS_UPDATED', 'Cập nhật lại danh sách cảnh báo'),
          ],
        };
      }

      case 'COOK_RECIPE': {
        const p = rawPayload as ProtocolRequestMap['COOK_RECIPE']['req'];
        const outcome = cookRecipe(this.db, { ...p, actor_device: p.actor_device ?? deviceName });
        if (!outcome.ok) return outcome;
        const data: ProtocolRequestMap['COOK_RECIPE']['res'] = outcome.data;
        return {
          ok: true,
          data: data as ProtocolRequestMap[A]['res'],
          summary: `Nấu món ${outcome.data.recipe_name} — trừ kho ${outcome.data.deducted_count} lô nguyên liệu`,
          mutated: true,
          pushEvents: [
            push('INVENTORY_CHANGED', `Đã trừ kho nấu món ${outcome.data.recipe_name}`),
            push('ALERTS_UPDATED', 'Cập nhật lại danh sách cảnh báo'),
          ],
        };
      }

      case 'GET_ALERTS': {
        const data = calculateAlertsSummary(this.db);
        return {
          ok: true,
          data: data as ProtocolRequestMap[A]['res'],
          summary: `Quét cảnh báo: ${data.expired_items.length} hết hạn, ${data.expiring_soon_items.length} cận hạn, ${data.low_stock_items.length} tồn thấp`,
          mutated: false,
        };
      }

      case 'GET_STATS': {
        const p = rawPayload as ProtocolRequestMap['GET_STATS']['req'];
        const data = aggregateAnalytics(this.db, p);
        return {
          ok: true,
          data: data as ProtocolRequestMap[A]['res'],
          summary: `Thống kê ${data.range_days} ngày (${data.start_date} → ${data.end_date})`,
          mutated: false,
        };
      }

      case 'GET_AUDIT_LOGS': {
        const p = rawPayload as ProtocolRequestMap['GET_AUDIT_LOGS']['req'];
        const data = getAuditLogs(this.db, p);
        return {
          ok: true,
          data: data as ProtocolRequestMap[A]['res'],
          summary: `Đọc ${data.transactions.length} dòng nhật ký biến động`,
          mutated: false,
        };
      }

      case 'GET_CATALOGS': {
        const data = this.getCatalogsBundle();
        return {
          ok: true,
          data: data as ProtocolRequestMap[A]['res'],
          summary: `Đồng bộ danh mục (${data.categories.length} loại, ${data.units.length} đơn vị, ${data.storage_locations.length} vị trí, ${data.recipes.length} món)`,
          mutated: false,
        };
      }

      case 'GET_CATALOG_METADATA': {
        const data = getCatalogMetadata(this.db);
        return {
          ok: true,
          data: data as ProtocolRequestMap[A]['res'],
          summary: `Đồng bộ metadata danh mục (${data.foods.length} thực phẩm chuẩn)`,
          mutated: false,
        };
      }

      case 'GET_AI_SCAN_PRESETS': {
        const data = this.getAiScanPresets();
        return {
          ok: true,
          data: data as ProtocolRequestMap[A]['res'],
          summary: `Trả ${data.length} mẫu quét AI Vision`,
          mutated: false,
        };
      }

      case 'SAVE_CATEGORY': {
        const p = rawPayload as ProtocolRequestMap['SAVE_CATEGORY']['req'];
        const outcome = saveCategory(this.db, p);
        if (!outcome.ok) return outcome;
        return {
          ok: true,
          data: outcome.data as ProtocolRequestMap[A]['res'],
          summary: `Lưu loại thực phẩm "${outcome.data.category_name}"`,
          mutated: true,
          pushEvents: [push('CATALOGS_UPDATED', `Cập nhật loại "${outcome.data.category_name}"`)],
        };
      }

      case 'DELETE_CATEGORY': {
        const p = rawPayload as ProtocolRequestMap['DELETE_CATEGORY']['req'];
        const outcome = deleteCategory(this.db, p.category_id);
        if (!outcome.ok) return outcome;
        return {
          ok: true,
          data: outcome.data as ProtocolRequestMap[A]['res'],
          summary: `Xóa loại thực phẩm #${p.category_id}`,
          mutated: true,
          pushEvents: [push('CATALOGS_UPDATED', 'Đã xóa một loại thực phẩm')],
        };
      }

      case 'SAVE_UNIT': {
        const p = rawPayload as ProtocolRequestMap['SAVE_UNIT']['req'];
        const outcome = saveUnit(this.db, p);
        if (!outcome.ok) return outcome;
        return {
          ok: true,
          data: outcome.data as ProtocolRequestMap[A]['res'],
          summary: `Lưu đơn vị tính "${outcome.data.unit_name}"`,
          mutated: true,
          pushEvents: [push('CATALOGS_UPDATED', `Cập nhật đơn vị "${outcome.data.unit_name}"`)],
        };
      }

      case 'DELETE_UNIT': {
        const p = rawPayload as ProtocolRequestMap['DELETE_UNIT']['req'];
        const outcome = deleteUnit(this.db, p.unit_id);
        if (!outcome.ok) return outcome;
        return {
          ok: true,
          data: outcome.data as ProtocolRequestMap[A]['res'],
          summary: `Xóa đơn vị tính #${p.unit_id}`,
          mutated: true,
          pushEvents: [push('CATALOGS_UPDATED', 'Đã xóa một đơn vị tính')],
        };
      }

      case 'SAVE_LOCATION': {
        const p = rawPayload as ProtocolRequestMap['SAVE_LOCATION']['req'];
        const outcome = saveLocation(this.db, p);
        if (!outcome.ok) return outcome;
        return {
          ok: true,
          data: outcome.data as ProtocolRequestMap[A]['res'],
          summary: `Lưu vị trí "${outcome.data.area_type} · ${outcome.data.location_name}"`,
          mutated: true,
          pushEvents: [push('CATALOGS_UPDATED', `Cập nhật vị trí "${outcome.data.location_name}"`)],
        };
      }

      case 'DELETE_LOCATION': {
        const p = rawPayload as ProtocolRequestMap['DELETE_LOCATION']['req'];
        const outcome = deleteLocation(this.db, p.location_id);
        if (!outcome.ok) return outcome;
        return {
          ok: true,
          data: outcome.data as ProtocolRequestMap[A]['res'],
          summary: `Xóa vị trí #${p.location_id}`,
          mutated: true,
          pushEvents: [push('CATALOGS_UPDATED', 'Đã xóa một vị trí bảo quản')],
        };
      }

      case 'SAVE_RECIPE': {
        const p = rawPayload as ProtocolRequestMap['SAVE_RECIPE']['req'];
        const outcome = saveRecipe(this.db, p);
        if (!outcome.ok) return outcome;
        return {
          ok: true,
          data: outcome.data as ProtocolRequestMap[A]['res'],
          summary: `Lưu công thức món "${outcome.data.recipe_name}"`,
          mutated: true,
          pushEvents: [push('CATALOGS_UPDATED', `Cập nhật công thức "${outcome.data.recipe_name}"`)],
        };
      }

      case 'DELETE_RECIPE': {
        const p = rawPayload as ProtocolRequestMap['DELETE_RECIPE']['req'];
        const outcome = deleteRecipe(this.db, p.recipe_id);
        if (!outcome.ok) return outcome;
        return {
          ok: true,
          data: outcome.data as ProtocolRequestMap[A]['res'],
          summary: `Xóa công thức #${p.recipe_id}`,
          mutated: true,
          pushEvents: [push('CATALOGS_UPDATED', 'Đã xóa một công thức món ăn')],
        };
      }

      case 'UPDATE_SYSTEM_CONFIG': {
        const p = rawPayload as Partial<SystemConfig>;
        const outcome = updateSystemConfig(this.db, p);
        if (!outcome.ok) return outcome;
        return {
          ok: true,
          data: outcome.data as ProtocolRequestMap[A]['res'],
          summary: `Cập nhật cấu hình hệ thống (ngưỡng ${outcome.data.warning_days_threshold}d, ngày ${resolveEffectiveDate(outcome.data)})`,
          mutated: true,
          pushEvents: [
            push('SETTINGS_UPDATED', 'Đã cập nhật cấu hình ngưỡng cảnh báo & FEFO'),
            push('ALERTS_UPDATED', 'Tính lại cảnh báo theo cấu hình mới'),
          ],
        };
      }

      case 'SHIFT_SIMULATED_DATE': {
        const p = rawPayload as ProtocolRequestMap['SHIFT_SIMULATED_DATE']['req'];
        const outcome = shiftSimulatedDate(this.db, p);
        if (!outcome.ok) return outcome;
        const effDate = resolveEffectiveDate(outcome.data);
        return {
          ok: true,
          data: outcome.data as ProtocolRequestMap[A]['res'],
          summary: `Mô phỏng thời gian → Ngày hệ thống ${effDate}`,
          mutated: true,
          pushEvents: [
            push('SIMULATION_DATE_CHANGED', `Ngày hệ thống chuyển sang ${effDate}`),
            push('ALERTS_UPDATED', `Tính lại FEFO & Cảnh báo theo mốc ${effDate}`),
          ],
        };
      }
    }
  }

  private isPythonBackedMutation(action: ProtocolAction): boolean {
    return (
      action === 'CREATE_FOOD_ITEM' ||
      action === 'UPDATE_FOOD_ITEM' ||
      action === 'USE_FOOD' ||
      action === 'RESTOCK_FOOD' ||
      action === 'ADJUST_FOOD' ||
      action === 'MOVE_LOCATION' ||
      action === 'CANCEL_FOOD_ITEM' ||
      action === 'SHIFT_SIMULATED_DATE' ||
      action === 'COOK_RECIPE' ||
      action === 'SAVE_CATEGORY' ||
      action === 'DELETE_CATEGORY' ||
      action === 'SAVE_UNIT' ||
      action === 'DELETE_UNIT' ||
      action === 'SAVE_LOCATION' ||
      action === 'DELETE_LOCATION' ||
      action === 'SAVE_RECIPE' ||
      action === 'DELETE_RECIPE' ||
      action === 'UPDATE_SYSTEM_CONFIG'
    );
  }

  private tagReasonWithDevice(reason: string, deviceName: string): string {
    const cleanReason = reason.trim();
    const cleanDevice = deviceName.trim() || 'Desktop Server';
    if (cleanReason.startsWith('[')) return cleanReason;
    return `[${cleanDevice}] ${cleanReason}`;
  }

  private async forwardMutationToPython<A extends ProtocolAction>(
    action: A,
    rawPayload: ProtocolRequestMap[A]['req'],
    deviceName: string,
  ): Promise<ProtocolError | null> {
    if (action === 'CREATE_FOOD_ITEM') {
      const p = rawPayload as ProtocolRequestMap['CREATE_FOOD_ITEM']['req'];
      const res = await pythonApiRequest('POST', '/api/food/add', {
        food_id: p.merge_into_food_id ?? undefined,
        food_name: p.food_name,
        category_id: p.category_id,
        location_id: p.location_id,
        unit_id: p.unit_id,
        quantity: p.quantity,
        expiration_date: p.expiry_date,
        import_date: p.import_date,
        min_threshold: p.min_threshold,
        brand: p.brand ?? '',
        description: p.description ?? '',
        notes: p.note ?? '',
        actor_device: p.actor_device ?? deviceName,
      });
      return res.ok ? null : mapPythonErrorToProtocolError(res, 'VALIDATION_ERROR', 'Không thể thêm lô thực phẩm.');
    }

    if (action === 'UPDATE_FOOD_ITEM') {
      const p = rawPayload as ProtocolRequestMap['UPDATE_FOOD_ITEM']['req'];
      const existing = this.db.food_items.find((i) => i.item_id === p.item_id);
      const updRes = await pythonApiRequest('POST', '/api/food/update', {
        item_id: p.item_id,
        food_name: p.input.food_name,
        brand: p.input.brand ?? '',
        location_id: p.input.location_id,
        unit_id: p.input.unit_id,
        import_date: p.input.import_date,
        expiration_date: p.input.expiry_date,
        min_threshold: p.input.min_threshold,
        notes: p.input.note ?? '',
        actor_device: p.input.actor_device ?? deviceName,
      });
      if (!updRes.ok) {
        return mapPythonErrorToProtocolError(updRes, 'VALIDATION_ERROR', 'Không thể cập nhật lô.');
      }
      if (existing && typeof p.input.quantity === 'number' && Math.abs(existing.current_quantity - p.input.quantity) > 1e-6) {
        const actor = p.input.actor_device ?? deviceName;
        const adjRes = await pythonApiRequest('POST', '/api/food/adjust', {
          item_id: p.item_id,
          new_quantity: p.input.quantity,
          reason: this.tagReasonWithDevice('Cập nhật số lượng từ hồ sơ thực phẩm', actor),
          actor_device: actor,
        });
        if (!adjRes.ok) {
          return mapPythonErrorToProtocolError(adjRes, 'VALIDATION_ERROR', 'Không thể điều chỉnh số lượng.');
        }
      }
      return null;
    }

    if (action === 'USE_FOOD') {
      const p = rawPayload as ProtocolRequestMap['USE_FOOD']['req'];
      const actor = p.actor_device ?? deviceName;
      const currentLot = this.db.food_items.find((i) => i.item_id === p.item_id);
      const unitName = currentLot
        ? (this.db.units.find((u) => u.unit_id === currentLot.unit_id)?.unit_name ?? 'đơn vị')
        : 'đơn vị';
      const res = await pythonApiRequest('POST', '/api/food/use', {
        item_id: p.item_id,
        quantity: p.quantity_used,
        reason: this.tagReasonWithDevice(p.reason || 'Xuất dùng thực phẩm', actor),
        actor_device: actor,
      });
      return res.ok
        ? null
        : mapPythonErrorToProtocolError(
            res,
            res.status === 400 ? 'ERR_INSUFFICIENT_STOCK' : 'DB_ERROR',
            'Không thể xuất dùng thực phẩm.',
            res.status === 409
              ? {
                  sql_state: '45000',
                  latest_quantity: currentLot?.current_quantity ?? 0,
                  unit_name: unitName,
                }
              : undefined,
          );
    }

    if (action === 'RESTOCK_FOOD') {
      const p = rawPayload as ProtocolRequestMap['RESTOCK_FOOD']['req'];
      const actor = p.actor_device ?? deviceName;
      const existing = this.db.food_items.find((i) => i.item_id === p.item_id);
      const nextQty = Number(((existing?.current_quantity ?? 0) + Number(p.quantity_added)).toFixed(3));
      const res = await pythonApiRequest('POST', '/api/food/adjust', {
        item_id: p.item_id,
        new_quantity: nextQty,
        reason: this.tagReasonWithDevice(p.reason || `Nhập thêm +${p.quantity_added}`, actor),
        actor_device: actor,
      });
      return res.ok ? null : mapPythonErrorToProtocolError(res, 'VALIDATION_ERROR', 'Không thể nhập thêm kho.');
    }

    if (action === 'ADJUST_FOOD') {
      const p = rawPayload as ProtocolRequestMap['ADJUST_FOOD']['req'];
      const actor = p.actor_device ?? deviceName;
      const res = await pythonApiRequest('POST', '/api/food/adjust', {
        item_id: p.item_id,
        new_quantity: p.new_quantity,
        reason: this.tagReasonWithDevice(p.reason || 'Kiểm kê lại tồn kho', actor),
        actor_device: actor,
      });
      return res.ok ? null : mapPythonErrorToProtocolError(res, 'VALIDATION_ERROR', 'Không thể kiểm kê tồn kho.');
    }

    if (action === 'MOVE_LOCATION') {
      const p = rawPayload as ProtocolRequestMap['MOVE_LOCATION']['req'];
      const res = await pythonApiRequest('POST', '/api/food/update', {
        item_id: p.item_id,
        location_id: p.new_location_id,
      });
      return res.ok ? null : mapPythonErrorToProtocolError(res, 'VALIDATION_ERROR', 'Không thể đổi vị trí bảo quản.');
    }

    if (action === 'CANCEL_FOOD_ITEM') {
      const p = rawPayload as ProtocolRequestMap['CANCEL_FOOD_ITEM']['req'];
      const actor = p.actor_device ?? deviceName;
      const res = await pythonApiRequest('POST', '/api/food/delete', {
        item_id: p.item_id,
        reason: this.tagReasonWithDevice(p.reason || 'Thanh lý / Vứt hủy thực phẩm', actor),
      });
      return res.ok ? null : mapPythonErrorToProtocolError(res, 'VALIDATION_ERROR', 'Không thể hủy lô thực phẩm.');
    }

    if (action === 'SHIFT_SIMULATED_DATE') {
      const p = rawPayload as ProtocolRequestMap['SHIFT_SIMULATED_DATE']['req'];
      const effectiveNow = resolveEffectiveDate(this.db.system_config);
      let targetDate = effectiveNow;
      if (p.reset_to_default) {
        targetDate = '2026-11-15';
      } else if (p.target_date === null) {
        targetDate = getTodayInTimezone(this.db.system_config.timezone);
      } else if (typeof p.target_date === 'string' && p.target_date.trim()) {
        targetDate = p.target_date.trim();
      } else if (typeof p.delta_days === 'number') {
        targetDate = shiftIsoDate(effectiveNow, p.delta_days);
      }
      const res = await pythonApiRequest('POST', '/api/simulation/date', {
        simulation_date: targetDate,
      });
      return res.ok ? null : { code: 'VALIDATION_ERROR', message: res.error || 'Không thể đổi ngày hệ thống.' };
    }

    if (action === 'UPDATE_SYSTEM_CONFIG') {
      const p = rawPayload as Partial<SystemConfig>;
      const tz = p.timezone ?? this.db.system_config.timezone;
      const resolvedSimDate =
        p.use_simulated_date === false ? getTodayInTimezone(tz) : p.simulated_date;
      const res = await pythonApiRequest('POST', '/api/system/config', {
        simulation_date: resolvedSimDate,
        warning_days_threshold: p.warning_days_threshold,
        fefo_high_days: p.fefo_high_days,
        fefo_medium_days: p.fefo_medium_days,
        min_quantity_default: p.min_quantity_default,
        timezone: p.timezone,
        pairing_pin: p.pairing_pin,
      });
      if (!res.ok) {
        return { code: 'VALIDATION_ERROR', message: res.error || 'Không thể lưu cấu hình hệ thống.' };
      }
      return null;
    }

    if (action === 'SAVE_CATEGORY') {
      const p = rawPayload as ProtocolRequestMap['SAVE_CATEGORY']['req'];
      const res = await pythonApiRequest('POST', '/api/catalogs/category/save', {
        category_id: p.category_id,
        category_name: p.category_name,
        description: p.description,
      });
      return res.ok ? null : { code: 'VALIDATION_ERROR', message: res.error || 'Không thể lưu loại thực phẩm.' };
    }

    if (action === 'DELETE_CATEGORY') {
      const p = rawPayload as ProtocolRequestMap['DELETE_CATEGORY']['req'];
      const res = await pythonApiRequest('POST', '/api/catalogs/category/delete', {
        category_id: p.category_id,
      });
      return res.ok ? null : { code: 'CONSTRAINT_IN_USE', message: res.error || 'Không thể xóa loại thực phẩm.' };
    }

    if (action === 'SAVE_UNIT') {
      const p = rawPayload as ProtocolRequestMap['SAVE_UNIT']['req'];
      const res = await pythonApiRequest('POST', '/api/catalogs/unit/save', {
        unit_id: p.unit_id,
        unit_name: p.unit_name,
        description: p.description,
      });
      return res.ok ? null : { code: 'VALIDATION_ERROR', message: res.error || 'Không thể lưu đơn vị tính.' };
    }

    if (action === 'DELETE_UNIT') {
      const p = rawPayload as ProtocolRequestMap['DELETE_UNIT']['req'];
      const res = await pythonApiRequest('POST', '/api/catalogs/unit/delete', {
        unit_id: p.unit_id,
      });
      return res.ok ? null : { code: 'CONSTRAINT_IN_USE', message: res.error || 'Không thể xóa đơn vị tính.' };
    }

    if (action === 'SAVE_LOCATION') {
      const p = rawPayload as ProtocolRequestMap['SAVE_LOCATION']['req'];
      const res = await pythonApiRequest('POST', '/api/catalogs/location/save', {
        location_id: p.location_id,
        area_type: p.area_type,
        location_name: p.location_name,
        description: p.description,
      });
      return res.ok ? null : { code: 'VALIDATION_ERROR', message: res.error || 'Không thể lưu vị trí bảo quản.' };
    }

    if (action === 'DELETE_LOCATION') {
      const p = rawPayload as ProtocolRequestMap['DELETE_LOCATION']['req'];
      const res = await pythonApiRequest('POST', '/api/catalogs/location/delete', {
        location_id: p.location_id,
      });
      return res.ok ? null : { code: 'CONSTRAINT_IN_USE', message: res.error || 'Không thể xóa vị trí bảo quản.' };
    }

    if (action === 'SAVE_RECIPE') {
      const p = rawPayload as ProtocolRequestMap['SAVE_RECIPE']['req'];
      const ingredients = (p.ingredients ?? []).map((i) => i.ingredient_name).filter(Boolean);
      const guide = (p.steps ?? []).filter(Boolean).join('. ');
      const res = await pythonApiRequest('POST', '/api/recipes/save', {
        recipe_id: p.recipe_id,
        recipe_name: p.recipe_name,
        required_ingredients: ingredients,
        cooking_guide: guide,
      });
      return res.ok ? null : { code: 'VALIDATION_ERROR', message: res.error || 'Không thể lưu công thức món ăn.' };
    }

    if (action === 'DELETE_RECIPE') {
      const p = rawPayload as ProtocolRequestMap['DELETE_RECIPE']['req'];
      const res = await pythonApiRequest('POST', '/api/recipes/delete', {
        recipe_id: p.recipe_id,
      });
      return res.ok ? null : { code: 'VALIDATION_ERROR', message: res.error || 'Không thể xóa công thức.' };
    }

    if (action === 'COOK_RECIPE') {
      const p = rawPayload as ProtocolRequestMap['COOK_RECIPE']['req'];
      const simCopy = structuredClone(this.db);
      const preview = cookRecipe(simCopy, { ...p, actor_device: p.actor_device ?? deviceName });
      if (!preview.ok) return preview.error;
      const actor = p.actor_device ?? deviceName;
      let deducted = 0;
      for (const updated of preview.data.updated_items) {
        const before = this.db.food_items.find((i) => i.item_id === updated.item_id);
        const usedQty = before ? Number((before.current_quantity - updated.current_quantity).toFixed(3)) : 0;
        if (usedQty <= 0) continue;
        const res = await pythonApiRequest('POST', '/api/food/use', {
          item_id: updated.item_id,
          quantity: usedQty,
          reason: this.tagReasonWithDevice(`Nấu món: ${preview.data.recipe_name}`, actor),
          actor_device: actor,
        });
        if (!res.ok) {
          return mapPythonErrorToProtocolError(res, 'ERR_INSUFFICIENT_STOCK', 'Không đủ nguyên liệu để nấu món.');
        }
        deducted += 1;
      }
      this.lastCookRecipeSummary = {
        deducted_count: deducted,
        skipped_missing: preview.data.skipped_missing,
      };
      return null;
    }

    return null;
  }

  private buildPostPythonResponse<A extends ProtocolAction>(
    action: A,
    rawPayload: ProtocolRequestMap[A]['req'],
    deviceName: string,
  ): { data: unknown; summary: string; pushEvents: ServerPushEvent[] } {
    const now = this.nowFormatted();
    const alerts = calculateAlertsSummary(this.db);
    const push = (type: ServerPushEvent['type'], summary: string): ServerPushEvent => ({
      type,
      timestamp: now,
      source_device: deviceName,
      summary,
    });
    const latestTx = this.db.inventory_transactions[0] ?? {
      transaction_id: 0,
      item_id: 0,
      action_type: 'Điều chỉnh' as const,
      change_quantity: 0,
      remaining_quantity: 0,
      reason: 'Đã ghi SQLite',
      transaction_date: now,
      actor_device: deviceName,
    };

    if (action === 'SHIFT_SIMULATED_DATE' || action === 'UPDATE_SYSTEM_CONFIG') {
      const effDate = resolveEffectiveDate(this.db.system_config);
      return {
        data: { ...this.db.system_config },
        summary:
          action === 'SHIFT_SIMULATED_DATE'
            ? `Đổi ngày giả lập SQLite → ${effDate}`
            : `Lưu cấu hình hệ thống SQLite (ngưỡng ${this.db.system_config.warning_days_threshold}d)`,
        pushEvents: [
          push(
            action === 'SHIFT_SIMULATED_DATE' ? 'SIMULATION_DATE_CHANGED' : 'SETTINGS_UPDATED',
            action === 'SHIFT_SIMULATED_DATE'
              ? `Ngày hệ thống chuyển sang ${effDate}`
              : 'Đã lưu cấu hình hệ thống vào SQLite',
          ),
          push('ALERTS_UPDATED', `Tính lại FEFO & Cảnh báo theo mốc ${effDate}`),
        ],
      };
    }

    if (action === 'SAVE_CATEGORY') {
      const p = rawPayload as ProtocolRequestMap['SAVE_CATEGORY']['req'];
      const found =
        this.db.categories.find(
          (c) => (p.category_id && c.category_id === p.category_id) || c.category_name === p.category_name,
        ) ?? this.db.categories[this.db.categories.length - 1];
      return {
        data: found,
        summary: `Lưu loại thực phẩm SQLite: ${p.category_name}`,
        pushEvents: [push('CATALOGS_UPDATED', `Cập nhật loại "${p.category_name}"`)],
      };
    }

    if (action === 'DELETE_CATEGORY' || action === 'DELETE_UNIT' || action === 'DELETE_LOCATION' || action === 'DELETE_RECIPE') {
      return {
        data: { deleted: true },
        summary: `Đã xóa danh mục trên SQLite (${action})`,
        pushEvents: [push('CATALOGS_UPDATED', 'Đã cập nhật danh mục trên SQLite')],
      };
    }

    if (action === 'SAVE_UNIT') {
      const p = rawPayload as ProtocolRequestMap['SAVE_UNIT']['req'];
      const found =
        this.db.units.find((u) => (p.unit_id && u.unit_id === p.unit_id) || u.unit_name === p.unit_name) ??
        this.db.units[this.db.units.length - 1];
      return {
        data: found,
        summary: `Lưu đơn vị tính SQLite: ${p.unit_name}`,
        pushEvents: [push('CATALOGS_UPDATED', `Cập nhật đơn vị "${p.unit_name}"`)],
      };
    }

    if (action === 'SAVE_LOCATION') {
      const p = rawPayload as ProtocolRequestMap['SAVE_LOCATION']['req'];
      const found =
        this.db.storage_locations.find(
          (l) => (p.location_id && l.location_id === p.location_id) || l.location_name === p.location_name,
        ) ?? this.db.storage_locations[this.db.storage_locations.length - 1];
      return {
        data: found,
        summary: `Lưu vị trí bảo quản SQLite: ${p.location_name}`,
        pushEvents: [push('CATALOGS_UPDATED', `Cập nhật vị trí "${p.location_name}"`)],
      };
    }

    if (action === 'SAVE_RECIPE') {
      const p = rawPayload as ProtocolRequestMap['SAVE_RECIPE']['req'];
      const found =
        this.db.recipes.find(
          (r) => (p.recipe_id && r.recipe_id === p.recipe_id) || r.recipe_name === p.recipe_name,
        ) ?? this.db.recipes[this.db.recipes.length - 1];
      return {
        data: found,
        summary: `Lưu công thức SQLite: ${p.recipe_name}`,
        pushEvents: [push('CATALOGS_UPDATED', `Cập nhật công thức "${p.recipe_name}"`)],
      };
    }

    if (action === 'CREATE_FOOD_ITEM') {
      const newestItem = [...this.db.food_items].sort((a, b) => b.item_id - a.item_id)[0];
      const detail = newestItem ? getItemDetail(this.db, newestItem.item_id) : null;
      const food = this.db.foods.find((f) => f.food_id === newestItem?.food_id) ?? this.db.foods[0];
      return {
        data: {
          food,
          item: detail && detail.ok ? detail.data.item : searchFoodItems(this.db, {}).items[0],
          transaction: latestTx,
          merged_into_existing_food: false,
        },
        summary: `Nhập mới vào SQLite: ${food?.food_name ?? 'Thực phẩm'}`,
        pushEvents: [push('INVENTORY_CHANGED', 'Đã thêm lô thực phẩm mới vào SQLite')],
      };
    }

    if (action === 'COOK_RECIPE') {
      const p = rawPayload as ProtocolRequestMap['COOK_RECIPE']['req'];
      const recipe = this.db.recipes.find((r) => r.recipe_id === p.recipe_id);
      const summary = this.lastCookRecipeSummary ?? { deducted_count: 1, skipped_missing: 0 };
      this.lastCookRecipeSummary = null;
      return {
        data: {
          recipe_name: recipe?.recipe_name ?? `Món #${p.recipe_id}`,
          updated_items: [],
          deducted_count: summary.deducted_count,
          skipped_missing: summary.skipped_missing,
        },
        summary: `Đã trừ kho ${summary.deducted_count} nguyên liệu nấu món ${recipe?.recipe_name ?? ''}`,
        pushEvents: [push('INVENTORY_CHANGED', 'Đã trừ kho nguyên liệu nấu ăn')],
      };
    }

    const itemId =
      typeof rawPayload === 'object' && rawPayload !== null && 'item_id' in rawPayload
        ? Number((rawPayload as { item_id: unknown }).item_id)
        : 0;
    const detail = itemId ? getItemDetail(this.db, itemId) : null;
    const itemView = detail && detail.ok ? detail.data.item : searchFoodItems(this.db, {}).items[0];
    return {
      data: {
        item: itemView,
        transaction: latestTx,
        alerts_summary: alerts,
      },
      summary: `Cập nhật SQLite thành công (${action})`,
      pushEvents: [
        push('INVENTORY_CHANGED', `Đã đồng bộ ${action} trên SQLite`),
        push('ALERTS_UPDATED', 'Cập nhật lại FEFO & Cảnh báo'),
      ],
    };
  }
}

let sharedDesktopServerNode: SimulatedServerNode | null = null;

export function getSharedDesktopServerNode(): SimulatedServerNode {
  if (!sharedDesktopServerNode) {
    sharedDesktopServerNode = new SimulatedServerNode({
      persistToStorage: true,
      enableBroadcastChannel: true,
    });
  }
  return sharedDesktopServerNode;
}
