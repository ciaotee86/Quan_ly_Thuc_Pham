import '@testing-library/jest-dom/vitest';
import { fireEvent, screen, waitFor } from '@testing-library/dom';
import { createRequire } from 'node:module';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { AlertsSummary, ServerStatusSnapshot } from '@food-mgmt/shared-sim';

// Stub third-party lucide-react SVG icon wrappers so they emit elements using the active
// workspace React 18 instance instead of root hoisted React 19 (npm workspace peer split).
vi.mock('lucide-react', async () => {
  const actual = await vi.importActual<Record<string, unknown>>('lucide-react');
  const stubbed: Record<string, unknown> = {};
  for (const key of Object.keys(actual)) {
    if (key === '__esModule' || key === 'default') continue;
    stubbed[key] = (props: Record<string, unknown>) => {
      const r = (globalThis as Record<string, { createElement: (...args: unknown[]) => unknown }>)
        .React;
      return r
        ? r.createElement('svg', {
            'data-lucide': key,
            'aria-hidden': props?.['aria-hidden'] ?? true,
          })
        : null;
    };
  }
  return stubbed;
});

const req = createRequire(import.meta.url);
const rootDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');

interface WorkspaceMounted {
  unmount: () => void;
}

function mountWorkspaceApp(
  workspaceDir: 'mobile-client' | 'desktop-server',
  Component: unknown,
  props?: Record<string, unknown>,
): WorkspaceMounted {
  const wsReact = req(path.join(rootDir, workspaceDir, 'node_modules', 'react'));
  const wsReactDomClient = req(
    path.join(rootDir, workspaceDir, 'node_modules', 'react-dom', 'client'),
  );
  const wsTestUtils = req(
    path.join(rootDir, workspaceDir, 'node_modules', 'react-dom', 'test-utils'),
  );

  // Align classic JSX React global with the workspace's React 18 instance
  (globalThis as Record<string, unknown>).React = wsReact;
  (globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = true;

  const container = document.createElement('div');
  document.body.appendChild(container);
  let root: { render: (el: unknown) => void; unmount: () => void } | null = null;

  wsTestUtils.act(() => {
    root = wsReactDomClient.createRoot(container);
    root!.render(wsReact.createElement(Component, props ?? null));
  });

  return {
    unmount: () => {
      if (root) {
        wsTestUtils.act(() => {
          root!.unmount();
        });
      }
      container.remove();
    },
  };
}

describe('UI DOM Integration Flows (Mobile & Desktop)', () => {
  let activeMount: WorkspaceMounted | null = null;

  beforeEach(() => {
    vi.resetModules();
    if (typeof globalThis.localStorage?.clear !== 'function') {
      const store = new Map<string, string>();
      const memoryStorage: Storage = {
        get length() {
          return store.size;
        },
        clear: () => store.clear(),
        getItem: (key: string) => store.get(String(key)) ?? null,
        key: (index: number) => Array.from(store.keys())[index] ?? null,
        removeItem: (key: string) => {
          store.delete(String(key));
        },
        setItem: (key: string, value: string) => {
          store.set(String(key), String(value));
        },
      };
      Object.defineProperty(globalThis, 'localStorage', {
        value: memoryStorage,
        configurable: true,
        writable: true,
      });
      if (typeof window !== 'undefined') {
        Object.defineProperty(window, 'localStorage', {
          value: memoryStorage,
          configurable: true,
          writable: true,
        });
      }
    }
    localStorage.clear();
    if (typeof Element !== 'undefined' && !Element.prototype.scrollIntoView) {
      Element.prototype.scrollIntoView = () => {};
    }
  });

  afterEach(() => {
    activeMount?.unmount();
    activeMount = null;
  });

  it('preserves user-typed MOB-06 form values on NETWORK_DROP and succeeds on retry', async () => {
    const sharedSim = await import('@food-mgmt/shared-sim');
    const transport = sharedSim.getSharedMobileClientTransport();
    transport.getLocalServerNode().setSimulatedLatencyMs(0);
    transport.setSimulatedLatencyMs(0);

    const { App: MobileApp } = await import('@food-mgmt/mobile-client/App');
    activeMount = mountWorkspaceApp('mobile-client', MobileApp);

    // 1. Pair at MOB-00 with valid defaults
    expect(await screen.findByTestId('mob-screen-MOB-00')).toBeInTheDocument();
    fireEvent.click(screen.getByTestId('mob-connect-submit'));

    // 2. Arrive at MOB-01 FEFO home
    expect(await screen.findByTestId('mob-screen-MOB-01')).toBeInTheDocument();
    expect(await screen.findByTestId('mob-fefo-card-3')).toBeInTheDocument();

    // 3. Open MOB-06 Manual Add Form via FAB
    fireEvent.click(screen.getByTestId('mob-fab-add'));
    fireEvent.click(await screen.findByTestId('mob-fab-manual-add'));
    expect(await screen.findByTestId('mob-screen-MOB-06')).toBeInTheDocument();

    // 4. Fill user values across fields
    fireEvent.change(screen.getByTestId('mob-form-food-code'), { target: { value: 'TP099' } });
    fireEvent.change(screen.getByTestId('mob-form-food-name'), {
      target: { value: 'Bơ lạt Anchor QA' },
    });
    fireEvent.change(screen.getByTestId('mob-form-quantity'), { target: { value: '2.5' } });
    fireEvent.change(screen.getByTestId('mob-form-note'), {
      target: { value: 'Giữ nguyên trường khi mất mạng' },
    });

    // 5. Inject one-shot NETWORK_DROP right before submitting
    transport.setClientFaultOverride('NETWORK_DROP');
    fireEvent.click(screen.getByTestId('mob-form-submit-btn'));

    // 6. Verify error banner appears AND all user-entered draft inputs remain preserved
    const netError = await screen.findByTestId('mob-form-network-error');
    expect(netError).toHaveTextContent('Chưa lưu được — Dữ liệu biểu mẫu đã được giữ nguyên');
    expect(screen.getByTestId('mob-form-food-code')).toHaveValue('TP099');
    expect(screen.getByTestId('mob-form-food-name')).toHaveValue('Bơ lạt Anchor QA');
    expect(screen.getByTestId('mob-form-quantity')).toHaveValue(2.5);
    expect(screen.getByTestId('mob-form-note')).toHaveValue('Giữ nguyên trường khi mất mạng');

    // 7. Retry save now succeeds and item becomes searchable in MOB-02
    fireEvent.click(screen.getByTestId('mob-form-retry-btn'));
    await waitFor(() => {
      expect(screen.queryByTestId('mob-screen-MOB-06')).not.toBeInTheDocument();
    });

    fireEvent.click(screen.getByTestId('mob-tab-MOB-02'));
    expect(await screen.findByTestId('mob-screen-MOB-02')).toBeInTheDocument();
    fireEvent.change(screen.getByTestId('mob-inventory-search'), {
      target: { value: 'Bơ lạt Anchor QA' },
    });
    expect(await screen.findByText('Bơ lạt Anchor QA')).toBeInTheDocument();
  });

  it('shows honest ERR_INSUFFICIENT_STOCK feedback and preserves stock in Mobile StockActionSheet (MOB-S01)', async () => {
    const sharedSim = await import('@food-mgmt/shared-sim');
    const transport = sharedSim.getSharedMobileClientTransport();
    transport.getLocalServerNode().setSimulatedLatencyMs(0);
    transport.setSimulatedLatencyMs(0);

    const { App: MobileApp } = await import('@food-mgmt/mobile-client/App');
    activeMount = mountWorkspaceApp('mobile-client', MobileApp);

    expect(await screen.findByTestId('mob-screen-MOB-00')).toBeInTheDocument();
    fireEvent.click(screen.getByTestId('mob-connect-submit'));

    // Open Use Food sheet for LO-004 (item_id: 4, Thịt ba chỉ heo, 0.8 kg)
    const useBtn = await screen.findByTestId('mob-fefo-use-4');
    fireEvent.click(useBtn);

    expect(await screen.findByTestId('mob-sheet-MOB-S01')).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByTestId('mob-stock-current-qty')).toHaveTextContent('0.8 kg');
    });

    // Enter amount > stock (5 > 0.8) and confirm
    fireEvent.change(screen.getByTestId('mob-stock-qty-input'), { target: { value: '5' } });
    fireEvent.click(screen.getByTestId('mob-stock-confirm'));

    const errBanner = await screen.findByTestId('mob-stock-error');
    expect(errBanner).toHaveTextContent('ERR_INSUFFICIENT_STOCK');
    expect(errBanner).toHaveTextContent('Lỗi: Số lượng sử dụng lớn hơn tồn kho thực tế!');
    expect(screen.getByTestId('mob-stock-current-qty')).toHaveTextContent('0.8 kg');
    expect(screen.getByTestId('mob-sheet-MOB-S01')).toBeInTheDocument();
  });

  it('shows ERR_INSUFFICIENT_STOCK in Desktop InventoryActionModal (DSK-M02) and shifts simulated date +3d', async () => {
    const sharedSim = await import('@food-mgmt/shared-sim');
    sharedSim.getSharedDesktopServerNode().setSimulatedLatencyMs(0);

    const { App: DesktopApp } = await import('@food-mgmt/desktop-server/App');
    activeMount = mountWorkspaceApp('desktop-server', DesktopApp);

    expect(await screen.findByTestId('dsk-screen-DSK-01')).toBeInTheDocument();
    expect(screen.getByTestId('dsk-sim-effective-date')).toHaveTextContent('2026-11-11');

    // Navigate to Inventory (DSK-03), open LO-004 drawer, open Use modal (DSK-M02)
    fireEvent.click(screen.getByTestId('dsk-nav-DSK-03'));
    expect(await screen.findByTestId('dsk-screen-DSK-03')).toBeInTheDocument();
    fireEvent.click(await screen.findByTestId('dsk-inv-row-4'));

    expect(await screen.findByTestId('dsk-drawer-DSK-03-D')).toBeInTheDocument();
    fireEvent.click(await screen.findByTestId('dsk-drawer-use'));

    expect(await screen.findByTestId('dsk-modal-DSK-M02')).toBeInTheDocument();
    fireEvent.change(screen.getByTestId('dsk-m02-qty-input'), { target: { value: '3.5' } });
    fireEvent.click(screen.getByTestId('dsk-m02-submit'));

    const dskErr = await screen.findByTestId('dsk-m02-error');
    expect(dskErr).toHaveTextContent('Lỗi: Số lượng sử dụng lớn hơn tồn kho thực tế!');
    expect(screen.getByTestId('dsk-modal-DSK-M02')).toBeInTheDocument();

    fireEvent.click(screen.getByTestId('dsk-m02-cancel'));
    await waitFor(() => {
      expect(screen.queryByTestId('dsk-modal-DSK-M02')).not.toBeInTheDocument();
    });

    // Shift simulated date +3d -> 2026-11-14
    fireEvent.click(screen.getByTestId('dsk-sim-plus-3d'));
    await waitFor(() => {
      expect(screen.getByTestId('dsk-sim-effective-date')).toHaveTextContent('2026-11-14');
    });
  });

  it('renders Server Packet Trace logs chronologically from top (oldest) to bottom (newest)', async () => {
    const sharedSim = await import('@food-mgmt/shared-sim');
    sharedSim.getSharedDesktopServerNode().setSimulatedLatencyMs(0);

    const { App: DesktopApp } = await import('@food-mgmt/desktop-server/App');
    activeMount = mountWorkspaceApp('desktop-server', DesktopApp);

    expect(await screen.findByTestId('dsk-screen-DSK-01')).toBeInTheDocument();
    const traceList = screen.getByTestId('dsk-packet-log-list');
    const initialCount = traceList.querySelectorAll('.packet-line').length;
    expect(initialCount).toBeGreaterThan(0);

    fireEvent.click(screen.getByTestId('dsk-server-demo-ping'));

    await waitFor(() => {
      const rows = traceList.querySelectorAll('.packet-line');
      expect(rows.length).toBeGreaterThan(initialCount);
      const lastRowText = rows[rows.length - 1]?.textContent ?? '';
      expect(lastRowText).toContain('PING');
    });
  });

  it('filters internal Server Control UI echoes by default, shows online summary, and toggles internal logs in server-console mode', async () => {
    const { DashboardServerScreen } = await import(
      '@food-mgmt/desktop-server/screens/DashboardServerScreen'
    );

    const alertsSummary: AlertsSummary = {
      expired_items: [],
      expiring_soon_items: [],
      low_stock_items: [],
      total_expiry_alerts: 0,
      total_stock_alerts: 0,
      unique_alert_item_count: 0,
      total_alert_badge_count: 0,
      reference_date: '2026-11-11',
      scanned_at: '2026-11-11 10:00:00',
    };

    const status: ServerStatusSnapshot = {
      runtime: {
        server_running: true,
        db_healthy: true,
        simulated_latency_ms: 0,
        force_next_error: 'NONE',
        minimized_to_tray: false,
      },
      system_config: {
        timezone: 'Asia/Ho_Chi_Minh',
        warning_days_threshold: 3,
        min_quantity_default: 1,
        fefo_high_days: 1,
        fefo_medium_days: 3,
        simulated_date: '2026-11-11',
        use_simulated_date: false,
        server_ip: '127.0.0.1',
        server_port: 9000,
        pairing_pin: '4829',
        auto_start_listener: true,
        minimize_to_tray_on_close: false,
        enable_os_alert_notifications: false,
      },
      effective_date: '2026-11-11',
      server_version: '1.0.0',
      online_admins: 1,
      connected_clients: [],
      // Stored newest-first (DashboardServerScreen reverses into oldest-top -> newest-bottom)
      packet_logs: [
        {
          id: 'pkt-4',
          timestamp: '2026-11-11 10:04:00',
          direction: 'CLIENT->SERVER',
          device: 'Quang (PC Desktop)',
          role: 'client',
          action: 'ADD_FOOD',
          status: 'OK',
          packet_type: 'REQ',
          seq: 4,
          byte_length: 128,
          src_endpoint: '127.0.0.1:52002',
          dst_endpoint: '127.0.0.1:9000',
          latency_ms: 4,
          payload_summary: 'Thêm thực phẩm Sữa tươi',
        },
        {
          id: 'pkt-3',
          timestamp: '2026-11-11 10:03:00',
          direction: 'SERVER->PUSH',
          device: 'Server Control UI (Tee)',
          role: 'server',
          action: 'PUSH:runtime_changed',
          status: 'PUSH',
          packet_type: 'PUSH',
          seq: 3,
          byte_length: 96,
          src_endpoint: '127.0.0.1:9000',
          dst_endpoint: '127.0.0.1:52001',
          latency_ms: 0,
          payload_summary: 'Cập nhật Runtime: Listener=ON · DB=OK',
        },
        {
          id: 'pkt-2',
          timestamp: '2026-11-11 10:02:00',
          direction: 'CLIENT->SERVER',
          device: 'Quang (Admin)',
          role: 'admin',
          action: 'ADMIN_OVERVIEW',
          status: 'OK',
          packet_type: 'REQ',
          seq: 2,
          byte_length: 84,
          src_endpoint: '127.0.0.1:52003',
          dst_endpoint: '127.0.0.1:9000',
          latency_ms: 2,
          payload_summary: 'Admin tải tổng quan Client -> 0 thiết bị online',
        },
        {
          id: 'pkt-1',
          timestamp: '2026-11-11 10:01:00',
          direction: 'SERVER->CLIENT',
          device: 'Server Console',
          role: 'server',
          action: 'SERVER_STARTED',
          status: 'OK',
          packet_type: 'RES',
          seq: 1,
          byte_length: 64,
          src_endpoint: '127.0.0.1:9000',
          dst_endpoint: '127.0.0.1:9000',
          latency_ms: 1,
          payload_summary: 'Server lắng nghe TCP :9000',
        },
      ],
      alerts_summary: alertsSummary,
    };

    const noop = vi.fn();
    activeMount = mountWorkspaceApp('desktop-server', DashboardServerScreen, {
      roleMode: 'server-console',
      status,
      stats: null,
      statsQuery: { range_days: 7 },
      fefo: null,
      alerts: alertsSummary,
      allLots: [],
      isLoading: false,
      qrModalOpen: false,
      onToggleQrModal: noop,
      onChangeStatsQuery: noop,
      onNavigate: noop,
      onNavigateAlerts: noop,
      onOpenAddFood: noop,
      onOpenUseFood: noop,
      onOpenDrawer: noop,
      onToggleServerRunning: noop,
      onToggleDbHealthy: noop,
      onSetFaultMode: noop,
      onClearPacketLogs: noop,
      onKickClient: noop,
      onSimulatePing: noop,
      onSimulateUse: noop,
    });

    expect(await screen.findByTestId('dsk-screen-DSK-01')).toBeInTheDocument();
    expect(screen.getByTestId('dsk-server-online-summary')).toHaveTextContent(
      '0 Clients · 1 Admin online',
    );
    expect(screen.getByRole('button', { name: 'Tất cả (3)' })).toBeInTheDocument();

    const traceList = screen.getByTestId('dsk-packet-log-list');
    const defaultRows = Array.from(traceList.querySelectorAll('.packet-line'));
    expect(defaultRows).toHaveLength(3);
    expect(defaultRows[0].textContent).toContain('SERVER_STARTED');
    expect(defaultRows[1].textContent).toContain('ADMIN_OVERVIEW');
    expect(defaultRows[1].textContent).toContain('ADMIN');
    expect(defaultRows[2].textContent).toContain('ADD_FOOD');
    expect(traceList.textContent).not.toContain('Server Control UI (Tee)');
    expect(traceList.textContent).not.toContain('PUSH:runtime_changed');

    // Toggle internal UI logs ON -> reveals internal echo with UI NỘI BỘ badge & updates tab count
    fireEvent.click(screen.getByTestId('dsk-server-toggle-internal-logs'));

    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Tất cả (4)' })).toBeInTheDocument();
      const expandedRows = Array.from(traceList.querySelectorAll('.packet-line'));
      expect(expandedRows).toHaveLength(4);
      expect(expandedRows[0].textContent).toContain('SERVER_STARTED');
      expect(expandedRows[1].textContent).toContain('ADMIN_OVERVIEW');
      expect(expandedRows[2].textContent).toContain('PUSH:runtime_changed');
      expect(expandedRows[2].textContent).toContain('Server Control UI (Tee)');
      expect(expandedRows[2].textContent).toContain('UI NỘI BỘ');
      expect(expandedRows[3].textContent).toContain('ADD_FOOD');
    });
  });
});
