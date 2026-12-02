import { useEffect, useRef, useState } from 'react';
import {
  Activity,
  AlertOctagon,
  AlertTriangle,
  ArrowUpRight,
  Bell,
  Check,
  ChefHat,
  Copy,
  Database,
  Flame,
  Package,
  Play,
  QrCode,
  Radio,
  Smartphone,
  Sparkles,
  Square,
  Terminal,
  Trash2,
  UserX,
  Utensils,
  WifiOff,
} from 'lucide-react';
import type {
  AlertsSummary,
  AnalyticsSnapshot,
  FaultInjectionMode,
  FefoListResult,
  FoodLotView,
  GetStatsPayload,
  ServerStatusSnapshot,
} from '@food-mgmt/shared-sim';
import type { AppRoleMode } from '../domain/app-role-mode';
import type { DesktopScreenId } from '../state/useDesktopServer';
import {
  formatDaysRemainingLabel,
  formatQuantity,
  getPriorityBadgeClass,
} from '../domain/pantry-formatters';
import { AnalyticsCharts } from '../components/AnalyticsCharts';
import { BrandLogo } from '../components/BrandLogo';
import { PairingQrCode } from '../components/PairingQrCode';

interface DashboardServerScreenProps {
  roleMode?: AppRoleMode;
  status: ServerStatusSnapshot;
  stats: AnalyticsSnapshot | null;
  statsQuery: GetStatsPayload;
  fefo: FefoListResult | null;
  alerts: AlertsSummary;
  allLots: FoodLotView[];
  isLoading: boolean;
  qrModalOpen: boolean;
  onToggleQrModal: () => void;
  onChangeStatsQuery: (next: GetStatsPayload) => void;
  onNavigate: (screen: DesktopScreenId) => void;
  onNavigateAlerts: (tab: 'expiry' | 'stock') => void;
  onOpenAddFood: () => void;
  onOpenUseFood: (lot: FoodLotView) => void;
  onOpenDrawer: (itemId: number) => void;
  onToggleServerRunning: () => void;
  onToggleDbHealthy: () => void;
  onSetFaultMode: (mode: FaultInjectionMode) => void;
  onClearPacketLogs: () => void;
  onKickClient: (clientId: string) => void;
  onSimulatePing: () => void;
  onSimulateUse: () => void;
}

