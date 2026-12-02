import { useCallback, useEffect, useState, type FormEvent } from 'react';
import {
  AlertTriangle,
  Bell,
  Lock,
  Radio,
  RefreshCw,
  Send,
  Shield,
  Trash2,
  Unlock,
  UserX,
  Users,
} from 'lucide-react';
import {
  clearAdminNotices,
  fetchAdminOverview,
  sendAdminWarning,
  setClientRestriction,
  type AdminClientEntry,
  type AdminNotice,
  type AdminOverviewData,
  type ServerStatusSnapshot,
} from '@food-mgmt/shared-sim';

interface AdminClientsScreenProps {
  status: ServerStatusSnapshot;
  onKickClient: (clientId: string) => void;
  onNotify: (kind: 'success' | 'error' | 'warning' | 'info', title: string, detail?: string) => void;
}

const QUICK_TEMPLATES: Array<{
  label: string;
  severity: 'info' | 'warning' | 'critical';
  title: string;
  message: string;
}> = [
  {
    label: 'Cảnh báo cận hạn',
    severity: 'warning',
    title: 'Nhắc kiểm tra đồ cận hạn FEFO',
    message: 'Đang có thực phẩm sắp hết hạn trong tủ lạnh, các thành viên ưu tiên sử dụng trước khi mua thêm.',
  },
  {
    label: 'Tạm ngưng để kiểm kê',
    severity: 'critical',
    title: 'Đang kiểm kê kho định kỳ',
    message: 'Admin đang kiểm kê tồn kho thực tế. Vui lòng tạm dừng xuất/nhập cho đến khi có thông báo mới.',
  },
  {
    label: 'Thông báo bình thường',
    severity: 'info',
    title: 'Thông báo hệ thống bếp',
    message: 'Hệ thống đã đồng bộ xong dữ liệu mới nhất qua TCP :9000.',
  },
];

