import { useEffect, useState, type ReactNode } from 'react';
import {
  AlertTriangle,
  Bell,
  Clock,
  Database,
  Flame,
  FolderCog,
  History,
  LayoutDashboard,
  Lock,
  LogOut,
  Menu,
  Minus,
  Package,
  Plus,
  Radio,
  RefreshCw,
  RotateCcw,
  Server,
  Settings,
  Shield,
  Users,
  X,
  PanelBottomClose,
} from 'lucide-react';
import type { AdminNotice, ServerStatusSnapshot } from '@food-mgmt/shared-sim';
import type { AppRoleMode } from '../domain/app-role-mode';
import { isLivePythonRuntime } from '../domain/app-role-mode';
import type { DesktopScreenId } from '../state/useDesktopServer';
import { BrandLogo } from './BrandLogo';

interface WindowShellProps {
  roleMode?: AppRoleMode;
  status: ServerStatusSnapshot;
  activeScreen: DesktopScreenId;
  sidebarCollapsed: boolean;
  trayPopoverOpen: boolean;
  dbErrorMessage: string | null;
  onToggleSidebar: () => void;
  onNavigate: (screen: DesktopScreenId) => void;
  onShiftDate: (deltaDays?: number, targetDate?: string | null, reset?: boolean) => void;
  onQuickAddFood?: () => void;
  onQuickRefresh?: () => void;
  onMinimizeToTray: () => void;
  onToggleTrayPopover: () => void;
  onRecoverDb: () => void;
  onReconnectClient?: () => void;
  onAdminLogout?: () => void;
  drawer?: ReactNode;
  children: ReactNode;
}

interface NavItemDef {
  id: DesktopScreenId;
  label: string;
  group: 'main' | 'admin';
  icon: typeof LayoutDashboard;
}

const COMBINED_NAV_ITEMS: NavItemDef[] = [
  { id: 'DSK-01', label: 'Tổng quan & Server', group: 'main', icon: LayoutDashboard },
  { id: 'DSK-02', label: 'Đề xuất FEFO', group: 'main', icon: Flame },
  { id: 'DSK-03', label: 'Kho thực phẩm', group: 'main', icon: Package },
  { id: 'DSK-04', label: 'Trung tâm Cảnh báo', group: 'main', icon: Bell },
  { id: 'DSK-05', label: 'Nhật ký kho', group: 'main', icon: History },
  { id: 'DSK-06', label: 'Danh mục & Công thức', group: 'admin', icon: FolderCog },
  { id: 'DSK-07', label: 'Cài đặt hệ thống', group: 'admin', icon: Settings },
];

const WEB_CLIENT_NAV_ITEMS: NavItemDef[] = [
  { id: 'DSK-01', label: 'Tổng quan Kho bếp', group: 'main', icon: LayoutDashboard },
  { id: 'DSK-02', label: 'Đề xuất FEFO & Món', group: 'main', icon: Flame },
  { id: 'DSK-03', label: 'Kho thực phẩm', group: 'main', icon: Package },
  { id: 'DSK-04', label: 'Cảnh báo & Đi chợ', group: 'main', icon: Bell },
  { id: 'DSK-05', label: 'Nhật ký kho', group: 'main', icon: History },
  { id: 'DSK-06', label: 'Danh mục & Công thức', group: 'admin', icon: FolderCog },
];

const SERVER_CONSOLE_NAV_ITEMS: NavItemDef[] = [
  { id: 'DSK-01', label: 'Giám sát Server & Clients', group: 'main', icon: Server },
  { id: 'DSK-05', label: 'Nhật ký Giao dịch (Audit)', group: 'main', icon: History },
  { id: 'DSK-07', label: 'Cài đặt & CSDL SQLite', group: 'main', icon: Settings },
];

