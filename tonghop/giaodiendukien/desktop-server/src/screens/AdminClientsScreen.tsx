import { useCallback, useEffect, useState, type FormEvent } from 'react';
import {
  AlertOctagon,
  AlertTriangle,
  ArrowUpRight,
  BellRing,
  Info,
  Lock,
  Megaphone,
  Monitor,
  RefreshCw,
  Send,
  Shield,
  ShieldAlert,
  Smartphone,
  Sparkles,
  Trash2,
  Unlock,
  Users,
  UserX,
} from 'lucide-react';
import {
  clearAdminNotices,
  fetchAdminOverview,
  onAdminOverviewEvent,
  restrictClientByAdmin,
  sendAdminWarning,
  type AdminManagedClient,
  type AdminNotice,
  type AdminNoticeSeverity,
  type AlertsSummary,
  type ServerStatusSnapshot,
} from '@food-mgmt/shared-sim';
import type { DesktopScreenId } from '../state/useDesktopServer';
import { BrandLogo } from '../components/BrandLogo';

interface AdminClientsScreenProps {
  status: ServerStatusSnapshot;
  alerts: AlertsSummary;
  onNavigate: (screen: DesktopScreenId) => void;
  onKickClient: (clientId: string) => void;
  onNotify: (kind: 'success' | 'error' | 'warning' | 'info', title: string, detail?: string) => void;
}

const QUICK_WARNING_TEMPLATES: Array<{
  label: string;
  severity: AdminNoticeSeverity;
  title: string;
  message: string;
}> = [
  {
    label: 'Nhắc dùng đồ sắp hết hạn',
    severity: 'warning',
    title: 'Nhắc nhở FEFO từ Admin',
    message: 'Hiện có thực phẩm sắp hết hạn trong tủ lạnh. Vui lòng kiểm tra mục FEFO và ưu tiên sử dụng sớm!',
  },
  {
    label: 'Yêu cầu kiểm kê lại tồn kho',
    severity: 'info',
    title: 'Thông báo kiểm kê kho bếp',
    message: 'Quản trị viên đề nghị các thiết bị cập nhật lại số lượng thực tế sau khi nấu ăn để tránh sai lệch tồn kho.',
  },
  {
    label: 'Cảnh báo khẩn: Hết hạn / Bảo trì',
    severity: 'urgent',
    title: 'Cảnh báo khẩn từ Quản trị viên',
    message: 'Vui lòng hoàn tất thao tác đang dở và kiểm tra ngay danh mục thực phẩm hết hạn cần xử lý.',
  },
];

function classifyPlatform(deviceName: string, clientId: string): {
  label: string;
  isMobile: boolean;
} {
  const up = deviceName.toUpperCase();
  if (up.includes('.EXE') || up.includes('PC APP')) {
    return { label: 'PC App (.EXE)', isMobile: false };
  }
  if (
    up.includes('APK') ||
    up.includes('MOBILE') ||
    up.includes('ANDROID') ||
    up.includes('IPHONE') ||
    up.includes('IPAD') ||
    clientId.startsWith('mob-')
  ) {
    return { label: 'Mobile (APK)', isMobile: true };
  }
  return { label: 'Web Client', isMobile: false };
}