export function AdminClientsScreen({
  status,
  onKickClient,
  onNotify,
}: AdminClientsScreenProps) {
  const [overview, setOverview] = useState<AdminOverviewData | null>(null);
  const [loading, setLoading] = useState(false);
  const [targetClientId, setTargetClientId] = useState<string>('');
  const [severity, setSeverity] = useState<'info' | 'warning' | 'critical'>('warning');
  const [title, setTitle] = useState('Cảnh báo từ Quản trị viên');
  const [message, setMessage] = useState('');
  const [sendingWarn, setSendingWarn] = useState(false);
  const [busyClientId, setBusyClientId] = useState<string | null>(null);

  const loadOverview = useCallback(async () => {
    setLoading(true);
    try {
      const res = await fetchAdminOverview();
      if (res.ok && res.data) {
        setOverview(res.data);
      }
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadOverview();
    const timer = window.setInterval(() => {
      void loadOverview();
    }, 5000);
    const onLiveUpdate = () => {
      void loadOverview();
    };
    window.addEventListener('fefo:admin-overview', onLiveUpdate);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener('fefo:admin-overview', onLiveUpdate);
    };
  }, [loadOverview]);

  const liveClients: AdminClientEntry[] =
    overview?.clients ??
    status.connected_clients.map((c) => ({
      ...c,
      restricted: Boolean(overview?.restricted_clients?.[c.client_id] ?? overview?.global_write_locked),
      restricted_reason: overview?.restricted_clients?.[c.client_id]?.reason ?? '',
    }));

  const notices: AdminNotice[] = overview?.notices ?? [];
  const restrictedCount = liveClients.filter((c) => c.restricted).length;
  const globalLocked = Boolean(overview?.global_write_locked);

  const handleSendWarning = async (e: FormEvent) => {
    e.preventDefault();
    const cleanMsg = message.trim();
    if (!cleanMsg) {
      onNotify('warning', 'Vui lòng nhập nội dung cảnh báo trước khi phát PUSH.');
      return;
    }
    setSendingWarn(true);
    try {
      const res = await sendAdminWarning({
        title: title.trim() || 'Cảnh báo từ Quản trị viên',
        message: cleanMsg,
        severity,
        target_client_id: targetClientId,
        sender: 'FEFO-Admin',
      });
      if (res.ok) {
        setMessage('');
        onNotify(
          'success',
          'Đã phát PUSH cảnh báo tới Client',
          targetClientId
            ? `Đích: ${targetClientId} · Đã gửi: ${res.data?.delivered ?? 0} socket`
            : `Phát toàn LAN · Đã gửi: ${res.data?.delivered ?? 0} socket`,
        );
        await loadOverview();
      } else {
        onNotify('error', 'Không gửi được cảnh báo', res.error || 'Lỗi kết nối TCP Server');
      }
    } finally {
      setSendingWarn(false);
    }
  };

  const handleToggleRestrict = async (clientId: string, nextRestricted: boolean, label: string) => {
    setBusyClientId(clientId);
    try {
      const reason = nextRestricted
        ? 'Admin bật chế độ chỉ đọc (khóa ghi tạm thời) qua TCP :9000.'
        : '';
      const res = await setClientRestriction({
        client_id: clientId,
        restricted: nextRestricted,
        reason,
      });
      if (res.ok) {
        onNotify(
          nextRestricted ? 'warning' : 'success',
          nextRestricted ? `Đã khóa quyền ghi: ${label}` : `Đã mở khóa quyền ghi: ${label}`,
          nextRestricted ? 'Client chỉ có thể xem dữ liệu (từ chối ADD/USE/ADJUST/DELETE bằng mã 403).' : 'Client đã có thể thao tác kho bình thường.',
        );
        await loadOverview();
      } else {
        onNotify('error', 'Không cập nhật được quyền Client', res.error);
      }
    } finally {
      setBusyClientId(null);
    }
  };

  const handleClearNotices = async () => {
    const res = await clearAdminNotices();
    if (res.ok) {
      onNotify('info', 'Đã xóa lịch sử cảnh báo Admin');
      await loadOverview();
    }
  };

  const formatClientPlatform = (client: AdminClientEntry) => {
    const upper = (client.device_name || '').toUpperCase();
    if (upper.includes('.EXE') || upper.includes('DESKTOP') || client.client_id.startsWith('dsk-')) {
      return { text: 'Desktop App (.EXE)', cls: 'badge-fresh' };
    }
    if (
      upper.includes('APK') ||
      upper.includes('ANDROID') ||
      upper.includes('MOBILE') ||
      client.client_id.startsWith('mob-')
    ) {
      return { text: 'Android APK', cls: 'badge-urgent' };
    }
    return { text: 'TCP Client', cls: 'badge-fresh' };
  };

  return (
    <div className="screen-stack" data-testid="dsk-screen-DSK-08">
      {/* Header */}
      <div className="screen-header">
        <div>
          <h1 className="t-screen-title">Quản trị Client &amp; Cảnh báo (Admin App)</h1>
          <p className="t-meta">
            Giám sát toàn bộ thiết bị đang nối TCP :{overview?.tcp_port ?? status.system_config.server_port},
            phát PUSH cảnh báo tức thời và khóa/mở quyền ghi trên từng Client
          </p>
        </div>
        <div className="header-actions" style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          <button
            type="button"
            className={`btn btn-sm ${globalLocked ? 'btn-primary' : 'btn-danger'}`}
            disabled={busyClientId === '*'}
            onClick={() => void handleToggleRestrict('*', !globalLocked, 'Tất cả Client')}
            data-testid="dsk-admin-toggle-global-lock"
          >
            {globalLocked ? <Unlock size={13} /> : <Lock size={13} />}
            <span>{globalLocked ? 'Mở khóa ghi toàn bộ Client' : 'Khóa ghi toàn bộ Client'}</span>
          </button>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => void loadOverview()}
            disabled={loading}
            data-testid="dsk-admin-refresh-btn"
          >
            <RefreshCw size={13} />
            <span>{loading ? 'Đang tải...' : 'Làm mới danh sách'}</span>
          </button>
        </div>
      </div>

      {/* KPI Strip */}
      <div className="kpi-grid-4">
        <div className="kpi-card">
          <div className="kpi-head">
            <span className="kpi-label">Client Đang Online</span>
            <Users size={15} className="text-accent" />
          </div>
          <div className="kpi-value mono-num">{liveClients.length}</div>
          <div className="kpi-foot">
            Admin online: {overview?.online_admins ?? 1} · LAN {overview?.lan_ip ?? status.system_config.server_ip}
          </div>
        </div>

        <div className="kpi-card">
          <div className="kpi-head">
            <span className="kpi-label">Client Bị Khóa Ghi</span>
            <Shield size={15} className="text-warning" />
          </div>
          <div className="kpi-value mono-num">{restrictedCount}</div>
          <div className="kpi-foot">
            {globalLocked ? 'Đang bật Khóa ghi toàn cục (*)' : 'Chế độ kiểm soát theo từng thiết bị'}
          </div>
        </div>

        <div className="kpi-card">
          <div className="kpi-head">
            <span className="kpi-label">Cảnh báo Đã Phát PUSH</span>
            <Bell size={15} className="text-danger" />
          </div>
          <div className="kpi-value mono-num">{notices.length}</div>
          <div className="kpi-foot">Gửi trực tiếp qua Binary Frame PUSH (:9000)</div>
        </div>

        <div className="kpi-card">
          <div className="kpi-head">
            <span className="kpi-label">Kênh TCP / UDP &amp; PIN</span>
            <Radio size={15} className="text-accent" />
          </div>
          <div className="kpi-value mono-num">:{overview?.tcp_port ?? 9000}</div>
          <div className="kpi-foot mono-num">
            UDP :{overview?.udp_port ?? 9001} · PIN Admin: {overview?.pairing_pin ?? status.system_config.pairing_pin}
          </div>
        </div>
      </div>

      {/* Main 2-column grid: Left = Client table | Right = Warning composer & history */}
      <div className="dashboard-split-grid">
        <section className="hairline-card panel-card">
          <div className="panel-header">
            <div>
              <h2 className="t-card-title">Danh sách Client Đang Kết Nối ({liveClients.length})</h2>
              <p className="t-meta">Cảnh báo, khóa thao tác ghi (Chỉ đọc) hoặc ngắt phiên kết nối tức thì</p>
            </div>
          </div>

          {liveClients.length === 0 ? (
            <div className="empty-inline-state" style={{ padding: '26px 14px' }}>
              Chưa có User Client (`FEFO-Client.exe`, `tcp_client.py` hoặc `FEFO-Mobile.apk`) nào kết nối TCP :{overview?.tcp_port ?? 9000}.
            </div>
          ) : (
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Thiết bị / Client ID</th>
                    <th>IP:Port</th>
                    <th>Quyền ghi</th>
                    <th className="num-col">Thao tác Admin</th>
                  </tr>
                </thead>
                <tbody>
                  {liveClients.map((client) => {
                    const platform = formatClientPlatform(client);
                    const isBusy = busyClientId === client.client_id;
                    return (
                      <tr key={client.client_id} data-testid={`dsk-admin-client-${client.client_id}`}>
                        <td>
                          <strong>{client.device_name}</strong>
                          <div className="t-micro mono-num" style={{ display: 'flex', gap: 6, marginTop: 3, alignItems: 'center' }}>
                            <span className={`badge ${platform.cls}`} style={{ fontSize: 10, padding: '1px 6px' }}>
                              {platform.text}
                            </span>
                            <span>{client.client_id}</span>
                          </div>
                        </td>
                        <td className="mono-num">
                          <div>{client.src_endpoint || `${client.ip_address}:${client.port ?? 0}`}</div>
                          <div className="t-micro">Vào: {client.connected_at?.slice(11) || '--:--:--'}</div>
                        </td>
                        <td>
                          <span className={`badge ${client.restricted ? 'badge-urgent' : 'badge-fresh'}`}>
                            {client.restricted ? 'Khóa ghi (Chỉ đọc)' : 'Cho phép ghi'}
                          </span>
                        </td>
                        <td className="num-col">
                          <div style={{ display: 'inline-flex', gap: 6, flexWrap: 'wrap', justifyContent: 'flex-end' }}>
                            <button
                              type="button"
                              className="btn btn-secondary btn-sm"
                              title="Chọn thiết bị này để gửi cảnh báo"
                              onClick={() => {
                                setTargetClientId(client.client_id);
                                onNotify('info', `Đã chọn đích cảnh báo: ${client.device_name}`);
                              }}
                              data-testid={`dsk-admin-warn-target-${client.client_id}`}
                            >
                              <Bell size={12} />
                              <span>Cảnh báo</span>
                            </button>
                            <button
                              type="button"
                              className={`btn btn-sm ${client.restricted ? 'btn-primary' : 'btn-secondary'}`}
                              disabled={isBusy}
                              onClick={() =>
                                void handleToggleRestrict(
                                  client.client_id,
                                  !client.restricted,
                                  client.device_name,
                                )
                              }
                              data-testid={`dsk-admin-restrict-${client.client_id}`}
                            >
                              {client.restricted ? <Unlock size={12} /> : <Lock size={12} />}
                              <span>{client.restricted ? 'Mở khóa' : 'Khóa ghi'}</span>
                            </button>
                            <button
                              type="button"
                              className="btn btn-danger btn-sm"
                              onClick={() => {
                                onKickClient(client.client_id);
                                window.setTimeout(() => void loadOverview(), 250);
                              }}
                              data-testid={`dsk-admin-kick-${client.client_id}`}
                            >
                              <UserX size={12} />
                              <span>Ngắt</span>
                            </button>
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>

        <section className="hairline-card panel-card">
          <div className="panel-header">
            <div>
              <h2 className="t-card-title">Gửi Cảnh báo Realtime tới Client (TCP PUSH)</h2>
              <p className="t-meta">Hiển thị banner cảnh báo tức thời trên FEFO-Client và Mobile APK</p>
            </div>
          </div>

          <form onSubmit={(e) => void handleSendWarning(e)} className="admin-warn-form">
            <div className="admin-quick-templates">
              {QUICK_TEMPLATES.map((tpl) => (
                <button
                  key={tpl.label}
                  type="button"
                  className="btn btn-ghost btn-sm"
                  onClick={() => {
                    setSeverity(tpl.severity);
                    setTitle(tpl.title);
                    setMessage(tpl.message);
                  }}
                >
                  {tpl.label}
                </button>
              ))}
            </div>

            <div className="form-grid-2">
              <label className="form-field">
                <span>Đối tượng nhận</span>
                <select
                  value={targetClientId}
                  onChange={(e) => setTargetClientId(e.target.value)}
                  data-testid="dsk-admin-warn-target-select"
                >
                  <option value="">Tất cả Client đang online ({liveClients.length})</option>
                  {liveClients.map((c) => (
                    <option key={c.client_id} value={c.client_id}>
                      {c.device_name} ({c.client_id})
                    </option>
                  ))}
                </select>
              </label>

              <label className="form-field">
                <span>Mức độ cảnh báo</span>
                <select
                  value={severity}
                  onChange={(e) => setSeverity(e.target.value as 'info' | 'warning' | 'critical')}
                  data-testid="dsk-admin-warn-severity"
                >
                  <option value="info">Thông tin (Info)</option>
                  <option value="warning">Cảnh báo (Warning)</option>
                  <option value="critical">Khẩn cấp (Critical)</option>
                </select>
              </label>
            </div>

            <label className="form-field">
              <span>Tiêu đề thông báo</span>
              <input
                type="text"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="Cảnh báo từ Quản trị viên"
                data-testid="dsk-admin-warn-title"
              />
            </label>

            <label className="form-field">
              <span>Nội dung cảnh báo</span>
              <textarea
                rows={3}
                value={message}
                onChange={(e) => setMessage(e.target.value)}
                placeholder="Nhập nội dung nhắc nhở thành viên / cảnh báo bảo trì..."
                data-testid="dsk-admin-warn-message"
              />
            </label>

            <button
              type="submit"
              className="btn btn-primary"
              disabled={sendingWarn}
              data-testid="dsk-admin-warn-submit"
            >
              <Send size={14} />
              <span>{sendingWarn ? 'Đang phát PUSH...' : 'Phát PUSH Cảnh báo'}</span>
            </button>
          </form>

          <div className="panel-header" style={{ marginTop: 18 }}>
            <h3 className="t-card-title">Lịch sử Cảnh báo ({notices.length})</h3>
            {notices.length > 0 ? (
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                onClick={() => void handleClearNotices()}
                data-testid="dsk-admin-clear-notices"
              >
                <Trash2 size={12} />
                <span>Xóa lịch sử</span>
              </button>
            ) : null}
          </div>

          {notices.length === 0 ? (
            <div className="empty-inline-state">Chưa có cảnh báo nào được phát trong phiên này.</div>
          ) : (
            <div className="admin-notice-list">
              {notices.map((n) => (
                <div key={n.id} className={`admin-notice-item is-${n.severity || 'warning'}`}>
                  <div className="admin-notice-item-head">
                    <span className="inline-icon-text">
                      <AlertTriangle size={13} />
                      <strong>{n.title}</strong>
                    </span>
                    <span className="t-micro mono-num">
                      {n.target_client_id ? `-> ${n.target_client_id}` : 'Toàn LAN'} · {n.created_at?.slice(11) || ''}
                    </span>
                  </div>
                  <div className="t-meta">{n.message}</div>
                </div>
              ))}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
