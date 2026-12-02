import { useEffect, useMemo, useState, type FormEvent } from 'react';
import { AlertTriangle, KeyRound, Shield, X } from 'lucide-react';
import {
  verifyAdminPin,
  type AuditLogFilter,
  type FoodSearchFilter,
} from '@food-mgmt/shared-sim';
import { detectAppRoleMode } from './domain/app-role-mode';
import { useDesktopServer } from './state/useDesktopServer';
import { BrandLogo } from './components/BrandLogo';
import { WindowShell } from './components/WindowShell';
import { FoodDetailDrawer } from './components/FoodDetailDrawer';
import { FoodFormModal } from './components/FoodFormModal';
import { InventoryActionModal } from './components/InventoryActionModal';
import { RecipeDetailModal } from './components/RecipeDetailModal';
import { LiquidateConfirmModal } from './components/LiquidateConfirmModal';
import { CatalogFormModal } from './components/CatalogFormModal';
import { SystemTrayPopover } from './components/SystemTrayPopover';
import { ToastBanner } from './components/ToastBanner';
import { DashboardServerScreen } from './screens/DashboardServerScreen';
import { FefoRecipesScreen } from './screens/FefoRecipesScreen';
import { InventoryScreen } from './screens/InventoryScreen';
import { AlertsCenterScreen } from './screens/AlertsCenterScreen';
import { AuditLogScreen } from './screens/AuditLogScreen';
import { CatalogsScreen } from './screens/CatalogsScreen';
import { SettingsScreen } from './screens/SettingsScreen';
import { AdminClientsScreen } from './screens/AdminClientsScreen';

const EMPTY_INVENTORY_FILTER: FoodSearchFilter = {
  keyword: '',
  category_id: 'all',
  area_type: 'all',
  location_id: 'all',
  stock_status: 'all',
  expiry_status: 'all',
  sort_by: 'expiry_date',
  sort_dir: 'asc',
};

const EMPTY_AUDIT_FILTER: AuditLogFilter = {
  keyword: '',
  action_type: 'all',
  actor_device: 'all',
  start_date: '',
  end_date: '',
};