export function DashboardServerScreen({
  roleMode = 'combined-test',
  status,
  stats,
  statsQuery,
  fefo,
  alerts,
  allLots,
  isLoading,
  qrModalOpen,
  onToggleQrModal,
  onChangeStatsQuery,
  onNavigate,
  onNavigateAlerts,
  onOpenAddFood,
  onOpenUseFood,
  onOpenDrawer,
  onToggleServerRunning,
  onToggleDbHealthy,
  onSetFaultMode,
  onClearPacketLogs,
  onKickClient,
  onSimulatePing,
  onSimulateUse,
}: DashboardServerScreenProps) {
  const [customStart, setCustomStart] = useState(
    stats?.start_date ?? status.effective_date,
  );
  const [customEnd, setCustomEnd] = useState(status.effective_date);
  const [traceFilter, setTraceFilter] = useState<'all' | 'db' | 'network'>('all');
  const [copiedWireshark, setCopiedWireshark] = useState(false);
  const prevEffectiveDateRef = useRef(status.effective_date);

  useEffect(() => {
    const effectiveChanged = prevEffectiveDateRef.current !== status.effective_date;
    prevEffectiveDateRef.current = status.effective_date;

    if (effectiveChanged || statsQuery.range_days !== 'custom') {
      setCustomStart(stats?.start_date ?? status.effective_date);
      setCustomEnd(status.effective_date);
    }
  }, [status.effective_date, stats?.start_date, statsQuery.range_days]);

  const isWebClient = roleMode === 'web-client';
  const isServerConsole = roleMode === 'server-console';
  const serverRunning = status.runtime.server_running;
  const dbHealthy = status.runtime.db_healthy;
  const activeClients = status.connected_clients.filter((c) => c.status === 'Connected');
  const urgentFefoTop = (fefo?.items ?? []).slice(0, 5);
  const lotsById = new Map(allLots.map((l) => [l.item_id, l]));

  const classifyPacket = (pkt: ServerStatusSnapshot['packet_logs'][number]): {
    kind: 'db' | 'sse' | 'conn' | 'err' | 'read';
    pktBadge: 'REQ' | 'RES' | 'PUSH' | 'PING' | 'PONG' | 'ERR';
    isDbWrite: boolean;
    badgeClass: string;
    rowClass: string;
  } => {
    const act = pkt.action || '';
    const rawType = String(pkt.packet_type || '').toUpperCase();
    const isErr = pkt.status === 'ERROR' || rawType === 'ERR' || act.startsWith('FAULT:') || act === 'CLIENT_KICKED';
    const isDbWrite =
      act.startsWith('POST /api/food/') ||
      act.startsWith('POST /api/catalogs/') ||
      act.startsWith('POST /api/recipes/') ||
      act === 'ADD_FOOD' ||
      act === 'UPDATE_FOOD' ||
      act === 'USE_FOOD' ||
      act === 'ADJUST_FOOD' ||
      act === 'DELETE_FOOD' ||
      act === 'SET_SIMULATION_DATE' ||
      act === 'SAVE_CONFIG' ||
      act === 'RESET_DEMO' ||
      act === 'CREATE_SNAPSHOT' ||
      act === 'POST /api/simulation/date' ||
      act === 'POST /api/system/config' ||
      act === 'POST /api/system/reset' ||
      act === 'POST /api/system/snapshot' ||
      act === 'CREATE_FOOD_ITEM' ||
      act === 'UPDATE_FOOD_ITEM' ||
      act === 'RESTOCK_FOOD' ||
      act === 'MOVE_LOCATION' ||
      act === 'CANCEL_FOOD_ITEM' ||
      act === 'COOK_RECIPE' ||
      act === 'SHIFT_SIMULATED_DATE' ||
      act === 'UPDATE_SYSTEM_CONFIG' ||
      act.startsWith('SAVE_') ||
      act.startsWith('DELETE_');

    const resolvedBadge: 'REQ' | 'RES' | 'PUSH' | 'PING' | 'PONG' | 'ERR' = isErr
      ? 'ERR'
      : rawType === 'REQ' || rawType === 'RES' || rawType === 'PUSH' || rawType === 'PING' || rawType === 'PONG'
        ? rawType
        : pkt.status === 'PUSH' || pkt.direction === 'SERVER->PUSH' || act.startsWith('PUSH:') || act.startsWith('SSE:')
          ? 'PUSH'
          : act.includes('PING')
            ? 'PING'
            : pkt.direction === 'SERVER->CLIENT'
              ? 'RES'
              : 'REQ';

    if (isErr) {
      return { kind: 'err', pktBadge: 'ERR', isDbWrite, badgeClass: 'is-err', rowClass: 'packet-line-err' };
    }
    if (isDbWrite) {
      return { kind: 'db', pktBadge: resolvedBadge, isDbWrite: true, badgeClass: 'is-db', rowClass: 'packet-line-db' };
    }
    if (resolvedBadge === 'PUSH') {
      return { kind: 'sse', pktBadge: 'PUSH', isDbWrite: false, badgeClass: 'is-push', rowClass: 'packet-line-sse' };
    }
    if (
      resolvedBadge === 'PING' ||
      resolvedBadge === 'PONG' ||
      act === 'HELLO' ||
      act === 'REGISTER' ||
      act === 'CLIENT_CONNECTED' ||
      act === 'CLIENT_DISCONNECTED' ||
      act === 'PYTHON_BRIDGE_CONNECTED' ||
      act === 'NETWORK_CHANGED' ||
      act === 'PING_HANDSHAKE' ||
      act === 'DISCONNECT_CLIENT'
    ) {
      return { kind: 'conn', pktBadge: resolvedBadge, isDbWrite: false, badgeClass: 'is-conn', rowClass: 'packet-line-conn' };
    }
    return { kind: 'read', pktBadge: resolvedBadge, isDbWrite: false, badgeClass: 'is-ok', rowClass: '' };
  };

  const dbWriteCount = status.packet_logs.filter((p) => classifyPacket(p).kind === 'db').length;
  const networkPushErrCount = status.packet_logs.filter((p) => {
    const k = classifyPacket(p).kind;
    return k === 'conn' || k === 'sse' || k === 'err';
  }).length;
  const filteredPacketLogs = status.packet_logs.filter((pkt) => {
    const info = classifyPacket(pkt);
    if (traceFilter === 'db') return info.kind === 'db';
    if (traceFilter === 'network') return info.kind === 'conn' || info.kind === 'sse' || info.kind === 'err';
    return true;
  });

  const serverPort = status.system_config.server_port || 9000;
  const wiresharkFilter = `tcp.port == ${serverPort}`;

  const handleCopyWireshark = () => {
    const done = () => {
      setCopiedWireshark(true);
      window.setTimeout(() => setCopiedWireshark(false), 1800);
    };
    if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
      void navigator.clipboard.writeText(wiresharkFilter).then(done).catch(done);
    } else if (typeof window !== 'undefined') {
      window.prompt('Copy bộ lọc Wireshark:', wiresharkFilter);
    }
  };

  if (isServerConsole) {
    return (
      <div className="screen-stack" data-testid="dsk-screen-DSK-01">
        <section className="lux-hero-banner" aria-label="Trung tâm Giám sát Máy chủ TCP">
          <div className="lux-hero-left">
            <BrandLogo size={50} />
            <div>
              <div className="lux-hero-eyebrow">
                <Sparkles size={12} />
                <span>Maison FEFO · Trung tâm Điều phối TCP Socket Server</span>
              </div>
              <h1 className="lux-hero-title">Bảng Giám sát &amp; Điều khiển TCP Server</h1>
              <p className="lux-hero-desc">
                TCP Socket: <strong className="mono-num" style={{ color: '#F5E1A8' }}>0.0.0.0:{serverPort}</strong>{' '}
                (<strong className="mono-num">{status.system_config.server_ip}:{serverPort}</strong>) ·
                UDP Discovery: <strong className="mono-num" style={{ color: '#F5E1A8' }}>:9001</strong> ·
                {status.wifi_ssid ? (
                  <>
                    {' '}Wi-Fi: <strong style={{ color: '#F5E1A8' }}>{status.wifi_ssid}</strong> ·
                  </>
                ) : null}
                {' '}CSDL: <strong className="mono-num" style={{ color: '#F5E1A8' }}>SQLite 3NF Local (WAL + RLock)</strong>
              </p>
            </div>
          </div>

          <div className="lux-hero-actions">
            <button
              type="button"
              className={`btn btn-sm ${serverRunning ? 'btn-danger' : 'btn-lux-gold'}`}
              onClick={onToggleServerRunning}
              data-testid="dsk-server-toggle-listener"
              style={{ height: 36, padding: '0 14px', borderRadius: 10 }}
            >
              {serverRunning ? <Square size={12} /> : <Play size={12} />}
              <span>{serverRunning ? `Tạm dừng TCP :${serverPort}` : `Bật TCP :${serverPort}`}</span>
            </button>
            <button
              type="button"
              className="btn-lux-outline"
              onClick={handleCopyWireshark}
              title={`Copy bộ lọc Wireshark: ${wiresharkFilter}`}
            >
              {copiedWireshark ? <Check size={14} /> : <Copy size={14} />}
              <span className="mono-num">
                {copiedWireshark ? 'Đã copy Wireshark!' : wiresharkFilter}
              </span>
            </button>
          </div>
        </section>

        {/* 4 Server-focused KPI Tiles */}
        <div className="kpi-grid">
          <div className="hairline-card kpi-tile">
            <div className="kpi-top">
              <span className="kpi-label">TCP Socket Server</span>
              <Radio size={16} className={serverRunning ? 'kpi-icon-teal' : 'kpi-icon-red'} />
            </div>
            <div className="kpi-num kpi-value" style={{ fontSize: 22 }}>
              {serverRunning ? `Listening :${serverPort}` : 'Stopped'}
            </div>
            <div className="kpi-sub mono-num">
              <span>0.0.0.0:{serverPort} · Frame FEFO 14B · PIN {status.system_config.pairing_pin}</span>
            </div>
          </div>

          <div className="hairline-card kpi-tile">
            <div className="kpi-top">
              <span className="kpi-label">UDP LAN Discovery</span>
              <Activity size={16} className="kpi-icon-teal" />
            </div>
            <div className="kpi-num kpi-value" style={{ fontSize: 22 }}>
              Discovery :9001
            </div>
            <div className="kpi-sub mono-num">
              <span>LAN {status.system_config.server_ip}:{serverPort}{status.wifi_ssid ? ` · ${status.wifi_ssid}` : ''}</span>
            </div>
          </div>

          <div className="hairline-card kpi-tile">
            <div className="kpi-top">
              <span className="kpi-label">Thiết bị Client kết nối</span>
              <Smartphone size={16} className="kpi-icon-info" />
            </div>
            <div className="kpi-num kpi-value">{activeClients.length}</div>
            <div className="kpi-sub">
              <span>Console (.py) · Desktop (.EXE) · Android (.APK)</span>
            </div>
          </div>

          <button
            type="button"
            className="hairline-card kpi-tile"
            onClick={() => onNavigate('DSK-07')}
          >
            <div className="kpi-top">
              <span className="kpi-label">SQLite 3NF Local (WAL)</span>
              <Database size={16} className={dbHealthy ? 'kpi-icon-teal' : 'kpi-icon-red'} />
            </div>
            <div className="kpi-num kpi-value" style={{ fontSize: 22 }}>
              {dbHealthy ? 'Connected' : 'Offline'}
            </div>
            <div className="kpi-sub">
              <ArrowUpRight size={13} />
              <span>
                <strong className="mono-num">{stats?.kpi.active_lot_count ?? 0}</strong> lô active ·{' '}
                <strong className="mono-num">{status.packet_logs.length}</strong> gói TCP ·{' '}
                <span className="mono-num">{status.effective_date}</span>
              </span>
            </div>
          </button>
        </div>

        {/* Dedicated 2-Column Server Monitor: Left = Clients & QR LAN | Right = Packet Trace Inspector */}
        <div className="dashboard-bottom-grid">
          <section className="hairline-card panel-card" style={{ minWidth: 0, overflow: 'hidden' }}>
            <div className="panel-header">
              <div>
                <h2 className="t-card-title">
                  Thiết bị Client đang kết nối ({status.connected_clients.length})
                </h2>
                <p className="t-meta">
                  Danh sách thời gian thực các phiên TCP Socket từ Console, PC (.EXE) và Android (.APK)
                </p>
              </div>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={onToggleQrModal}
                data-testid="dsk-server-show-qr"
              >
                <QrCode size={13} />
                <span>{!qrModalOpen ? 'Ẩn mã QR' : 'Hiện mã QR'}</span>
              </button>
            </div>

            {!qrModalOpen ? (
              <div className="monitor-qr-panel" style={{ marginBottom: 14 }}>
                <PairingQrCode
                  ip={status.system_config.server_ip}
                  port={serverPort}
                  pin={status.system_config.pairing_pin}
                  wifiSsid={status.wifi_ssid}
                  size={120}
                />
                <div className="qr-info-col">
                  <div className="t-card-title">
                    Kết nối TCP Socket LAN {status.wifi_ssid ? `(${status.wifi_ssid})` : ''}
                  </div>
                  <div className="t-meta">
                    Các thiết bị trong cùng mạng LAN tự dò qua UDP Broadcast <code>:9001</code> hoặc quét QR JSON để kết nối trực tiếp tới cổng TCP <code>:{serverPort}</code>:
                  </div>
                  <div className="qr-kv-list mono-num">
                    <span><strong>TCP Endpoint:</strong> {status.system_config.server_ip}:{serverPort}</span>
                    <span><strong>UDP Auto-Discovery:</strong> 0.0.0.0:9001 (FEFO_DISCOVER)</span>
                    <span><strong>Pairing PIN:</strong> {status.system_config.pairing_pin}</span>
                    <span>
                      <strong>Wireshark Filter:</strong> <code>{wiresharkFilter}</code>
                    </span>
                  </div>
                </div>
              </div>
            ) : null}

            {status.connected_clients.length === 0 ? (
              <div className="empty-well">
                <span>
                  Chưa có thiết bị Client nào kết nối. Hãy mở <strong>FEFO-Client (.EXE)</strong>, <strong>Android APK</strong>, hoặc chạy <code>python client/tcp_client.py</code> để kết nối tới <code>{status.system_config.server_ip}:{serverPort}</code>.
                </span>
              </div>
            ) : (
              <div style={{ overflowX: 'auto', width: '100%' }}>
                <table className="table-dense" style={{ width: '100%' }}>
                  <thead>
                    <tr>
                      <th>Thiết bị Client</th>
                      <th>Nguồn IP:Port</th>
                      <th>Thời gian</th>
                      <th>Trạng thái</th>
                      <th className="num-col">Quản trị</th>
                    </tr>
                  </thead>
                  <tbody>
                    {status.connected_clients.map((client) => {
                      const upperName = (client.device_name || '').toUpperCase();
                      const platformBadge =
                        upperName.includes('CONSOLE') || upperName.includes('TCP_CLIENT') || client.client_id.startsWith('cli-')
                          ? { text: 'Console (.PY)', cls: 'badge-info' }
                          : upperName.includes('.EXE') || upperName.includes('PC APP') || client.client_id.startsWith('dsk-')
                            ? { text: 'Desktop .EXE', cls: 'badge-info' }
                            : upperName.includes('APK') ||
                                upperName.includes('MOBILE') ||
                                upperName.includes('ANDROID') ||
                                upperName.includes('IPHONE') ||
                                upperName.includes('IPAD') ||
                                client.client_id.startsWith('mob-')
                              ? { text: 'Android APK', cls: 'badge-urgent' }
                              : { text: 'TCP Client', cls: 'badge-fresh' };
                      const endpointDisplay =
                        client.src_endpoint ||
                        (client.port ? `${client.ip_address}:${client.port}` : client.ip_address);
                      return (
                      <tr key={client.client_id}>
                        <td>
                          <strong>{client.device_name}</strong>
                          <div className="t-micro mono-num" style={{ display: 'flex', alignItems: 'center', gap: 6, marginTop: 2 }}>
                            <span className={`badge ${platformBadge.cls}`} style={{ fontSize: 10, padding: '1px 6px' }}>
                              {platformBadge.text}
                            </span>
                            <span>{client.client_id}</span>
                          </div>
                        </td>
                        <td className="mono-num">{endpointDisplay}</td>
                        <td className="mono-num">
                          <div style={{ fontSize: 12 }}>
                            Vào: {client.connected_at ? client.connected_at.slice(11) : '--:--:--'}
                          </div>
                          <div className="t-micro">
                            Cuối: {client.last_seen_at ? client.last_seen_at.slice(11) : '--:--:--'}
                          </div>
                        </td>
                        <td>
                          <span
                            className={`badge ${client.status === 'Connected' ? 'badge-fresh' : 'badge-empty'}`}
                          >
                            {client.status === 'Connected' ? 'Đang kết nối' : 'Đã ngắt'}
                          </span>
                        </td>
                        <td className="num-col">
                          {client.status === 'Connected' ? (
                            <button
                              type="button"
                              className="btn btn-danger btn-sm"
                              onClick={() => onKickClient(client.client_id)}
                              data-testid={`dsk-client-kick-${client.client_id}`}
                            >
                              <UserX size={12} />
                              <span>Ngắt</span>
                            </button>
                          ) : (
                            <span className="t-micro">Đã ngắt</span>
                          )}
                        </td>
                      </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section className="hairline-card panel-card server-monitor-panel" style={{ minWidth: 0, overflow: 'hidden' }}>
            <div className="panel-header">
              <div>
                <div className="inline-icon-text">
                  <Terminal size={15} className="text-accent" />
                  <h2 className="t-card-title">Packet Trace Inspector — TCP :{serverPort} ({filteredPacketLogs.length})</h2>
                </div>
                <p className="t-meta">
                  Bắt trọn Frame nhị phân 14-byte <code>FEFO</code> + JSON UTF-8 · Mở rộng từng gói để soi Header Hex &amp; Payload
                </p>
              </div>
              <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                <button
                  type="button"
                  className="btn btn-secondary btn-sm mono-num"
                  onClick={handleCopyWireshark}
                  data-testid="dsk-copy-wireshark-filter"
                  title="Copy bộ lọc Wireshark vào Clipboard"
                >
                  {copiedWireshark ? <Check size={12} /> : <Copy size={12} />}
                  <span>{copiedWireshark ? 'Đã copy' : `Wireshark: ${wiresharkFilter}`}</span>
                </button>
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  onClick={onClearPacketLogs}
                  data-testid="dsk-server-clear-logs"
                >
                  <Trash2 size={12} />
                  <span>Xóa log</span>
                </button>
              </div>
            </div>

            <div className="trace-filter-bar" role="tablist" aria-label="Bộ lọc nhật ký gói tin">
              <button
                type="button"
                className={`btn btn-sm ${traceFilter === 'all' ? 'btn-primary' : 'btn-secondary'}`}
                onClick={() => setTraceFilter('all')}
              >
                Tất cả ({status.packet_logs.length})
              </button>
              <button
                type="button"
                className={`btn btn-sm ${traceFilter === 'db' ? 'btn-primary' : 'btn-secondary'}`}
                onClick={() => setTraceFilter('db')}
                data-testid="dsk-trace-filter-db"
              >
                GHI CSDL ({dbWriteCount})
              </button>
              <button
                type="button"
                className={`btn btn-sm ${traceFilter === 'network' ? 'btn-primary' : 'btn-secondary'}`}
                onClick={() => setTraceFilter('network')}
              >
                MẠNG / PUSH / LỖI ({networkPushErrCount})
              </button>
            </div>

            <div className="packet-console" style={{ minHeight: 280, maxHeight: 380 }} data-testid="dsk-packet-log-list">
              {filteredPacketLogs.length === 0 ? (
                <div className="packet-empty mono-num">
                  {traceFilter === 'db'
                    ? '-- Chưa có thao tác ghi CSDL nào từ Client. Hãy thử thêm/xuất thực phẩm ở Desktop Client, APK hoặc Console! --'
                    : '-- Chưa có gói tin TCP nào được ghi nhận --'}
                </div>
              ) : (
                filteredPacketLogs.slice(0, 60).map((pkt) => {
                  const meta = classifyPacket(pkt);
                  const hasHexOrPayload = Boolean(pkt.header_hex || pkt.raw_payload_preview);
                  return (
                    <div
                      key={pkt.id}
                      className={`packet-line mono-num ${meta.rowClass}`}
                    >
                      <div className="packet-line-head">
                        <span className="pkt-time">{pkt.timestamp.slice(11)}</span>
                        <span className={`pkt-status ${meta.badgeClass}`}>
                          {meta.pktBadge}
                        </span>
                        {meta.isDbWrite ? (
                          <span className="pkt-status is-db">GHI CSDL</span>
                        ) : null}
                        {pkt.seq !== undefined ? (
                          <span className="pkt-meta-chip">#{pkt.seq}</span>
                        ) : null}
                        {pkt.byte_length !== undefined ? (
                          <span className="pkt-meta-chip">{pkt.byte_length}B</span>
                        ) : null}
                        {pkt.src_endpoint && pkt.dst_endpoint ? (
                          <span className="pkt-endpoint">
                            {pkt.src_endpoint} → {pkt.dst_endpoint}
                          </span>
                        ) : null}
                        <span className="pkt-action">{pkt.action}</span>
                        <span className="pkt-latency">{pkt.latency_ms}ms</span>
                        <span className="pkt-device">[{pkt.device}]</span>
                        <span className="pkt-summary" style={{ wordBreak: 'break-word' }}>
                          {pkt.payload_summary}
                        </span>
                      </div>

                      {hasHexOrPayload ? (
                        <details className="pkt-inspector-details">
                          <summary className="pkt-inspector-summary">
                            Soi Header Hex 14B &amp; JSON Payload
                          </summary>
                          <div className="pkt-inspector-body">
                            {pkt.header_hex ? (
                              <div className="pkt-hex-row">
                                <span className="pkt-inspector-label">14B Header Hex:</span>
                                <code className="pkt-hex-code">{pkt.header_hex}</code>
                              </div>
                            ) : null}
                            {pkt.raw_payload_preview ? (
                              <div className="pkt-json-row">
                                <span className="pkt-inspector-label">JSON Payload:</span>
                                <pre className="pkt-json-pre">{pkt.raw_payload_preview}</pre>
                              </div>
                            ) : null}
                          </div>
                        </details>
                      ) : null}
                    </div>
                  );
                })
              )}
            </div>

            <details style={{ marginTop: 12 }}>
              <summary
                className="t-micro"
                style={{ cursor: 'pointer', userSelect: 'none', color: 'var(--text-secondary)', fontWeight: 600 }}
              >
                Công cụ Kiểm thử Mạng &amp; Tiêm lỗi
              </summary>
              <div className="monitor-sim-bar" style={{ marginTop: 8 }}>
                <div className="sim-control-inline">
                  <label htmlFor="fault-mode-select" className="t-micro">
                    Tiêm lỗi:
                  </label>
                  <select
                    id="fault-mode-select"
                    value={status.runtime.force_next_error}
                    onChange={(e) => onSetFaultMode(e.target.value as FaultInjectionMode)}
                    data-testid="dsk-server-fault-select"
                  >
                    <option value="NONE">NONE (Bình thường)</option>
                    <option value="TIMEOUT">TIMEOUT</option>
                    <option value="NETWORK_DROP">NETWORK_DROP</option>
                    <option value="DB_ERROR">DB_ERROR</option>
                    <option value="CONFLICT_STALE_STOCK">CONFLICT_STALE_STOCK</option>
                  </select>
                </div>
                <button
                  type="button"
                  className={`btn btn-sm ${dbHealthy ? 'btn-secondary' : 'btn-primary'}`}
                  onClick={onToggleDbHealthy}
                  data-testid="dsk-server-toggle-db"
                >
                  <Database size={12} />
                  <span>{dbHealthy ? 'Giả lập mất DB' : 'Khôi phục DB'}</span>
                </button>
              </div>
            </details>
          </section>
        </div>
      </div>
    );
  }

  return (
    <div className="screen-stack" data-testid="dsk-screen-DSK-01">
      {/* Luxury Welcome Hero Banner */}
      <section className="lux-hero-banner" aria-label="Chào mừng đến Maison FEFO">
        <div className="lux-hero-left">
          <BrandLogo size={50} />
          <div>
            <div className="lux-hero-eyebrow">
              <Sparkles size={12} />
              <span>Maison FEFO · Kho Bếp Gia Đình</span>
            </div>
            <h1 className="lux-hero-title">
              {isWebClient
                ? 'Không gian Quản lý Thực phẩm Gia đình'
                : 'Tổng quan Kho Thực phẩm & Giám sát Server'}
            </h1>
            <p className="lux-hero-desc">
              Theo dõi hạn sử dụng ưu tiên FEFO, tự động đề xuất hơn 110 món ăn gia đình Việt Nam
              và đồng bộ tức thì giữa máy tính &amp; điện thoại. Mốc hiệu lực:{' '}
              <strong className="mono-num" style={{ color: '#F5E1A8' }}>
                {status.effective_date}
              </strong>{' '}
              · Cảnh báo trước{' '}
              <strong className="mono-num" style={{ color: '#F5E1A8' }}>
                {status.system_config.warning_days_threshold} ngày
              </strong>
              .
            </p>
          </div>
        </div>
        <div className="lux-hero-actions">
          <button
            type="button"
            className="btn-lux-gold"
            onClick={() => onNavigate('DSK-02')}
          >
            <ChefHat size={15} />
            <span>FEFO &amp; Gợi ý món</span>
          </button>
          <button
            type="button"
            className="btn-lux-outline"
            onClick={() => onNavigate('DSK-04')}
          >
            <Bell size={15} />
            <span>
              Cảnh báo &amp; Đi chợ
              {alerts.total_alert_badge_count > 0 ? ` (${alerts.total_alert_badge_count})` : ''}
            </span>
          </button>
        </div>
      </section>

      {/* Date Range Toolbar */}
      <div className="screen-header-bar" style={{ marginBottom: 4 }}>
        <div>
          <h2 className="t-card-title" style={{ fontSize: 15 }}>
            Chỉ số Tổng quan &amp; Biểu đồ Tiêu thụ
          </h2>
          <p className="t-meta">
            Cập nhật trực tiếp từ CSDL trung tâm · {stats?.kpi.active_lot_count ?? 0} lô đang lưu trữ
          </p>
        </div>

        <div className="toolbar-actions">
          <div className="segmented-toggle" role="group" aria-label="Khoảng thời gian thống kê">
            <button
              type="button"
              className={`segmented-btn ${statsQuery.range_days === 7 ? 'is-active' : ''}`}
              onClick={() => onChangeStatsQuery({ range_days: 7 })}
              data-testid="dsk-range-7d"
            >
              7 ngày
            </button>
            <button
              type="button"
              className={`segmented-btn ${statsQuery.range_days === 30 ? 'is-active' : ''}`}
              onClick={() => onChangeStatsQuery({ range_days: 30 })}
              data-testid="dsk-range-30d"
            >
              30 ngày
            </button>
            <button
              type="button"
              className={`segmented-btn ${statsQuery.range_days === 'custom' ? 'is-active' : ''}`}
              onClick={() =>
                onChangeStatsQuery({
                  range_days: 'custom',
                  start_date: customStart,
                  end_date: customEnd,
                })
              }
              data-testid="dsk-range-custom"
            >
              Tùy chọn
            </button>
          </div>

          {statsQuery.range_days === 'custom' ? (
            <div className="custom-range-inputs">
              <input
                type="date"
                aria-label="Từ ngày"
                className="mono-num"
                value={customStart}
                onChange={(e) => {
                  setCustomStart(e.target.value);
                  onChangeStatsQuery({
                    range_days: 'custom',
                    start_date: e.target.value,
                    end_date: customEnd,
                  });
                }}
              />
              <span>→</span>
              <input
                type="date"
                aria-label="Đến ngày"
                className="mono-num"
                value={customEnd}
                onChange={(e) => {
                  setCustomEnd(e.target.value);
                  onChangeStatsQuery({
                    range_days: 'custom',
                    start_date: customStart,
                    end_date: e.target.value,
                  });
                }}
              />
            </div>
          ) : null}
        </div>
      </div>

      {/* Listener Stopped Warning */}
      {!serverRunning ? (
        <div className="inline-alert inline-alert-warn" role="alert">
          <WifiOff size={16} />
          <div className="duplicate-choice-body">
            <span>
              <strong>Server Listener đang tạm dừng:</strong> Các thiết bị Mobile Client sẽ không thể kết nối hoặc đồng bộ dữ liệu kho.
            </span>
            <button
              type="button"
              className="btn btn-primary btn-sm"
              onClick={onToggleServerRunning}
            >
              Khởi động lại Listener
            </button>
          </div>
        </div>
      ) : null}

      {/* Empty Inventory Onboarding Card */}
      {stats && stats.kpi.total_managed_lot_count === 0 ? (
        <div className="hairline-card empty-warehouse-banner">
          <div>
            <h2 className="t-card-title">Kho thực phẩm chưa có dữ liệu</h2>
            <p className="t-meta">Thêm lô thực phẩm đầu tiên hoặc quét AI nhãn sản phẩm để bắt đầu theo dõi FEFO.</p>
          </div>
          <button type="button" className="btn btn-primary" onClick={onOpenAddFood}>
            + Thêm thực phẩm đầu tiên
          </button>
        </div>
      ) : null}

      {/* 4 KPI Stat Tiles */}
      <div className="kpi-grid">
        <button
          type="button"
          className="hairline-card kpi-tile"
          onClick={() => onNavigate('DSK-03')}
          data-testid="dsk-kpi-total-lots"
        >
          <div className="kpi-top">
            <span className="kpi-label">Tổng lô đang quản lý</span>
            <Package size={16} className="kpi-icon-teal" />
          </div>
          <div className="kpi-num kpi-value">{stats?.kpi.active_lot_count ?? 0}</div>
          <div className="kpi-sub">
            <ArrowUpRight size={13} />
            <span>
              Trong tổng <strong className="mono-num">{stats?.kpi.total_managed_lot_count ?? 0}</strong> lô (tổng SL:{' '}
              <span className="mono-num">{formatQuantity(stats?.kpi.total_active_quantity_sum ?? 0)}</span>)
            </span>
          </div>
        </button>

        <button
          type="button"
          className="hairline-card kpi-tile"
          onClick={() => onNavigate('DSK-02')}
          data-testid="dsk-kpi-fefo-urgent"
        >
          <div className="kpi-top">
            <span className="kpi-label">Cần dùng gấp (FEFO Cao)</span>
            <Flame size={16} className="kpi-icon-amber" />
          </div>
          <div className="kpi-num kpi-value">{fefo?.counts_by_priority.Cao ?? 0}</div>
          <div className="kpi-sub">
            <ArrowUpRight size={13} />
            <span>
              Trung bình: <strong className="mono-num">{fefo?.counts_by_priority['Trung bình'] ?? 0}</strong> · Loại quá hạn:{' '}
              <strong className="mono-num">{fefo?.expired_excluded_count ?? 0}</strong>
            </span>
          </div>
        </button>

        <button
          type="button"
          className="hairline-card kpi-tile"
          onClick={() => onNavigateAlerts('expiry')}
          data-testid="dsk-kpi-expiry-alerts"
        >
          <div className="kpi-top">
            <span className="kpi-label">Sắp hết hạn / Quá hạn</span>
            <AlertOctagon size={16} className="kpi-icon-red" />
          </div>
          <div className="kpi-num kpi-value text-danger-strong">{alerts.total_expiry_alerts}</div>
          <div className="kpi-sub">
            <AlertTriangle size={13} />
            <span>
              <strong className="mono-num">{alerts.expired_items.length}</strong> quá hạn ·{' '}
              <strong className="mono-num">{alerts.expiring_soon_items.length}</strong> cận hạn
            </span>
          </div>
        </button>

        <button
          type="button"
          className="hairline-card kpi-tile"
          onClick={() => onNavigateAlerts('stock')}
          data-testid="dsk-kpi-low-stock"
        >
          <div className="kpi-top">
            <span className="kpi-label">Dưới ngưỡng tồn min</span>
            <AlertTriangle size={16} className="kpi-icon-info" />
          </div>
          <div className="kpi-num kpi-value">{alerts.total_stock_alerts}</div>
          <div className="kpi-sub">
            <ArrowUpRight size={13} />
            <span>
              Đã dùng trong kỳ: <strong className="mono-num">{stats?.kpi.used_transactions_in_range ?? 0}</strong> GD
            </span>
          </div>
        </button>
      </div>

      {/* SVG Analytics Charts */}
      <AnalyticsCharts stats={stats} isLoading={isLoading} />

      {/* Top Urgent FEFO Preview (+ Server Monitor Console only in combined test mode) */}
      <div
        className="dashboard-bottom-grid"
        style={isWebClient ? { gridTemplateColumns: '1fr' } : undefined}
      >
        {/* Top Urgent FEFO Table */}
        <section className="hairline-card panel-card">
          <div className="panel-header">
            <div>
              <h2 className="t-card-title">Top Thực phẩm Cần dùng gấp hôm nay (FEFO)</h2>
              <p className="t-meta">Xếp ưu tiên theo Hạn sử dụng tăng dần, trùng hạn xếp FIFO</p>
            </div>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => onNavigate('DSK-02')}
            >
              Xem toàn bộ FEFO
            </button>
          </div>

          {urgentFefoTop.length === 0 ? (
            <div className="empty-well">Không có lô thực phẩm nào đang cần dùng theo FEFO.</div>
          ) : (
            <div className="table-scroll-x">
            <table className="table-dense">
              <thead>
                <tr>
                  <th>#</th>
                  <th>Thực phẩm</th>
                  <th>Vị trí</th>
                  <th className="num-col">Tồn</th>
                  <th>Hạn dùng</th>
                  <th>Mức</th>
                  <th className="num-col">Thao tác</th>
                </tr>
              </thead>
              <tbody>
                {urgentFefoTop.map((item) => {
                  const lot = lotsById.get(item.item_id);
                  return (
                    <tr key={item.item_id}>
                      <td className="mono-num">#{item.rank}</td>
                      <td>
                        <button
                          type="button"
                          className="table-link-btn"
                          onClick={() => onOpenDrawer(item.item_id)}
                        >
                          {item.food_name}
                        </button>
                        <div className="t-micro mono-num">{item.item_code}</div>
                      </td>
                      <td>
                        <div>{item.location_name}</div>
                        <div className="t-micro">{item.area_type}</div>
                      </td>
                      <td className="num-col mono-num">
                        {formatQuantity(item.current_quantity)} {item.unit_name}
                      </td>
                      <td>
                        <div className="mono-num">{item.expiry_date}</div>
                        <div className="t-micro">{formatDaysRemainingLabel(item.days_remaining)}</div>
                      </td>
                      <td>
                        <span className={getPriorityBadgeClass(item.priority_level)}>
                          {item.priority_level}
                        </span>
                      </td>
                      <td className="num-col">
                        {lot ? (
                          <button
                            type="button"
                            className="btn btn-primary btn-sm"
                            disabled={!dbHealthy}
                            onClick={() => onOpenUseFood(lot)}
                          >
                            <Utensils size={12} />
                            <span>Dùng</span>
                          </button>
                        ) : null}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            </div>
          )}
        </section>

        {/* Server Monitor Console (hidden in pure Web Client mode; lives at /server) */}
        {!isWebClient ? (
        <section className="hairline-card panel-card server-monitor-panel" aria-label="Bảng giám sát Server Listener">
          <div className="panel-header">
            <div>
              <div className="inline-icon-text">
                <Radio size={15} className={serverRunning ? 'text-accent' : 'text-danger-strong'} />
                <h2 className="t-card-title">Server Monitor Console</h2>
                <span className={`badge ${serverRunning ? 'badge-fresh' : 'badge-expired'}`}>
                  {serverRunning ? 'Đang chạy' : 'Đã dừng'}
                </span>
              </div>
              <p className="t-meta mono-num">
                Endpoint: {status.system_config.server_ip}:{status.system_config.server_port} · PIN:{' '}
                {status.system_config.pairing_pin} · Client online: {activeClients.length}
              </p>
            </div>

            <div className="toolbar-actions">
              <button
                type="button"
                className={`btn btn-sm ${serverRunning ? 'btn-danger' : 'btn-primary'}`}
                onClick={onToggleServerRunning}
                data-testid="dsk-server-toggle-listener"
              >
                {serverRunning ? <Square size={12} /> : <Play size={12} />}
                <span>{serverRunning ? 'Tạm dừng Server' : 'Bật Server'}</span>
              </button>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={onToggleQrModal}
                data-testid="dsk-server-show-qr"
              >
                <QrCode size={13} />
                <span>{qrModalOpen ? 'Ẩn QR' : 'QR kết nối'}</span>
              </button>
            </div>
          </div>

          {qrModalOpen ? (
            <div className="monitor-qr-panel">
              <PairingQrCode
                ip={status.system_config.server_ip}
                port={status.system_config.server_port}
                pin={status.system_config.pairing_pin}
                size={96}
              />
              <div className="qr-info-col">
                <div className="t-card-title">Thông tin ghép nối Mobile Client</div>
                <div className="t-meta">
                  Quét mã hoặc nhập thủ công trên ứng dụng Mobile (<span className="mono-num">MOB-00</span>):
                </div>
                <div className="qr-kv-list mono-num">
                  <span>IP: {status.system_config.server_ip}</span>
                  <span>Port: {status.system_config.server_port}</span>
                  <span>PIN: {status.system_config.pairing_pin}</span>
                </div>
              </div>
            </div>
          ) : null}

          {/* Collapsible Fault Injection & Demo Client Simulator Toolbar (hidden by default in live mode) */}
          <details
            open={roleMode === 'combined-test'}
            style={{ marginBottom: 10 }}
          >
            <summary
              className="t-micro"
              style={{
                cursor: 'pointer',
                userSelect: 'none',
                color: 'var(--text-secondary)',
                fontWeight: 600,
                padding: '6px 2px',
              }}
            >
              🧪 Công cụ Kiểm thử Mạng & Tiêm lỗi (mở khi cần demo xử lý sự cố)
            </summary>
            <div className="monitor-sim-bar" style={{ marginTop: 6 }}>
              <div className="sim-control-inline">
                <label htmlFor="fault-mode-select" className="t-micro">
                  Tiêm lỗi (Fault Injection):
                </label>
                <select
                  id="fault-mode-select"
                  value={status.runtime.force_next_error}
                  onChange={(e) => onSetFaultMode(e.target.value as FaultInjectionMode)}
                  data-testid="dsk-server-fault-select"
                >
                  <option value="NONE">NONE (Bình thường)</option>
                  <option value="TIMEOUT">TIMEOUT (Hết giờ chờ)</option>
                  <option value="NETWORK_DROP">NETWORK_DROP (Rớt mạng LAN)</option>
                  <option value="DB_ERROR">DB_ERROR (Lỗi SQLite)</option>
                  <option value="CONFLICT_STALE_STOCK">CONFLICT_STALE_STOCK (Xung đột tồn kho)</option>
                </select>
              </div>

              <button
                type="button"
                className={`btn btn-sm ${dbHealthy ? 'btn-secondary' : 'btn-primary'}`}
                onClick={onToggleDbHealthy}
                data-testid="dsk-server-toggle-db"
              >
                <Database size={12} />
                <span>{dbHealthy ? 'Giả lập mất DB' : 'Khôi phục DB'}</span>
              </button>

              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={onSimulatePing}
                data-testid="dsk-server-demo-ping"
              >
                <Smartphone size={12} />
                <span>Demo Client Ping</span>
              </button>

              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={onSimulateUse}
                data-testid="dsk-server-demo-use"
              >
                <Activity size={12} />
                <span>Demo Mobile Xuất dùng</span>
              </button>
            </div>
          </details>

          {/* Connected Clients Table */}
          <div className="monitor-subsection">
            <h3 className="t-micro monitor-subheading">
              THIẾT BỊ MOBILE CLIENT ({status.connected_clients.length})
            </h3>
            {status.connected_clients.length === 0 ? (
              <div className="empty-well">Chưa có thiết bị Mobile Client nào kết nối.</div>
            ) : (
              <div className="table-scroll-x">
              <table className="table-dense">
                <thead>
                  <tr>
                    <th>Thiết bị</th>
                    <th>IP LAN</th>
                    <th>Hoạt động cuối</th>
                    <th>Trạng thái</th>
                    <th className="num-col">Quản trị</th>
                  </tr>
                </thead>
                <tbody>
                  {status.connected_clients.map((client) => (
                    <tr key={client.client_id}>
                      <td>
                        <strong>{client.device_name}</strong>
                        <div className="t-micro mono-num">{client.client_id}</div>
                      </td>
                      <td className="mono-num">{client.ip_address}</td>
                      <td className="mono-num">{client.last_seen_at.slice(11)}</td>
                      <td>
                        <span
                          className={`badge ${client.status === 'Connected' ? 'badge-fresh' : 'badge-empty'}`}
                        >
                          {client.status === 'Connected' ? 'Đang kết nối' : 'Đã ngắt'}
                        </span>
                      </td>
                      <td className="num-col">
                        {client.status === 'Connected' ? (
                          <button
                            type="button"
                            className="btn btn-danger btn-sm"
                            onClick={() => onKickClient(client.client_id)}
                            data-testid={`dsk-client-kick-${client.client_id}`}
                          >
                            <UserX size={12} />
                            <span>Ngắt</span>
                          </button>
                        ) : (
                          <span className="t-micro">Đã ngắt</span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              </div>
            )}
          </div>

          {/* Packet Trace Console */}
          <div className="monitor-subsection">
            <div className="label-row-between" style={{ marginBottom: 6 }}>
              <span className="inline-icon-text t-micro monitor-subheading">
                <Terminal size={13} />
                <span>PACKET TRACE CONSOLE ({status.packet_logs.length})</span>
              </span>
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                onClick={onClearPacketLogs}
                data-testid="dsk-server-clear-logs"
              >
                <Trash2 size={12} />
                <span>Xóa log</span>
              </button>
            </div>
            <div className="packet-console" data-testid="dsk-packet-log-list">
              {status.packet_logs.length === 0 ? (
                <div className="packet-empty mono-num">-- Chưa có gói tin nào được ghi nhận --</div>
              ) : (
                status.packet_logs.slice(0, 20).map((pkt) => (
                  <div key={pkt.id} className="packet-line mono-num">
                    <span className="pkt-time">{pkt.timestamp.slice(11)}</span>
                    <span className={`pkt-dir dir-${pkt.status.toLowerCase()}`}>{pkt.direction}</span>
                    <span className={`pkt-status ${pkt.status === 'ERROR' ? 'is-err' : pkt.status === 'PUSH' ? 'is-push' : 'is-ok'}`}>
                      {pkt.status}
                    </span>
                    <span className="pkt-action">{pkt.action}</span>
                    <span className="pkt-latency">{pkt.latency_ms}ms</span>
                    <span className="pkt-summary">
                      [{pkt.device}] {pkt.payload_summary}
                    </span>
                  </div>
                ))
              )}
            </div>
          </div>
        </section>
        ) : null}
      </div>
    </div>
  );
}