const ADMIN_CONSOLE_NAV_ITEMS: NavItemDef[] = [
  { id: 'DSK-01', label: 'Tổng quan Kho bếp', group: 'main', icon: LayoutDashboard },
  { id: 'DSK-02', label: 'Đề xuất FEFO & Món', group: 'main', icon: Flame },
  { id: 'DSK-03', label: 'Kho thực phẩm', group: 'main', icon: Package },
  { id: 'DSK-04', label: 'Cảnh báo & Đi chợ', group: 'main', icon: Bell },
  { id: 'DSK-05', label: 'Nhật ký kho', group: 'main', icon: History },
  { id: 'DSK-06', label: 'Danh mục & Công thức', group: 'main', icon: FolderCog },
  { id: 'DSK-08', label: 'Quản trị Client & Cảnh báo', group: 'admin', icon: Shield },
  { id: 'DSK-07', label: 'Cài đặt hệ thống', group: 'admin', icon: Settings },
];

export function WindowShell({
  roleMode = 'combined-test',
  status,
  activeScreen,
  sidebarCollapsed,
  trayPopoverOpen,
  dbErrorMessage,
  onToggleSidebar,
  onNavigate,
  onShiftDate,
  onQuickAddFood,
  onQuickRefresh,
  onMinimizeToTray,
  onToggleTrayPopover,
  onRecoverDb,
  onReconnectClient,
  onAdminLogout,
  drawer,
  children,
}: WindowShellProps) {
  const isWebClient = roleMode === 'web-client';
  const isServerConsole = roleMode === 'server-console';
  const isAdminConsole = roleMode === 'admin-console';
  const isLiveRuntime = isLivePythonRuntime();
  const [showTimeTools, setShowTimeTools] = useState<boolean>(() => !isLiveRuntime);
  const [adminNotice, setAdminNotice] = useState<AdminNotice | null>(null);
  const [restrictedInfo, setRestrictedInfo] = useState<{ restricted: boolean; reason: string } | null>(null);
  const [liveClock, setLiveClock] = useState<string>(() => {
    try {
      return new Intl.DateTimeFormat('vi-VN', {
        timeZone: status.system_config.timezone || 'Asia/Ho_Chi_Minh',
        hour: '2-digit',
        minute: '2-digit',
        second: '2-digit',
        day: '2-digit',
        month: '2-digit',
        year: 'numeric',
        hour12: false,
      }).format(new Date());
    } catch {
      return new Date().toLocaleString('vi-VN');
    }
  });

  useEffect(() => {
    if (!isLiveRuntime) return;
    const formatNow = () => {
      try {
        return new Intl.DateTimeFormat('vi-VN', {
          timeZone: status.system_config.timezone || 'Asia/Ho_Chi_Minh',
          hour: '2-digit',
          minute: '2-digit',
          second: '2-digit',
          day: '2-digit',
          month: '2-digit',
          year: 'numeric',
          hour12: false,
        }).format(new Date());
      } catch {
        return new Date().toLocaleString('vi-VN');
      }
    };
    setLiveClock(formatNow());
    const timer = window.setInterval(() => {
      setLiveClock(formatNow());
    }, 1000);
    return () => window.clearInterval(timer);
  }, [isLiveRuntime, status.system_config.timezone]);

  useEffect(() => {
    if (!isWebClient) return;
    const onNotice = (event: Event) => {
      const detail = (event as CustomEvent<AdminNotice>).detail;
      if (detail && detail.message) {
        setAdminNotice(detail);
      }
    };
    const onRestrict = (event: Event) => {
      const detail = (event as CustomEvent<{ restricted: boolean; reason: string }>).detail;
      if (!detail || !detail.restricted) {
        setRestrictedInfo(null);
      } else {
        setRestrictedInfo({ restricted: true, reason: detail.reason || '' });
      }
    };
    window.addEventListener('fefo:admin-notice', onNotice);
    window.addEventListener('fefo:client-restriction', onRestrict);
    return () => {
      window.removeEventListener('fefo:admin-notice', onNotice);
      window.removeEventListener('fefo:client-restriction', onRestrict);
    };
  }, [isWebClient]);

  const activeClients = status.connected_clients.filter((c) => c.status === 'Connected').length;
  const alertCount = status.alerts_summary.total_alert_badge_count;
  const serverRunning = status.runtime.server_running;
  const dbHealthy = status.runtime.db_healthy;
  const isSimulated = status.system_config.use_simulated_date;

  const navSource = isWebClient
    ? WEB_CLIENT_NAV_ITEMS
    : isAdminConsole
      ? ADMIN_CONSOLE_NAV_ITEMS
      : isServerConsole
        ? SERVER_CONSOLE_NAV_ITEMS
        : COMBINED_NAV_ITEMS;
  const mainNav = navSource.filter((i) => i.group === 'main');
  const adminNav = navSource.filter((i) => i.group === 'admin');

  if (isServerConsole) {
    return (
      <div className="server-trace-fullscreen-shell" data-testid="dsk-server-fullscreen-shell">
        {!dbHealthy || dbErrorMessage ? (
          <div className="global-db-error-banner" role="alert" data-testid="dsk-db-error-banner" style={{ margin: '10px 14px 0' }}>
            <div className="inline-icon-text">
              <AlertTriangle size={16} />
              <div>
                <strong>Lỗi kết nối CSDL SQLite (food_management):</strong>{' '}
                {dbErrorMessage || 'Dịch vụ CSDL đang ngoại tuyến.'}
              </div>
            </div>
            <button type="button" className="btn btn-secondary btn-sm" onClick={onRecoverDb}>
              Kết nối lại CSDL
            </button>
          </div>
        ) : null}
        <main className="server-trace-fullscreen-main">{children}</main>
      </div>
    );
  }

  return (
    <div className="desktop-window-frame">
      {/* 1. Title Bar (36px) */}
      <header className="wb-titlebar">
        <div className="wb-titlebar-left">
          <button
            type="button"
            className="wb-chrome-icon-btn"
            onClick={onToggleSidebar}
            title="Thu gọn / Mở rộng Sidebar (Ctrl+B)"
            aria-label="Thu gọn hoặc mở rộng thanh điều hướng"
            data-testid="dsk-sidebar-toggle"
          >
            <Menu size={16} />
          </button>
          <div className="wb-brand-inline">
            <BrandLogo size={26} />
            <div className="wb-brand-title-stack">
              <span className="wb-app-name">
                {isWebClient
                  ? 'Maison FEFO — Kho Bếp Gia Đình'
                  : isAdminConsole
                    ? 'Maison FEFO — Admin Console'
                    : isServerConsole
                      ? 'Maison FEFO — Quản trị Máy chủ'
                      : 'Maison FEFO — Quản lý Thực phẩm'}
              </span>
              <span className="wb-app-tagline">
                {isAdminConsole
                  ? 'Full User + Quản trị Client & Cảnh báo (TCP :9000)'
                  : isServerConsole
                    ? 'Pure TCP Socket (:9000) & Telemetry Console'
                    : 'Tinh hoa Quản trị Kho Bếp'}
              </span>
            </div>
          </div>
          <span className="wb-prototype-pill" data-testid="dsk-prototype-badge">
            {isWebClient
              ? `TCP Socket LAN · ${status.system_config.server_ip}:${status.system_config.server_port}`
              : isAdminConsole
                ? `ADMIN CONSOLE · TCP :${status.system_config.server_port} · ${activeClients} Clients`
                : `TCP :${status.system_config.server_port} · UDP :9001 • SQLite 3NF (WAL)`}
          </span>
        </div>

        <div className="wb-titlebar-right">
          {isWebClient ? (
            <>
              <button
                type="button"
                className={`wb-listener-pill ${serverRunning && !status.kicked_message ? 'is-running' : 'is-stopped'}`}
                onClick={status.kicked_message || !serverRunning ? onReconnectClient : onQuickRefresh}
                title={
                  status.kicked_message || !serverRunning
                    ? 'Đã ngắt kết nối — Bấm để kết nối lại với TCP Server'
                    : 'Trạng thái kết nối tới TCP Server — Bấm để làm mới'
                }
                data-testid="dsk-listener-pill"
              >
                <span className={`status-dot ${serverRunning && !status.kicked_message ? 'dot-live' : 'dot-stopped'}`} />
                <span className="mono-num">
                  {status.kicked_message
                    ? 'Đã bị ngắt kết nối'
                    : serverRunning
                      ? `TCP Connected :${status.system_config.server_port}`
                      : 'Server tạm dừng'}
                </span>
              </button>
            </>
          ) : (
            <>
              <button
                type="button"
                className={`wb-listener-pill ${serverRunning ? 'is-running' : 'is-stopped'}`}
                onClick={() => onNavigate('DSK-01')}
                title="Đi tới bảng giám sát TCP Socket Server"
                data-testid="dsk-listener-pill"
              >
                <span className={`status-dot ${serverRunning ? 'dot-live' : 'dot-stopped'}`} />
                <span className="mono-num">
                  {serverRunning
                    ? `Listening :${status.system_config.server_port} | ${activeClients} Clients`
                    : 'Server Stopped'}
                </span>
              </button>

              <button
                type="button"
                className="wb-chrome-icon-btn"
                onClick={() => onNavigate(isAdminConsole ? 'DSK-08' : 'DSK-07')}
                title={isAdminConsole ? 'Quản trị Client & Cảnh báo' : 'Cài đặt hệ thống (Ctrl+,)'}
                aria-label={isAdminConsole ? 'Mở quản trị Client' : 'Mở cài đặt hệ thống'}
              >
                {isAdminConsole ? <Shield size={15} /> : <Settings size={15} />}
              </button>

              {isAdminConsole && onAdminLogout ? (
                <button
                  type="button"
                  className="wb-chrome-icon-btn"
                  onClick={onAdminLogout}
                  title="Khóa phiên Admin"
                  aria-label="Khóa phiên Admin"
                  data-testid="dsk-admin-logout-btn"
                >
                  <LogOut size={15} />
                </button>
              ) : null}

              <button
                type="button"
                className="wb-chrome-icon-btn"
                onClick={onMinimizeToTray}
                title="Thu gọn xuống Khay hệ thống (chạy nền)"
                aria-label="Thu gọn cửa sổ xuống khay hệ thống"
                data-testid="dsk-minimize-tray-btn"
              >
                <Minus size={15} />
              </button>
            </>
          )}
        </div>
      </header>

      {/* 2. System Time & Quick Action Bar */}
      <div className="wb-simbar" role="region" aria-label="Thanh thời gian hệ thống và thao tác nhanh">
        <div className="simbar-left">
          {isLiveRuntime ? (
            <>
              <span className="inline-icon-text t-meta" title={`Múi giờ: ${status.system_config.timezone}`}>
                <Clock size={14} />
                <span>Giờ thực:</span>
                <strong className="mono-num" style={{ color: 'var(--text-primary)' }}>
                  {liveClock}
                </strong>
              </span>
              <span className="simbar-divider" aria-hidden="true" />
            </>
          ) : (
            <>
              <span className="inline-icon-text t-meta">
                <Clock size={14} />
                <span>Múi giờ:</span>
                <strong className="mono-num">{status.system_config.timezone}</strong>
              </span>
              <span className="simbar-divider" aria-hidden="true" />
            </>
          )}
          <span className="inline-icon-text">
            <span className="t-meta">{isLiveRuntime ? 'Mốc FEFO:' : 'Ngày hệ thống:'}</span>
            <strong className="mono-num sim-date-value" data-testid="dsk-sim-effective-date">
              {status.effective_date}
            </strong>
            {showTimeTools && !isWebClient ? (
              <span className={`badge ${isSimulated ? 'badge-urgent' : 'badge-fresh'}`}>
                {isSimulated ? 'Đang mô phỏng' : 'Ngày thực tế'}
              </span>
            ) : null}
          </span>
        </div>

        <div className="simbar-controls">
          {!isServerConsole && onQuickAddFood ? (
            <button
              type="button"
              className="btn btn-primary btn-sm"
              onClick={onQuickAddFood}
              title="Thêm thực phẩm mới (Alt+N)"
              data-testid="dsk-topbar-add-food"
            >
              <Plus size={13} />
              <span>Thêm thực phẩm</span>
            </button>
          ) : null}
          {onQuickRefresh ? (
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={onQuickRefresh}
              title="Làm mới dữ liệu từ SQLite (Alt+R)"
              data-testid="dsk-topbar-refresh"
            >
              <RefreshCw size={13} />
              <span>Làm mới</span>
            </button>
          ) : null}
          {!isWebClient ? (
            <button
              type="button"
              className={`btn btn-sm ${showTimeTools ? 'btn-primary' : 'btn-secondary'}`}
              onClick={() => setShowTimeTools((prev) => !prev)}
              title="Mở/Ẩn thanh điều chỉnh mốc ngày FEFO"
              data-testid="dsk-toggle-time-tools"
            >
              <Clock size={13} />
              <span>{showTimeTools ? 'Ẩn mốc ngày' : 'Mốc ngày'}</span>
            </button>
          ) : null}

          {!isWebClient && showTimeTools ? (
            <>
              <span className="simbar-divider" aria-hidden="true" />
              <button
                type="button"
                className="btn btn-secondary btn-sm mono-num"
                onClick={() => onShiftDate(-1)}
                data-testid="dsk-sim-minus-1d"
              >
                -1d
              </button>
              <button
                type="button"
                className="btn btn-secondary btn-sm mono-num"
                onClick={() => onShiftDate(1)}
                data-testid="dsk-sim-plus-1d"
              >
                +1d
              </button>
              <button
                type="button"
                className="btn btn-secondary btn-sm mono-num"
                onClick={() => onShiftDate(3)}
                data-testid="dsk-sim-plus-3d"
              >
                +3d
              </button>
              <button
                type="button"
                className="btn btn-secondary btn-sm mono-num"
                onClick={() => onShiftDate(7)}
                data-testid="dsk-sim-plus-7d"
              >
                +7d
              </button>
              <input
                type="date"
                aria-label="Chọn ngày hệ thống tùy chỉnh"
                className="sim-date-input mono-num"
                value={status.effective_date}
                onChange={(e) => {
                  if (e.target.value) {
                    onShiftDate(undefined, e.target.value, false);
                  }
                }}
                data-testid="dsk-sim-date-input"
              />
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => onShiftDate(undefined, undefined, true)}
                title="Khôi phục mốc ngày mặc định"
                data-testid="dsk-sim-reset"
              >
                <RotateCcw size={13} />
                <span>Reset</span>
              </button>
              <button
                type="button"
                className={`btn btn-sm ${!isSimulated ? 'btn-primary' : 'btn-secondary'}`}
                onClick={() =>
                  isSimulated
                    ? onShiftDate(undefined, null, false)
                    : onShiftDate(undefined, status.system_config.simulated_date, false)
                }
                data-testid="dsk-sim-realtime-toggle"
              >
                {isSimulated ? 'Ngày thực' : 'Ngày mốc'}
              </button>
            </>
          ) : null}
        </div>
      </div>

      {/* 3. Main Body Split: Sidebar | Workspace | Drawer */}
      <div className="wb-body">
        <nav
          className={`wb-sidebar ${sidebarCollapsed ? 'is-collapsed' : ''}`}
          aria-label="Điều hướng màn hình Desktop Server"
        >
          <div className="sidebar-crest-card">
            <BrandLogo size={sidebarCollapsed ? 32 : 36} />
            {!sidebarCollapsed ? (
              <div className="sidebar-crest-text">
                <span className="sidebar-crest-title">Maison FEFO</span>
                <span className="sidebar-crest-sub">
                  {isAdminConsole
                    ? 'Cổng Quản trị Admin'
                    : isServerConsole
                      ? 'Trung tâm Điều phối'
                      : 'Bếp Gia Đình Thông Minh'}
                </span>
              </div>
            ) : null}
          </div>

          <div className="sidebar-section">
            {mainNav.map((item) => {
              const Icon = item.icon;
              const isActive = activeScreen === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  className={`sidebar-nav-btn ${isActive ? 'is-active' : ''}`}
                  onClick={() => onNavigate(item.id)}
                  title={sidebarCollapsed ? item.label : undefined}
                  data-testid={`dsk-nav-${item.id}`}
                >
                  <Icon size={18} className="nav-icon" />
                  {!sidebarCollapsed ? <span className="nav-label">{item.label}</span> : null}
                  {item.id === 'DSK-04' && alertCount > 0 ? (
                    <span
                      className="nav-alert-badge mono-num"
                      data-testid="dsk-nav-alert-badge"
                    >
                      {alertCount}
                    </span>
                  ) : null}
                </button>
              );
            })}
          </div>

          {adminNav.length > 0 ? (
            <>
              <div className="sidebar-group-heading">
                {!sidebarCollapsed ? (
                  <span>{isWebClient ? 'Danh mục' : 'Quản trị'}</span>
                ) : (
                  <span aria-hidden="true">•••</span>
                )}
              </div>

              <div className="sidebar-section">
                {adminNav.map((item) => {
                  const Icon = item.icon;
                  const isActive = activeScreen === item.id;
                  return (
                    <button
                      key={item.id}
                      type="button"
                      className={`sidebar-nav-btn ${isActive ? 'is-active' : ''}`}
                      onClick={() => onNavigate(item.id)}
                      title={sidebarCollapsed ? item.label : undefined}
                      data-testid={`dsk-nav-${item.id}`}
                    >
                      <Icon size={18} className="nav-icon" />
                      {!sidebarCollapsed ? <span className="nav-label">{item.label}</span> : null}
                    </button>
                  );
                })}
              </div>
            </>
          ) : null}

          {!sidebarCollapsed ? (
            <div className="sidebar-footer-hints">
              {!isServerConsole ? (
                <button
                  type="button"
                  className="hint-line"
                  style={{ background: 'transparent', border: 'none', padding: 0, cursor: 'pointer', color: 'inherit', width: '100%', textAlign: 'left' }}
                  onClick={onQuickAddFood}
                  title="Bấm hoặc nhấn Alt+N để thêm thực phẩm mới"
                >
                  <kbd>Alt+N</kbd> <span>Thêm thực phẩm</span>
                </button>
              ) : null}
              <button
                type="button"
                className="hint-line"
                style={{ background: 'transparent', border: 'none', padding: 0, cursor: 'pointer', color: 'inherit', width: '100%', textAlign: 'left' }}
                onClick={onQuickRefresh}
                title="Bấm hoặc nhấn Alt+R để làm mới dữ liệu"
              >
                <kbd>Alt+R</kbd> <span>Làm mới dữ liệu</span>
              </button>
              <button
                type="button"
                className="hint-line"
                style={{ background: 'transparent', border: 'none', padding: 0, cursor: 'pointer', color: 'inherit', width: '100%', textAlign: 'left' }}
                onClick={onToggleSidebar}
                title="Bấm hoặc nhấn Ctrl+B để ẩn/hiện Sidebar"
              >
                <kbd>Ctrl+B</kbd> <span>Ẩn/Hiện Sidebar</span>
              </button>
            </div>
          ) : null}
        </nav>

        <main className="wb-workspace">
          {isWebClient && adminNotice ? (
            <div
              className={`global-admin-notice-banner is-${adminNotice.severity || 'warning'}`}
              role="alert"
              data-testid="dsk-client-admin-notice"
            >
              <div className="inline-icon-text">
                <Bell size={16} />
                <div>
                  <strong>{adminNotice.title || 'Thông báo từ Admin'}:</strong>{' '}
                  {adminNotice.message}
                  {adminNotice.created_at ? (
                    <span className="t-micro mono-num" style={{ marginLeft: 8, opacity: 0.8 }}>
                      ({adminNotice.created_at.slice(11)})
                    </span>
                  ) : null}
                </div>
              </div>
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                onClick={() => setAdminNotice(null)}
                aria-label="Đóng thông báo từ Admin"
              >
                <X size={14} />
              </button>
            </div>
          ) : null}
          {isWebClient && restrictedInfo?.restricted ? (
            <div className="global-db-error-banner" role="alert" data-testid="dsk-client-restricted-banner">
              <div className="inline-icon-text">
                <Lock size={16} />
                <div>
                  <strong>Chế độ Chỉ đọc từ Admin:</strong>{' '}
                  {restrictedInfo.reason || 'Admin đang tạm khóa thao tác ghi trên thiết bị này.'}
                </div>
              </div>
            </div>
          ) : null}
          {isWebClient && (status.kicked_message || !serverRunning) ? (
            <div className="global-db-error-banner" role="alert" data-testid="dsk-client-disconnected-banner">
              <div className="inline-icon-text">
                <AlertTriangle size={16} />
                <div>
                  <strong>
                    {status.kicked_message ? 'Phiên kết nối đã bị ngắt:' : 'Server đang tạm dừng:'}
                  </strong>{' '}
                  {status.kicked_message ||
                    'TCP Server (:9000) đang tạm dừng từ Server Console — mọi thao tác kho đang bị khóa.'}
                </div>
              </div>
              {onReconnectClient ? (
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  onClick={onReconnectClient}
                >
                  Kết nối lại
                </button>
              ) : null}
            </div>
          ) : null}
          {!dbHealthy || dbErrorMessage ? (
            <div className="global-db-error-banner" role="alert" data-testid="dsk-db-error-banner">
              <div className="inline-icon-text">
                <AlertTriangle size={16} />
                <div>
                  <strong>Lỗi kết nối CSDL SQLite (food_management):</strong>{' '}
                  {dbErrorMessage || 'Dịch vụ CSDL đang ngoại tuyến — mọi thao tác kho bị khóa.'}
                </div>
              </div>
              {isWebClient ? (
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  onClick={onQuickRefresh}
                >
                  Thử tải lại
                </button>
              ) : (
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  onClick={onRecoverDb}
                >
                  Kết nối lại CSDL
                </button>
              )}
            </div>
          ) : null}
          {children}
        </main>

        {drawer}
      </div>

      {/* 4. Bottom Status Bar (26px) */}
      <footer className="wb-statusbar">
        {isWebClient ? (
          <>
            <div className="statusbar-left">
              <span
                className={`statusbar-item ${serverRunning && dbHealthy ? 'is-healthy' : 'is-error'}`}
                data-testid="dsk-statusbar-db"
              >
                <Radio size={12} />
                <span className="mono-num">
                  Server: {status.system_config.server_ip}:{status.system_config.server_port} (
                  {serverRunning && dbHealthy ? 'Online' : 'Offline'})
                </span>
              </span>
              <span className="statusbar-sep" aria-hidden="true" />
              <button
                type="button"
                className={`statusbar-btn ${alertCount > 0 ? 'has-alerts' : ''}`}
                onClick={() => onNavigate('DSK-04')}
                data-testid="dsk-statusbar-alerts"
              >
                <Bell size={12} />
                <span className="mono-num">Cảnh báo: {alertCount}</span>
              </button>
            </div>

            <div className="statusbar-right">
              <span className="statusbar-item">
                <span>Desktop Client (PC) · TCP Push (:9000)</span>
              </span>
            </div>
          </>
        ) : (
          <>
            <div className="statusbar-left">
              <span
                className={`statusbar-item ${dbHealthy ? 'is-healthy' : 'is-error'}`}
                data-testid="dsk-statusbar-db"
              >
                <Database size={12} />
                <span>
                  DB:{' '}
                  {dbHealthy
                    ? status.server_version.includes('python-sqlite')
                      ? 'SQLite 3NF Connected (WAL)'
                      : 'SQLite 3NF Ready'
                    : 'SQLite Disconnected'}
                </span>
              </span>
              <span className="statusbar-sep" aria-hidden="true" />
              <span className="statusbar-item" data-testid="dsk-statusbar-clients">
                <Users size={12} />
                <span className="mono-num">Connected Clients: {activeClients}</span>
              </span>
              <span className="statusbar-sep" aria-hidden="true" />
              <button
                type="button"
                className={`statusbar-btn ${alertCount > 0 ? 'has-alerts' : ''}`}
                onClick={() => onNavigate('DSK-04')}
                data-testid="dsk-statusbar-alerts"
              >
                <Bell size={12} />
                <span className="mono-num">Cảnh báo: {alertCount}</span>
              </button>
            </div>

            <div className="statusbar-right">
              <button
                type="button"
                className={`statusbar-btn ${trayPopoverOpen ? 'is-active' : ''}`}
                onClick={onToggleTrayPopover}
                data-testid="dsk-tray-toggle-btn"
              >
                <Radio size={12} />
                <span>Khay hệ thống</span>
              </button>
              <span className="statusbar-sep" aria-hidden="true" />
              <button
                type="button"
                className="statusbar-btn"
                onClick={onMinimizeToTray}
              >
                <PanelBottomClose size={12} />
                <span>Thu gọn Tray</span>
              </button>
            </div>
          </>
        )}
      </footer>
    </div>
  );
}