export function App() {
  const roleMode = useMemo(() => detectAppRoleMode(), []);
  const ctrl = useDesktopServer();
  const allLots = ctrl.allLots;
  const [adminAuthed, setAdminAuthed] = useState<boolean>(() => {
    if (typeof window === 'undefined') return true;
    try {
      return window.sessionStorage.getItem('fefo_admin_authed_v1') === '1';
    } catch {
      return false;
    }
  });
  const [adminPinInput, setAdminPinInput] = useState('4829');
  const [adminLoginErr, setAdminLoginErr] = useState<string | null>(null);
  const [adminVerifying, setAdminVerifying] = useState(false);

  const handleAdminLogin = async (e: FormEvent) => {
    e.preventDefault();
    setAdminVerifying(true);
    setAdminLoginErr(null);
    try {
      const res = await verifyAdminPin(adminPinInput.trim());
      if (res.ok) {
        try {
          window.sessionStorage.setItem('fefo_admin_authed_v1', '1');
        } catch {
          // ignore
        }
        setAdminAuthed(true);
        ctrl.navigateTo('DSK-08');
      } else {
        setAdminLoginErr(res.error || 'Mã PIN quản trị không hợp lệ.');
      }
    } finally {
      setAdminVerifying(false);
    }
  };

  const handleAdminLogout = () => {
    try {
      window.sessionStorage.removeItem('fefo_admin_authed_v1');
    } catch {
      // ignore
    }
    setAdminAuthed(false);
  };

  useEffect(() => {
    if (roleMode === 'web-client') {
      document.title = 'Maison FEFO — Kho Bếp Gia Đình (Client)';
    } else if (roleMode === 'admin-console') {
      document.title = 'Maison FEFO — Cổng Quản trị Admin';
    } else if (roleMode === 'server-console') {
      document.title = 'Maison FEFO — Quản trị Máy chủ Server';
    }
  }, [roleMode]);

  // Global Desktop Keyboard Shortcuts (34-desktop-app-design)
  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      const isEditingText =
        target !== null &&
        (target.tagName === 'INPUT' ||
          target.tagName === 'TEXTAREA' ||
          target.tagName === 'SELECT' ||
          target.isContentEditable);

      if (event.key === 'Escape') {
        if (ctrl.pendingLeaveTarget) {
          ctrl.setPendingLeaveTarget(null);
          return;
        }
        if (ctrl.foodFormModal.open) {
          ctrl.setFoodFormModal({ open: false });
          return;
        }
        if (ctrl.actionModal.open) {
          ctrl.setActionModal({ open: false });
          return;
        }
        if (ctrl.recipeModal.open) {
          ctrl.setRecipeModal({ open: false });
          return;
        }
        if (ctrl.liquidateModal.open) {
          ctrl.setLiquidateModal({ open: false });
          return;
        }
        if (ctrl.catalogModal.open) {
          ctrl.setCatalogModal({ open: false });
          return;
        }
        if (ctrl.trayPopoverOpen) {
          ctrl.setTrayPopoverOpen(false);
          return;
        }
        if (ctrl.drawerItemId !== null) {
          ctrl.closeDrawer();
        }
        return;
      }

      if (event.key === 'F5' && !isEditingText) {
        event.preventDefault();
        void ctrl.refreshAllViews(true);
        return;
      }

      const keyLower = event.key.toLowerCase();

      // Browser-safe shortcuts: Alt+N (Add Food), Alt+R (Refresh) — never blocked by Chrome/Edge!
      if (event.altKey && !event.ctrlKey && !event.metaKey) {
        if (keyLower === 'n') {
          event.preventDefault();
          ctrl.setFoodFormModal({ open: true, mode: 'create' });
          return;
        }
        if (keyLower === 'r') {
          event.preventDefault();
          void ctrl.refreshAllViews(true);
          return;
        }
      }

      // Single-key 'n' when not typing in an input also opens Add Food cleanly
      if (!isEditingText && !event.ctrlKey && !event.metaKey && !event.altKey && keyLower === 'n') {
        event.preventDefault();
        ctrl.setFoodFormModal({ open: true, mode: 'create' });
        return;
      }

      if (!(event.ctrlKey || event.metaKey)) return;

      if (keyLower === 'n') {
        event.preventDefault();
        ctrl.setFoodFormModal({ open: true, mode: 'create' });
      } else if (keyLower === 'f') {
        event.preventDefault();
        ctrl.navigateTo('DSK-03');
        window.setTimeout(() => {
          const searchEl = document.querySelector<HTMLInputElement>(
            '[data-testid="dsk-inv-search"]',
          );
          searchEl?.focus();
          searchEl?.select();
        }, 40);
      } else if (keyLower === ',') {
        event.preventDefault();
        ctrl.navigateTo('DSK-07');
      } else if (keyLower === 'b' && !isEditingText) {
        event.preventDefault();
        ctrl.setSidebarCollapsed((prev) => !prev);
      }
    };

    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [ctrl]);

  const isMinimizedOrExited = ctrl.status.runtime.minimized_to_tray || ctrl.serverFullyExited;

  const trayElement = (
    <SystemTrayPopover
      open={ctrl.trayPopoverOpen}
      minimizedToTray={ctrl.status.runtime.minimized_to_tray}
      serverFullyExited={ctrl.serverFullyExited}
      status={ctrl.status}
      onClosePopover={() => ctrl.setTrayPopoverOpen(false)}
      onRestoreWindow={(screen) => ctrl.restoreFromTray(screen)}
      onToggleServer={ctrl.toggleServerRunning}
      onExitServer={ctrl.exitServerCompletely}
      onReopenAfterExit={ctrl.reopenAfterExit}
      onSimulateMobileUse={() => {
        void ctrl.simulateClientUseTopFefo();
      }}
    />
  );

  if (roleMode === 'admin-console' && !adminAuthed) {
    return (
      <div className="admin-login-stage">
        <div className="admin-login-card">
          <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 10, textAlign: 'center' }}>
            <BrandLogo size={58} />
            <div className="lux-hero-eyebrow" style={{ color: '#9A7225', marginBottom: 0 }}>
              <Shield size={12} />
              <span>Maison FEFO · Cổng Quản trị viên</span>
            </div>
            <h1 className="t-view-title" style={{ margin: 0, fontSize: 22 }}>
              Đăng nhập Quản trị Admin
            </h1>
            <p className="t-meta" style={{ margin: 0, maxWidth: 340 }}>
              Bao gồm đầy đủ chức năng quản lý kho bếp của User cộng thêm quyền quản lý thiết bị Client, gửi cảnh báo (Warning) và hạn chế quyền ghi.
            </p>
          </div>

          <form onSubmit={handleAdminLogin} style={{ display: 'flex', flexDirection: 'column', gap: 12, marginTop: 18 }}>
            <label style={{ display: 'flex', flexDirection: 'column', gap: 5, fontSize: 12.5, fontWeight: 600 }}>
              <span>Mã PIN Quản trị (khớp Pairing PIN trên Server)</span>
              <div style={{ position: 'relative', display: 'flex', alignItems: 'center' }}>
                <KeyRound size={15} style={{ position: 'absolute', left: 11, color: 'var(--text-subtle)' }} />
                <input
                  type="password"
                  value={adminPinInput}
                  onChange={(e) => setAdminPinInput(e.target.value)}
                  placeholder="Nhập mã PIN (mặc định: 4829)"
                  style={{ width: '100%', height: 40, paddingLeft: 34, paddingRight: 12, borderRadius: 10, border: '1px solid var(--border-strong)', fontSize: 14 }}
                  data-testid="admin-login-pin"
                  autoFocus
                />
              </div>
              <span className="t-micro" style={{ fontWeight: 400 }}>
                Mã PIN mặc định: <strong className="mono-num">4829</strong> (có thể thay đổi trong mục Cài đặt).
              </span>
            </label>

            {adminLoginErr ? (
              <div className="inline-alert inline-alert-danger" role="alert">
                <AlertTriangle size={14} />
                <span>{adminLoginErr}</span>
              </div>
            ) : null}

            <button
              type="submit"
              className="btn btn-primary"
              disabled={adminVerifying || !adminPinInput.trim()}
              style={{ height: 40, fontSize: 13.5 }}
              data-testid="admin-login-submit"
            >
              <Shield size={15} />
              <span>{adminVerifying ? 'Đang xác thực...' : 'Vào Cổng Quản trị Admin'}</span>
            </button>

            <a
              href="/"
              className="btn btn-secondary"
              style={{ height: 36, textDecoration: 'none', justifyContent: 'center' }}
            >
              Quay lại giao diện User Client
            </a>
          </form>
        </div>
      </div>
    );
  }

  if (isMinimizedOrExited) {
    return (
      <>
        {trayElement}
        <ToastBanner toasts={ctrl.toasts} onDismiss={ctrl.dismissToast} />
      </>
    );
  }

  return (
    <>
      <WindowShell
        roleMode={roleMode}
        status={ctrl.status}
        activeScreen={ctrl.activeScreen}
        sidebarCollapsed={ctrl.sidebarCollapsed}
        trayPopoverOpen={ctrl.trayPopoverOpen}
        dbErrorMessage={ctrl.dbErrorMessage}
        onToggleSidebar={() => ctrl.setSidebarCollapsed((prev) => !prev)}
        onNavigate={(screen) => ctrl.navigateTo(screen)}
        onShiftDate={(deltaDays, targetDate, reset) => {
          void ctrl.shiftDate({
            delta_days: deltaDays,
            target_date: targetDate,
            reset_to_default: reset,
          });
        }}
        onQuickAddFood={() => ctrl.setFoodFormModal({ open: true, mode: 'create' })}
        onQuickRefresh={() => {
          void ctrl.refreshAllViews(true);
        }}
        onMinimizeToTray={ctrl.minimizeToTray}
        onToggleTrayPopover={() => ctrl.setTrayPopoverOpen((prev) => !prev)}
        onRecoverDb={ctrl.toggleDbHealthy}
        onReconnectClient={() => {
          void ctrl.reconnectClient();
        }}
        onAdminLogout={roleMode === 'admin-console' ? handleAdminLogout : undefined}
        drawer={
          <FoodDetailDrawer
            open={ctrl.drawerItemId !== null}
            loading={ctrl.drawerLoading}
            detail={ctrl.drawerDetail}
            warningDaysThreshold={ctrl.status.system_config.warning_days_threshold}
            dbHealthy={ctrl.status.runtime.db_healthy}
            onClose={ctrl.closeDrawer}
            onUseFood={() => {
              if (!ctrl.drawerDetail) return;
              ctrl.setActionModal({
                open: true,
                lot: ctrl.drawerDetail.item,
                initialMode: 'use',
              });
            }}
            onRestockOrAdjust={() => {
              if (!ctrl.drawerDetail) return;
              ctrl.setActionModal({
                open: true,
                lot: ctrl.drawerDetail.item,
                initialMode: 'restock',
              });
            }}
            onEdit={() => {
              if (!ctrl.drawerDetail) return;
              ctrl.setFoodFormModal({
                open: true,
                mode: 'edit',
                lot: ctrl.drawerDetail.item,
              });
            }}
            onLiquidate={() => {
              if (!ctrl.drawerDetail) return;
              ctrl.setLiquidateModal({
                open: true,
                lot: ctrl.drawerDetail.item,
              });
            }}
            onOpenFullAuditLog={(itemCode) => {
              ctrl.setAuditFilter({
                ...EMPTY_AUDIT_FILTER,
                keyword: itemCode,
              });
              ctrl.closeDrawer();
              ctrl.navigateTo('DSK-05');
            }}
          />
        }
      >
        {ctrl.activeScreen === 'DSK-01' ? (
          <DashboardServerScreen
            roleMode={roleMode}
            status={ctrl.status}
            stats={ctrl.stats}
            statsQuery={ctrl.statsQuery}
            fefo={ctrl.fefo}
            alerts={ctrl.alerts}
            allLots={allLots}
            isLoading={ctrl.isLoadingData}
            qrModalOpen={ctrl.qrModalOpen}
            onToggleQrModal={() => ctrl.setQrModalOpen((prev) => !prev)}
            onChangeStatsQuery={ctrl.setStatsQuery}
            onNavigate={(screen) => ctrl.navigateTo(screen)}
            onNavigateAlerts={(tab) => {
              ctrl.setAlertsTab(tab);
              ctrl.navigateTo('DSK-04');
            }}
            onOpenAddFood={() => ctrl.setFoodFormModal({ open: true, mode: 'create' })}
            onOpenUseFood={(lot) =>
              ctrl.setActionModal({ open: true, lot, initialMode: 'use' })
            }
            onOpenDrawer={ctrl.openDrawer}
            onToggleServerRunning={ctrl.toggleServerRunning}
            onToggleDbHealthy={ctrl.toggleDbHealthy}
            onSetFaultMode={ctrl.setFaultMode}
            onClearPacketLogs={() => {
              ctrl.node.clearPacketLogs();
              ctrl.pushToast('info', 'Đã xóa Packet Trace Console');
            }}
            onKickClient={(clientId) => {
              const target = ctrl.status.connected_clients.find((c) => c.client_id === clientId);
              const deviceLabel = target?.device_name || clientId;
              const upper = deviceLabel.toUpperCase();
              const platformLabel =
                upper.includes('.EXE') || upper.includes('PC APP')
                  ? 'App Máy tính (.EXE)'
                  : upper.includes('APK') ||
                      upper.includes('MOBILE') ||
                      upper.includes('ANDROID') ||
                      upper.includes('IPHONE') ||
                      upper.includes('IPAD') ||
                      clientId.startsWith('mob-')
                    ? 'Mobile Client (APK)'
                    : 'Web Client';
              ctrl.node.disconnectClient(clientId);
              ctrl.pushToast(
                'warning',
                `Đã ngắt kết nối ${platformLabel}`,
                `${deviceLabel}${target?.ip_address ? ` · IP: ${target.ip_address}` : ''} · ${clientId}`,
              );
            }}
            onSimulatePing={() => {
              void ctrl.simulateClientPing();
            }}
            onSimulateUse={() => {
              void ctrl.simulateClientUseTopFefo();
            }}
          />
        ) : null}

        {ctrl.activeScreen === 'DSK-02' ? (
          <FefoRecipesScreen
            fefo={ctrl.fefo}
            recipes={ctrl.recipes}
            catalogs={ctrl.catalogs}
            systemConfig={ctrl.status.system_config}
            allLots={allLots}
            dbHealthy={ctrl.status.runtime.db_healthy}
            filter={ctrl.fefoFilter}
            onChangeFilter={ctrl.setFefoFilter}
            onOpenUseModal={(lot) =>
              ctrl.setActionModal({ open: true, lot, initialMode: 'use' })
            }
            onOpenRecipeModal={(focusItemId, initialRecipeId) =>
              ctrl.setRecipeModal({
                open: true,
                focusItemId,
                initialRecipeId,
              })
            }
            onOpenDrawer={ctrl.openDrawer}
            onGoToAlerts={() => {
              ctrl.setAlertsTab('expiry');
              ctrl.navigateTo('DSK-04');
            }}
          />
        ) : null}

        {ctrl.activeScreen === 'DSK-03' ? (
          <InventoryScreen
            inventory={ctrl.inventory}
            totalWarehouseCount={allLots.length}
            catalogs={ctrl.catalogs}
            systemConfig={ctrl.status.system_config}
            filter={ctrl.inventoryFilter}
            selectedItemId={ctrl.drawerItemId}
            isLoading={ctrl.isLoadingData}
            dbError={ctrl.dbErrorMessage}
            dbHealthy={ctrl.status.runtime.db_healthy}
            onChangeFilter={ctrl.setInventoryFilter}
            onResetFilters={() => ctrl.setInventoryFilter(EMPTY_INVENTORY_FILTER)}
            onRefresh={() => {
              void ctrl.refreshAllViews(true);
            }}
            onOpenAddFood={(openAiHelper) =>
              ctrl.setFoodFormModal({ open: true, mode: 'create', openAiHelper })
            }
            onOpenEditFood={(lot) =>
              ctrl.setFoodFormModal({ open: true, mode: 'edit', lot })
            }
            onOpenActionModal={(lot, mode) =>
              ctrl.setActionModal({ open: true, lot, initialMode: mode })
            }
            onOpenLiquidate={(lot) => ctrl.setLiquidateModal({ open: true, lot })}
            onSelectRow={ctrl.openDrawer}
          />
        ) : null}

        {ctrl.activeScreen === 'DSK-04' ? (
          <AlertsCenterScreen
            alerts={ctrl.alerts}
            activeTab={ctrl.alertsTab}
            allLots={allLots}
            dbHealthy={ctrl.status.runtime.db_healthy}
            onChangeTab={ctrl.setAlertsTab}
            onManualScan={ctrl.triggerManualAlertScan}
            onOpenUseModal={(lot) =>
              ctrl.setActionModal({ open: true, lot, initialMode: 'use' })
            }
            onOpenRestockModal={(lot, suggestedQty) =>
              ctrl.setActionModal({
                open: true,
                lot,
                initialMode: 'restock',
                defaultQuantity: suggestedQty,
                defaultReason: 'Mua bù tồn kho tối thiểu',
              })
            }
            onOpenCreateLot={() => ctrl.setFoodFormModal({ open: true, mode: 'create' })}
            onOpenLiquidateModal={(lot) => ctrl.setLiquidateModal({ open: true, lot })}
            onOpenRecipeModal={(itemId) =>
              ctrl.setRecipeModal({ open: true, focusItemId: itemId })
            }
            onOpenDrawer={ctrl.openDrawer}
            onNotify={(kind, title, detail) => ctrl.pushToast(kind, title, detail)}
          />
        ) : null}

        {ctrl.activeScreen === 'DSK-05' ? (
          <AuditLogScreen
            auditLogs={ctrl.auditLogs}
            filter={ctrl.auditFilter}
            selectedItemId={ctrl.drawerItemId}
            onChangeFilter={ctrl.setAuditFilter}
            onResetFilters={() => ctrl.setAuditFilter(EMPTY_AUDIT_FILTER)}
            onSelectTransactionItem={ctrl.openDrawer}
          />
        ) : null}

        {ctrl.activeScreen === 'DSK-06' ? (
          <CatalogsScreen
            activeTab={ctrl.catalogsTab}
            catalogs={ctrl.catalogs}
            referenceCounts={ctrl.referenceCounts}
            dbHealthy={ctrl.status.runtime.db_healthy}
            onChangeTab={ctrl.setCatalogsTab}
            onOpenModal={(state) => ctrl.setCatalogModal(state)}
            onDeleteCategory={ctrl.deleteCategoryItem}
            onDeleteUnit={ctrl.deleteUnitItem}
            onDeleteLocation={ctrl.deleteLocationItem}
            onDeleteRecipe={ctrl.deleteRecipeItem}
            onNotify={(kind, title, detail) => ctrl.pushToast(kind, title, detail)}
          />
        ) : null}

        {ctrl.activeScreen === 'DSK-07' ? (
          <SettingsScreen
            activeTab={ctrl.settingsTab}
            status={ctrl.status}
            isDirty={ctrl.settingsDirty}
            onChangeTab={ctrl.setSettingsTab}
            onDirtyChange={ctrl.setSettingsDirty}
            onSaveConfig={ctrl.saveSystemConfig}
            onToggleServerRunning={ctrl.toggleServerRunning}
            onToggleDbHealthy={ctrl.toggleDbHealthy}
            onSetFaultMode={ctrl.setFaultMode}
            onCreateSnapshot={ctrl.createDatabaseSnapshot}
            onResetDemoData={ctrl.resetDemoDatabase}
            onNotify={(kind, title, detail) => ctrl.pushToast(kind, title, detail)}
          />
        ) : null}

        {ctrl.activeScreen === 'DSK-08' ? (
          <AdminClientsScreen
            status={ctrl.status}
            alerts={ctrl.alerts}
            onNavigate={(screen) => ctrl.navigateTo(screen)}
            onKickClient={(clientId) => {
              const target = ctrl.status.connected_clients.find((c) => c.client_id === clientId);
              const deviceLabel = target?.device_name || clientId;
              ctrl.node.disconnectClient(clientId);
              ctrl.pushToast('warning', `Admin đã ngắt kết nối: ${deviceLabel}`);
            }}
            onNotify={(kind, title, detail) => ctrl.pushToast(kind, title, detail)}
          />
        ) : null}
      </WindowShell>

      {/* Modals DSK-M01..DSK-M05 */}
      <FoodFormModal
        open={ctrl.foodFormModal.open}
        mode={ctrl.foodFormModal.open ? ctrl.foodFormModal.mode : 'create'}
        lot={ctrl.foodFormModal.open ? ctrl.foodFormModal.lot : undefined}
        initialOpenAi={ctrl.foodFormModal.open ? ctrl.foodFormModal.openAiHelper : false}
        catalogs={ctrl.catalogs}
        allFoods={ctrl.allFoods}
        systemConfig={ctrl.status.system_config}
        effectiveDate={ctrl.status.effective_date}
        aiPresets={ctrl.aiPresets}
        node={ctrl.node}
        onClose={() => ctrl.setFoodFormModal({ open: false })}
        onSubmitCreate={ctrl.createFood}
        onSubmitUpdate={ctrl.updateFood}
        onSuccess={(message, itemId) => {
          ctrl.setFoodFormModal({ open: false });
          ctrl.pushToast('success', message);
          ctrl.openDrawer(itemId);
        }}
      />

      <InventoryActionModal
        open={ctrl.actionModal.open}
        lot={ctrl.actionModal.open ? ctrl.actionModal.lot : null}
        initialMode={ctrl.actionModal.open ? ctrl.actionModal.initialMode : 'use'}
        defaultQuantity={ctrl.actionModal.open ? ctrl.actionModal.defaultQuantity : undefined}
        defaultReason={ctrl.actionModal.open ? ctrl.actionModal.defaultReason : undefined}
        catalogs={ctrl.catalogs}
        onClose={() => ctrl.setActionModal({ open: false })}
        onExecAction={ctrl.execDesktopAction}
        onSuccess={(message) => {
          ctrl.setActionModal({ open: false });
          ctrl.pushToast('success', message);
        }}
      />

      <RecipeDetailModal
        open={ctrl.recipeModal.open}
        focusItemId={ctrl.recipeModal.open ? ctrl.recipeModal.focusItemId : undefined}
        initialRecipeId={ctrl.recipeModal.open ? ctrl.recipeModal.initialRecipeId : undefined}
        recipes={ctrl.recipes}
        allLots={allLots}
        onClose={() => ctrl.setRecipeModal({ open: false })}
        onCookRecipe={ctrl.cookRecipe}
        onOpenUseLotModal={(lot, suggestedQty, reason) => {
          ctrl.setRecipeModal({ open: false });
          ctrl.setActionModal({
            open: true,
            lot,
            initialMode: 'use',
            defaultQuantity: suggestedQty,
            defaultReason: reason,
          });
        }}
        onOpenCatalogRecipes={() => {
          ctrl.setRecipeModal({ open: false });
          ctrl.setCatalogsTab('recipes');
          ctrl.navigateTo('DSK-06');
        }}
        onSuccess={(message) => {
          ctrl.setRecipeModal({ open: false });
          ctrl.pushToast('success', message);
        }}
      />

      <LiquidateConfirmModal
        open={ctrl.liquidateModal.open}
        lot={ctrl.liquidateModal.open ? ctrl.liquidateModal.lot : null}
        onClose={() => ctrl.setLiquidateModal({ open: false })}
        onExecAction={ctrl.execDesktopAction}
        onSuccess={(message) => {
          ctrl.setLiquidateModal({ open: false });
          ctrl.pushToast('warning', message);
        }}
      />

      <CatalogFormModal
        modalState={ctrl.catalogModal}
        catalogs={ctrl.catalogs}
        allFoods={ctrl.allFoods}
        onClose={() => ctrl.setCatalogModal({ open: false })}
        onSaveCategory={ctrl.saveCategoryItem}
        onSaveUnit={ctrl.saveUnitItem}
        onSaveLocation={ctrl.saveLocationItem}
        onSaveRecipe={ctrl.saveRecipeItem}
        onSuccess={(message) => {
          ctrl.setCatalogModal({ open: false });
          ctrl.pushToast('success', message);
        }}
      />

      {/* Unsaved Settings Guard Dialog */}
      {ctrl.pendingLeaveTarget ? (
        <div
          className="modal-backdrop"
          role="presentation"
          onClick={(e) => {
            if (e.target === e.currentTarget) ctrl.setPendingLeaveTarget(null);
          }}
        >
          <section
            className="modal-dialog modal-sm"
            role="alertdialog"
            aria-modal="true"
            aria-labelledby="dsk-unsaved-title"
            data-testid="dsk-unsaved-settings-dialog"
          >
            <header className="modal-header">
              <div className="inline-icon-text">
                <AlertTriangle size={16} className="text-warn-strong" />
                <h2 id="dsk-unsaved-title" className="t-panel-title">
                  Cài đặt chưa được lưu
                </h2>
              </div>
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                onClick={() => ctrl.setPendingLeaveTarget(null)}
                aria-label="Đóng"
              >
                <X size={15} />
              </button>
            </header>
            <div className="modal-body">
              <p className="t-body">
                Bạn đã chỉnh sửa tham số trong Cài đặt hệ thống (DSK-07) nhưng chưa bấm Lưu.
                Nếu rời trang ngay, các thay đổi tạm thời sẽ bị bỏ qua.
              </p>
            </div>
            <footer className="modal-footer modal-footer-win">
              <button
                type="button"
                className="btn btn-danger"
                onClick={() => {
                  const target = ctrl.pendingLeaveTarget;
                  if (target) ctrl.navigateTo(target, true);
                }}
                data-testid="dsk-leave-discard-btn"
              >
                Bỏ thay đổi & Rời trang
              </button>
              <button
                type="button"
                className="btn btn-ghost"
                onClick={() => ctrl.setPendingLeaveTarget(null)}
                data-testid="dsk-leave-stay-btn"
              >
                Ở lại trang
              </button>
            </footer>
          </section>
        </div>
      ) : null}

      {/* DSK-M06 System Tray Floating Popover */}
      {trayElement}

      {/* Toast Notification Stack */}
      <ToastBanner toasts={ctrl.toasts} onDismiss={ctrl.dismissToast} />
    </>
  );
}

export default App;