export function AdminClientsScreen({
  status,
  alerts,
  onNavigate,
  onKickClient,
  onNotify,
}: AdminClientsScreenProps) {
  const [clients, setClients] = useState<AdminManagedClient[]>(() =>
    status.connected_clients.map((c) => ({ ...c, restricted: false, warning_count: 0 })),
  );
  const [notices, setNotices] = useState<AdminNotice[]>([]);
  const [isLoading, setIsLoading] = useState(false);

  // Warning composer state
  const [targetClientId, setTargetClientId] = useState<string>('ALL');
  const [severity, setSeverity] = useState<AdminNoticeSeverity>('warning');
  const [title, setTitle] = useState<string>('Cảnh báo từ Quản trị viên');
  const [message, setMessage] = useState<string>('');
  const [sending, setSending] = useState(false);
  const [busyClientId, setBusyClientId] = useState<string | null>(null);

  const loadOverview = useCallback(async () => {
    setIsLoading(true);
    try {
      const data = await fetchAdminOverview();
      if (data && data.ok) {
        setClients(data.connected_clients);
        setNotices(data.notices);
      } else {
        setClients(
          status.connected_clients.map((c) => ({
            ...c,
            restricted: false,
            warning_count: 0,
          })),
        );
      }
    } finally {
      setIsLoading(false);
    }
  }, [status.connected_clients]);

  useEffect(() => {
    void loadOverview();
  }, [loadOverview]);

  useEffect(() => {
    return onAdminOverviewEvent((ov) => {
      if (Array.isArray(ov.connected_clients)) setClients(ov.connected_clients);
      if (Array.isArray(ov.notices)) setNotices(ov.notices);
    });
  }, []);

  // Keep client list synced if SSE clients_changed updated status.connected_clients
  useEffect(() => {
    if (status.connected_clients.length !== clients.length) {
      void loadOverview();
    }
  }, [status.connected_clients.length]);

  const restrictedCount = clients.filter((c) => c.restricted).length;
  const expiredCount = alerts.expired_items.length;
  const expiringSoonCount = alerts.expiring_soon_items.length;
  const lowStockCount = alerts.low_stock_items.length;

  const handleSendWarning = async (e: FormEvent) => {
    e.preventDefault();
    if (!message.trim()) {
      onNotify('warning', 'Vui lòng nhập nội dung cảnh báo trước khi gửi.');
      return;
    }
    setSending(true);
    try {
      const res = await sendAdminWarning({
        target_client_id: targetClientId,
        severity,
        title: title.trim() || 'Cảnh báo từ Quản trị viên',
        message: message.trim(),
        sender: 'Quản trị viên (Admin)',
      });
      if (res.ok) {
        if (res.overview) {
          setClients(res.overview.connected_clients);
          setNotices(res.overview.notices);
        }
        setMessage('');
        onNotify(
          'success',
          'Đã phát cảnh báo thời gian thực',
          `Đã gửi tới ${res.delivered_count ?? 0} phiên kết nối đang hoạt động.`,
        );
      } else {
        onNotify('error', 'Không gửi được cảnh báo', res.error);
      }
    } finally {
      setSending(false);
    }
  };

  const handleToggleRestrict = async (client: AdminManagedClient) => {
    const nextRestricted = !client.restricted;
    const reason = nextRestricted
      ? 'Admin tạm khóa quyền chỉnh sửa kho (chế độ Chỉ xem).'
      : 'Admin đã mở lại đầy đủ quyền chỉnh sửa kho.';
    setBusyClientId(client.client_id);
    try {
      const res = await restrictClientByAdmin(client.client_id, nextRestricted, reason);
      if (res.ok) {
        if (res.overview) {
          setClients(res.overview.connected_clients);
          setNotices(res.overview.notices);
        }
        onNotify(
          nextRestricted ? 'warning' : 'success',
          nextRestricted
            ? `Đã khóa quyền ghi: ${client.device_name}`
            : `Đã mở khóa quyền ghi: ${client.device_name}`,
          reason,
        );
      } else {
        onNotify('error', 'Không cập nhật được quyền Client', res.error);
      }
    } finally {
      setBusyClientId(null);
    }
  };

  const handleClearHistory = async () => {
    const res = await clearAdminNotices();
    if (res) {
      setNotices(res.notices);
      setClients(res.connected_clients);
      onNotify('info', 'Đã xóa lịch sử cảnh báo Admin');
    }
  };

  return (
    <div className="screen-stack" data-testid="dsk-screen-DSK-08">
      {/* Executive Admin Hero Banner */}
      <section className="lux-hero-banner" aria-label="Cổng Quản trị Admin">
        <div className="lux-hero-left">
          <BrandLogo size={50} />
          <div>
            <div className="lux-hero-eyebrow">
              <Sparkles size={12} />
              <span>Maison FEFO · Đặc quyền Quản trị viên (Admin)</span>
            </div>
            <h1 className="lux-hero-title">Quản lý Người dùng Client &amp; Hệ thống Cảnh báo</h1>
            <p className="lux-hero-desc">
              Giám sát trực tiếp mọi thiết bị gia đình đang truy cập (PC .EXE, Web, Mobile APK), phát{' '}
              <strong style={{ color: '#F5E1A8' }}>Cảnh báo (Warning)</strong> thời gian thực qua SSE,
              bật chế độ <strong style={{ color: '#F5E1A8' }}>Chỉ xem (Khóa quyền ghi)</strong> hoặc ngắt phiên kết nối tức thì.
            </p>
          </div>
        </div>
        <div className="lux-hero-actions">
          <button
            type="button"
            className="btn-lux-gold"
            onClick={() => void loadOverview()}
            disabled={isLoading}
          >
            <RefreshCw size={14} className={isLoading ? 'spin' : undefined} />
            <span>Làm mới danh sách</span>
          </button>
          <button
            type="button"
            className="btn-lux-outline"
            onClick={() => onNavigate('DSK-04')}
          >
            <BellRing size={14} />
            <span>Cảnh báo kho ({alerts.total_alert_badge_count})</span>
          </button>
        </div>
      </section>

      {/* 4 Admin KPI Tiles */}
      <div className="kpi-grid">
        <div className="hairline-card kpi-tile">
          <div className="kpi-top">
            <span className="kpi-label">Client / User đang Online</span>
            <Users size={16} className="kpi-icon-teal" />
          </div>
          <div className="kpi-num kpi-value">{clients.length}</div>
          <div className="kpi-sub">
            <span>PC App (.EXE), Web Client &amp; Mobile APK</span>
          </div>
        </div>

        <div className="hairline-card kpi-tile">
          <div className="kpi-top">
            <span className="kpi-label">Client đang bị hạn chế ghi</span>
            <Lock size={16} className="kpi-icon-amber" />
          </div>
          <div className="kpi-num kpi-value">{restrictedCount}</div>
          <div className="kpi-sub">
            <span>Chỉ xem kho, Server chặn mọi lệnh sửa/xóa</span>
          </div>
        </div>

        <button
          type="button"
          className="hairline-card kpi-tile"
          onClick={() => onNavigate('DSK-04')}
        >
          <div className="kpi-top">
            <span className="kpi-label">Cảnh báo Kho toàn hệ thống</span>
            <AlertOctagon size={16} className="kpi-icon-red" />
          </div>
          <div className="kpi-num kpi-value">{alerts.total_alert_badge_count}</div>
          <div className="kpi-sub">
            <ArrowUpRight size={13} />
            <span>
              Hết hạn: <strong>{expiredCount}</strong> · Cận hạn: <strong>{expiringSoonCount}</strong> · Cạn kho:{' '}
              <strong>{lowStockCount}</strong>
            </span>
          </div>
        </button>

        <div className="hairline-card kpi-tile">
          <div className="kpi-top">
            <span className="kpi-label">Cảnh báo Admin đã phát</span>
            <Megaphone size={16} className="kpi-icon-info" />
          </div>
          <div className="kpi-num kpi-value">{notices.length}</div>
          <div className="kpi-sub">
            <span>Đẩy tức thì qua kênh SSE tới thiết bị đích</span>
          </div>
        </div>
      </div>

      {/* Main 2-Column Admin Management Grid */}
      <div className="admin-split-grid">
        {/* Left: Connected Clients Management Table */}
        <section className="hairline-card panel-card" style={{ minWidth: 0 }}>
          <div className="panel-header">
            <div className="inline-icon-text">
              <Shield size={16} className="text-accent" />
              <h2 className="t-card-title">Danh sách Thiết bị / User đang kết nối ({clients.length})</h2>
            </div>
            <span className="badge badge-info">Quản trị trực tiếp</span>
          </div>

          {clients.length === 0 ? (
            <div className="empty-well">
              Hiện chưa có Client nào (Web / PC .EXE / Mobile APK) đang mở kết nối tới Server.
            </div>
          ) : (
            <div className="table-scroll-x">
              <table className="table-dense">
                <thead>
                  <tr>
                    <th>Thiết bị &amp; Phiên</th>
                    <th>Địa chỉ IP</th>
                    <th>Quyền &amp; Cảnh báo</th>
                    <th className="num-col">Quản trị User</th>
                  </tr>
                </thead>
                <tbody>
                  {clients.map((c) => {
                    const plat = classifyPlatform(c.device_name, c.client_id);
                    const isBusy = busyClientId === c.client_id;
                    return (
                      <tr key={c.client_id}>
                        <td>
                          <div style={{ display: 'flex', alignItems: 'center', gap: 7 }}>
                            {plat.isMobile ? (
                              <Smartphone size={14} className="text-accent" />
                            ) : (
                              <Monitor size={14} className="text-accent" />
                            )}
                            <strong>{c.device_name}</strong>
                          </div>
                          <div className="t-micro mono-num">
                            {plat.label} · {c.client_id} · Vào: {c.connected_at}
                          </div>
                        </td>
                        <td className="mono-num">
                          <div>{c.ip_address}</div>
                          <div className="t-micro">Cuối: {c.last_seen_at}</div>
                        </td>
                        <td>
                          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 5 }}>
                            {c.restricted ? (
                              <span className="badge badge-expired">Chỉ xem (Bị khóa ghi)</span>
                            ) : (
                              <span className="badge badge-fresh">Đầy đủ quyền</span>
                            )}
                            {(c.warning_count ?? 0) > 0 ? (
                              <span className="badge badge-urgent mono-num">
                                {c.warning_count} cảnh báo
                              </span>
                            ) : null}
                          </div>
                        </td>
                        <td className="num-col">
                          <div className="row-actions-inline" style={{ justifyContent: 'flex-end' }}>
                            <button
                              type="button"
                              className="btn btn-secondary btn-sm"
                              onClick={() => {
                                setTargetClientId(c.client_id);
                                setSeverity('warning');
                                setTitle(`Cảnh báo riêng tới ${c.device_name}`);
                                onNotify('info', `Đã chọn đích cảnh báo: ${c.device_name}`);
                              }}
                              title="Chọn thiết bị này để gửi cảnh báo riêng"
                            >
                              <AlertTriangle size={12} />
                              <span>Cảnh báo</span>
                            </button>
                            <button
                              type="button"
                              className={`btn btn-sm ${c.restricted ? 'btn-primary' : 'btn-secondary'}`}
                              disabled={isBusy}
                              onClick={() => void handleToggleRestrict(c)}
                              title={
                                c.restricted
                                  ? 'Mở lại quyền thêm/sửa/xóa cho thiết bị này'
                                  : 'Hạn chế thiết bị này về chế độ Chỉ xem'
                              }
                            >
                              {c.restricted ? <Unlock size={12} /> : <Lock size={12} />}
                              <span>{c.restricted ? 'Mở khóa' : 'Khóa ghi'}</span>
                            </button>
                            <button
                              type="button"
                              className="btn btn-danger btn-sm"
                              onClick={() => {
                                onKickClient(c.client_id);
                                window.setTimeout(() => void loadOverview(), 350);
                              }}
                              title="Ngắt kết nối phiên này khỏi Server"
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

        {/* Right: Real-time Admin Warning / Broadcast Composer */}
        <section className="hairline-card panel-card" style={{ minWidth: 0 }}>
          <div className="panel-header">
            <div className="inline-icon-text">
              <ShieldAlert size={16} style={{ color: '#B45309' }} />
              <h2 className="t-card-title">Phát Cảnh báo (Warning) &amp; Thông báo</h2>
            </div>
          </div>

          <form onSubmit={handleSendWarning} style={{ display: 'flex', flexDirection: 'column', gap: 11 }}>
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
              <label style={{ display: 'flex', flexDirection: 'column', gap: 4, fontSize: 12, fontWeight: 600 }}>
                <span>Đối tượng nhận</span>
                <select
                  value={targetClientId}
                  onChange={(e) => setTargetClientId(e.target.value)}
                  data-testid="admin-warn-target"
                >
                  <option value="ALL">Tất cả Client đang online ({clients.length})</option>
                  {clients.map((c) => (
                    <option key={c.client_id} value={c.client_id}>
                      {c.device_name} ({c.client_id})
                    </option>
                  ))}
                </select>
              </label>

              <label style={{ display: 'flex', flexDirection: 'column', gap: 4, fontSize: 12, fontWeight: 600 }}>
                <span>Mức độ cảnh báo</span>
                <select
                  value={severity}
                  onChange={(e) => setSeverity(e.target.value as AdminNoticeSeverity)}
                  data-testid="admin-warn-severity"
                >
                  <option value="info">Thông báo (Info)</option>
                  <option value="warning">Cảnh báo (Warning)</option>
                  <option value="urgent">Khẩn cấp (Urgent)</option>
                </select>
              </label>
            </div>

            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
              {QUICK_WARNING_TEMPLATES.map((tpl) => (
                <button
                  key={tpl.label}
                  type="button"
                  className="recipe-filter-pill"
                  onClick={() => {
                    setSeverity(tpl.severity);
                    setTitle(tpl.title);
                    setMessage(tpl.message);
                  }}
                >
                  + {tpl.label}
                </button>
              ))}
            </div>

            <label style={{ display: 'flex', flexDirection: 'column', gap: 4, fontSize: 12, fontWeight: 600 }}>
              <span>Tiêu đề cảnh báo</span>
              <input
                type="text"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="VD: Cảnh báo từ Quản trị viên"
                maxLength={120}
              />
            </label>

            <label style={{ display: 'flex', flexDirection: 'column', gap: 4, fontSize: 12, fontWeight: 600 }}>
              <span>Nội dung hiển thị ngay trên màn hình User</span>
              <textarea
                rows={3}
                value={message}
                onChange={(e) => setMessage(e.target.value)}
                placeholder="Nhập thông điệp cảnh báo gửi ngay tới màn hình máy tính & điện thoại của người dùng..."
                maxLength={400}
                data-testid="admin-warn-message"
              />
            </label>

            <button
              type="submit"
              className="btn btn-primary"
              disabled={sending || !message.trim()}
              data-testid="admin-warn-submit"
              style={{ height: 38 }}
            >
              <Send size={14} />
              <span>{sending ? 'Đang phát cảnh báo...' : 'Gửi Cảnh báo ngay qua SSE'}</span>
            </button>
          </form>
        </section>
      </div>

      {/* Admin Warning & Action History */}
      <section className="hairline-card panel-card">
        <div className="panel-header">
          <div className="inline-icon-text">
            <BellRing size={16} className="text-accent" />
            <h2 className="t-card-title">Nhật ký Cảnh báo &amp; Hành động Admin ({notices.length})</h2>
          </div>
          {notices.length > 0 ? (
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => void handleClearHistory()}>
              <Trash2 size={12} />
              <span>Xóa lịch sử</span>
            </button>
          ) : null}
        </div>

        {notices.length === 0 ? (
          <div className="empty-well">
            Chưa có cảnh báo nào được phát trong phiên Server hiện tại.
          </div>
        ) : (
          <div className="admin-notices-list">
            {notices.map((n) => (
              <div key={n.id} className={`admin-notice-row is-${n.severity}`}>
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 7 }}>
                    {n.severity === 'urgent' ? (
                      <AlertOctagon size={14} className="text-danger-strong" />
                    ) : n.severity === 'info' ? (
                      <Info size={14} className="text-accent" />
                    ) : (
                      <AlertTriangle size={14} style={{ color: '#B45309' }} />
                    )}
                    <strong>{n.title}</strong>
                    <span
                      className={`badge ${
                        n.severity === 'urgent'
                          ? 'badge-expired'
                          : n.severity === 'info'
                            ? 'badge-info'
                            : 'badge-urgent'
                      }`}
                    >
                      {n.severity === 'urgent' ? 'Khẩn cấp' : n.severity === 'info' ? 'Thông báo' : 'Cảnh báo'}
                    </span>
                  </div>
                  <span className="t-micro mono-num">
                    {n.target_device_name} · {n.timestamp}
                  </span>
                </div>
                <p className="t-meta" style={{ margin: '4px 0 0', color: 'var(--text-primary)' }}>
                  {n.message}
                </p>
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
