import { useEffect, useState, type ChangeEvent } from 'react';
import { AlertCircle, Camera, CheckCircle2, Image as ImageIcon, RefreshCw, Sparkles, X } from 'lucide-react';
import {
  compressImageFileToBase64,
  type AiScanPreset,
  type AiScanResult,
  type CatalogBundle,
  type ServerResponse,
} from '@food-mgmt/shared-sim';
import { formatIsoDateShort } from '../domain/food-lot-presentation';

interface AiScanSheetProps {
  open: boolean;
  presets?: AiScanPreset[];
  catalogs: CatalogBundle;
  isOfflineReadOnly: boolean;
  onClose: () => void;
  onScan: (payload: {
    preset_id?: string;
    file_name?: string;
    simulated_blur?: boolean;
    image_base64?: string;
    image_mime_type?: string;
  }) => Promise<ServerResponse<AiScanResult>>;
  onApplyResult: (result: AiScanResult) => void;
  onFallbackManual: () => void;
}

export function AiScanSheet({
  open,
  catalogs,
  isOfflineReadOnly,
  onClose,
  onScan,
  onApplyResult,
  onFallbackManual,
}: AiScanSheetProps) {
  const [uploadedFileName, setUploadedFileName] = useState<string>('');
  const [uploadedBase64, setUploadedBase64] = useState<string>('');
  const [uploadedMimeType, setUploadedMimeType] = useState<string>('image/jpeg');
  const [uploadedPreviewUrl, setUploadedPreviewUrl] = useState<string>('');
  const [isScanning, setIsScanning] = useState(false);
  const [scanResult, setScanResult] = useState<AiScanResult | null>(null);
  const [scanError, setScanError] = useState<string | null>(null);

  useEffect(() => {
    if (open) {
      setUploadedFileName('');
      setUploadedBase64('');
      setUploadedMimeType('image/jpeg');
      setUploadedPreviewUrl('');
      setScanResult(null);
      setScanError(null);
      setIsScanning(false);
    }
  }, [open]);

  if (!open) return null;

  const handleFileChange = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    // Reset input value so selecting the same filename again still triggers onChange
    event.target.value = '';
    if (!file) return;
    setUploadedFileName(file.name);
    setScanResult(null);
    setScanError(null);
    try {
      const compressed = await compressImageFileToBase64(file, 1024, 0.82);
      setUploadedBase64(compressed.base64);
      setUploadedMimeType(compressed.mimeType);
      setUploadedPreviewUrl(compressed.previewDataUrl);
    } catch {
      setUploadedBase64('');
      setUploadedPreviewUrl('');
      setScanError('Không thể đọc tệp ảnh đã chọn. Vui lòng thử ảnh khác.');
    }
  };

  const handleRunScan = async () => {
    if (isOfflineReadOnly) {
      setScanError('Cần kết nối Server để gửi ảnh nhận diện AI Vision.');
      return;
    }
    if (!uploadedBase64) {
      setScanError('Vui lòng chụp ảnh hoặc chọn 1 ảnh thực phẩm / hóa đơn trước khi quét.');
      return;
    }

    setIsScanning(true);
    setScanError(null);
    setScanResult(null);

    try {
      const res = await onScan({
        file_name: uploadedFileName || 'camera_capture.jpg',
        image_base64: uploadedBase64,
        image_mime_type: uploadedMimeType,
      });
      if (res.ok) {
        setScanResult(res.data);
      } else {
        setScanError(res.error.message);
      }
    } finally {
      setIsScanning(false);
    }
  };

  const resolveCategoryName = (id: number) =>
    catalogs.categories.find((c) => c.category_id === id)?.category_name ?? `Loại #${id}`;
  const resolveUnitName = (id: number) =>
    catalogs.units.find((u) => u.unit_id === id)?.unit_name ?? 'đơn vị';
  const resolveLocName = (id: number) =>
    catalogs.storage_locations.find((l) => l.location_id === id)?.location_name ?? `Vị trí #${id}`;

  return (
    <>
      <div className="mob-sheet-backdrop" onClick={() => !isScanning && onClose()} />
      <section
        className="bottom-sheet"
        role="dialog"
        aria-modal="true"
        aria-label="Quét nhãn thực phẩm hoặc hóa đơn bằng AI Vision"
        data-testid="mob-sheet-MOB-S04"
      >
        <div className="mob-sheet-handle" />
        <div className="mob-sheet-header">
          <div>
            <h2 className="t-screen-title">Quét nhãn &amp; Hóa đơn AI</h2>
            <p className="t-meta" style={{ margin: '2px 0 0' }}>
              Chụp bao bì thực phẩm, hạn sử dụng hoặc hóa đơn để tự điền nhanh
            </p>
          </div>
          <button
            type="button"
            className="mob-icon-btn"
            aria-label="Đóng"
            disabled={isScanning}
            onClick={onClose}
          >
            <X size={20} aria-hidden="true" />
          </button>
        </div>

        <div style={{ display: 'flex', flexDirection: 'column', gap: 'var(--sp-3)' }}>
          {/* Hidden Native Inputs: Camera (capture=environment) & Gallery */}
          <input
            id="mob-ai-camera-input"
            type="file"
            accept="image/*"
            capture="environment"
            style={{ display: 'none' }}
            onChange={(e) => void handleFileChange(e)}
          />
          <input
            id="mob-ai-gallery-input"
            type="file"
            accept="image/*"
            style={{ display: 'none' }}
            onChange={(e) => void handleFileChange(e)}
          />

          {/* Capture / Pick Dropzone */}
          {!uploadedPreviewUrl ? (
            <div className="mob-ai-dropzone">
              <div className="mob-ai-dropzone-icon" aria-hidden="true">
                <Sparkles size={24} />
              </div>
              <div style={{ textAlign: 'center' }}>
                <div style={{ fontWeight: 700, fontSize: 'var(--text-base)', color: 'var(--text-primary)' }}>
                  Chọn nguồn ảnh thực phẩm
                </div>
                <div className="t-micro" style={{ marginTop: 2 }}>
                  Hỗ trợ đọc nhãn tiếng Việt, hạn sử dụng (HSD/EXP) và hóa đơn siêu thị
                </div>
              </div>
              <div className="mob-ai-source-grid">
                <label
                  htmlFor="mob-ai-camera-input"
                  className="btn btn-primary"
                  style={{ cursor: 'pointer', flex: 1 }}
                  data-testid="mob-ai-open-camera"
                >
                  <Camera size={18} aria-hidden="true" />
                  <span>Chụp Camera</span>
                </label>
                <label
                  htmlFor="mob-ai-gallery-input"
                  className="btn btn-secondary"
                  style={{ cursor: 'pointer', flex: 1 }}
                  data-testid="mob-ai-open-gallery"
                >
                  <ImageIcon size={18} aria-hidden="true" />
                  <span>Thư viện ảnh</span>
                </label>
              </div>
            </div>
          ) : (
            <div className="mob-ai-preview-card">
              <img
                src={uploadedPreviewUrl}
                alt="Ảnh thực phẩm đã chụp"
                className="mob-ai-preview-img"
              />
              <div className="mob-ai-preview-bar">
                <span className="t-micro" style={{ fontWeight: 600, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                  {uploadedFileName}
                </span>
                <div style={{ display: 'flex', gap: 6, flexShrink: 0 }}>
                  <label
                    htmlFor="mob-ai-camera-input"
                    className="btn btn-secondary"
                    style={{ minHeight: 34, padding: '0 10px', fontSize: 12, cursor: 'pointer' }}
                  >
                    <RefreshCw size={13} aria-hidden="true" />
                    <span>Chụp lại</span>
                  </label>
                  <label
                    htmlFor="mob-ai-gallery-input"
                    className="btn btn-ghost"
                    style={{ minHeight: 34, padding: '0 10px', fontSize: 12, cursor: 'pointer' }}
                  >
                    <span>Đổi ảnh</span>
                  </label>
                </div>
              </div>
            </div>
          )}

          {/* Run AI Vision Scan Button */}
          <button
            type="button"
            className="btn btn-primary btn-fixed-full"
            disabled={isScanning || isOfflineReadOnly || !uploadedBase64}
            data-testid="mob-ai-scan-submit"
            onClick={handleRunScan}
          >
            {isScanning ? (
              <>
                <span className="btn-spinner" aria-hidden="true" />
                <span>Đang phân tích ảnh bằng AI…</span>
              </>
            ) : (
              <>
                <Sparkles size={18} aria-hidden="true" />
                <span>Phân tích ảnh bằng AI</span>
              </>
            )}
          </button>

          {/* Recognized Result */}
          {scanResult?.recognized && scanResult.suggested_fields && (
            <div
              className="pantry-card"
              style={{
                backgroundColor: 'var(--accent-tint)',
                border: '1px solid var(--accent-border)',
                display: 'flex',
                flexDirection: 'column',
                gap: 'var(--sp-2)',
              }}
              data-testid="mob-ai-result-success"
            >
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                <span
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: 6,
                    fontWeight: 700,
                    color: 'var(--status-fresh-ink)',
                  }}
                >
                  <CheckCircle2 size={18} aria-hidden="true" />
                  Nhận diện thành công ({Math.round(scanResult.confidence * 100)}%)
                </span>
              </div>

              {scanResult.raw_ocr_lines.length > 0 && (
                <div
                  className="mono-num"
                  style={{
                    fontSize: 11,
                    padding: '6px 8px',
                    borderRadius: 'var(--radius-sm)',
                    backgroundColor: 'var(--bg-surface)',
                    border: '1px solid var(--border-hairline)',
                    color: 'var(--text-muted)',
                  }}
                >
                  {scanResult.raw_ocr_lines.map((line, idx) => (
                    <div key={idx}>{line}</div>
                  ))}
                </div>
              )}

              <div className="mob-kv-grid">
                <div className="mob-kv-item">
                  <span className="mob-kv-label">Tên thực phẩm</span>
                  <span className="mob-kv-val">{scanResult.suggested_fields.food_name}</span>
                </div>
                <div className="mob-kv-item">
                  <span className="mob-kv-label">Thương hiệu</span>
                  <span className="mob-kv-val">{scanResult.suggested_fields.brand || '—'}</span>
                </div>
                <div className="mob-kv-item">
                  <span className="mob-kv-label">Loại &amp; Số lượng</span>
                  <span className="mob-kv-val">
                    {resolveCategoryName(scanResult.suggested_fields.category_id)} ·{' '}
                    <span className="mono-num">
                      {scanResult.suggested_fields.suggested_quantity}{' '}
                      {resolveUnitName(scanResult.suggested_fields.unit_id)}
                    </span>
                  </span>
                </div>
                <div className="mob-kv-item">
                  <span className="mob-kv-label">Hạn dùng &amp; Ngăn tủ</span>
                  <span className="mob-kv-val">
                    <span className="mono-num">
                      {formatIsoDateShort(scanResult.suggested_fields.expiry_date)}
                    </span>{' '}
                    · {resolveLocName(scanResult.suggested_fields.suggested_location_id)}
                  </span>
                </div>
              </div>

              <button
                type="button"
                className="btn btn-primary btn-fixed-full"
                data-testid="mob-ai-apply-btn"
                onClick={() => onApplyResult(scanResult)}
              >
                <CheckCircle2 size={18} aria-hidden="true" />
                <span>Áp dụng vào biểu mẫu</span>
              </button>
            </div>
          )}

          {/* Unreadable / Error Feedback */}
          {scanError && (
            <div
              className="mob-inline-error"
              role="alert"
              style={{ flexDirection: 'column', gap: 'var(--sp-2)' }}
              data-testid="mob-ai-result-error"
            >
              <div style={{ display: 'flex', alignItems: 'flex-start', gap: 8 }}>
                <AlertCircle size={18} style={{ flexShrink: 0, marginTop: 2 }} aria-hidden="true" />
                <div>
                  <div style={{ fontWeight: 700 }}>Không thể đọc ảnh</div>
                  <div style={{ fontSize: 13, marginTop: 2 }}>{scanError}</div>
                </div>
              </div>
              <button
                type="button"
                className="btn btn-secondary btn-fixed-full"
                data-testid="mob-ai-fallback-manual"
                onClick={onFallbackManual}
              >
                Chuyển sang nhập tay
              </button>
            </div>
          )}
        </div>
      </section>
    </>
  );
}
