import { useEffect, useMemo, useState } from 'react';
import { Check, Copy, QrCode, Smartphone, Wifi, X } from 'lucide-react';
import QRCode from 'qrcode';
import {
  isLivePythonServerOrigin,
  pythonApiRequest,
  type PythonStatusPayload,
} from '@food-mgmt/shared-sim';

interface MobileShareQrModalProps {
  open: boolean;
  onClose: () => void;
}

interface LanInfo {
  lanIp: string;
  wifiSsid: string;
  port: number;
  pin: string;
  connectedCount: number;
}

export function MobileShareQrModal({ open, onClose }: MobileShareQrModalProps) {
  const [lanInfo, setLanInfo] = useState<LanInfo>(() => ({
    lanIp:
      typeof window !== 'undefined' && window.location?.hostname
        ? window.location.hostname
        : '192.168.1.10',
    wifiSsid: '',
    port: 9000,
    pin: '4829',
    connectedCount: 1,
  }));
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    if (!open || !isLivePythonServerOrigin()) return;
    let cancelled = false;
    const fetchLan = () => {
      void pythonApiRequest<PythonStatusPayload>('GET', '/api/status')
        .then((res) => {
          const data = res.data;
          if (cancelled || !res.ok || !data || typeof data !== 'object') return;
          setLanInfo({
            lanIp: String(
              data.lan_ip ||
                (typeof window !== 'undefined' && window.location?.hostname) ||
                '127.0.0.1',
            ),
            wifiSsid: String(data.wifi_ssid || ''),
            port: Number(data.tcp_port || data.port || 9000),
            pin: String(data.pairing_pin || '4829'),
            connectedCount: Array.isArray(data.connected_clients)
              ? data.connected_clients.length
              : Number(data.sse_subscribers || 1),
          });
        })
        .catch(() => {
          // Keep fallback values when offline
        });
    };
    fetchLan();
    const timer = window.setInterval(fetchLan, 4000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [open]);

  const qrPayload = useMemo(
    () => JSON.stringify({ ip: lanInfo.lanIp, port: lanInfo.port, pin: lanInfo.pin }),
    [lanInfo.lanIp, lanInfo.port, lanInfo.pin],
  );
  const shortDisplayEndpoint = `${lanInfo.lanIp}:${lanInfo.port} · PIN ${lanInfo.pin}`;

  const qrMatrix = useMemo(() => {
    const qr = QRCode.create(qrPayload, { errorCorrectionLevel: 'M' });
    const count = qr.modules.size;
    const data = qr.modules.data;
    const cells: Array<{ x: number; y: number }> = [];
    for (let r = 0; r < count; r += 1) {
      for (let c = 0; c < count; c += 1) {
        if (data[r * count + c]) {
          cells.push({ x: c, y: r });
        }
      }
    }
    return { count, cells };
  }, [qrPayload]);

  if (!open) return null;

  const quietZone = 2;
  const viewSize = qrMatrix.count + quietZone * 2;

  const handleCopy = () => {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      void navigator.clipboard.writeText(qrPayload).then(() => {
        setCopied(true);
        setTimeout(() => setCopied(false), 2200);
      });
    } else {
      window.prompt('Copy chuỗi QR JSON TCP Socket:', qrPayload);
    }
  };

  return (
    <div
      style={{
        position: 'fixed',
        inset: 0,
        background: 'rgba(15, 23, 42, 0.55)',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        padding: 16,
        zIndex: 9999,
      }}
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
      role="dialog"
      aria-modal="true"
      aria-label="Mã QR kết nối nhanh cho điện thoại cùng Wi-Fi"
    >
      <div
        style={{
          width: '100%',
          maxWidth: 360,
          background: '#FFFFFF',
          borderRadius: 18,
          padding: 18,
          boxShadow: '0 18px 40px rgba(15, 23, 42, 0.28)',
          color: '#0F172A',
        }}
      >
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 10 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, fontWeight: 700, fontSize: 15 }}>
            <QrCode size={18} color="#0F766E" />
            <span>Quét QR mở trên Điện thoại</span>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Đóng"
            style={{
              border: '1px solid #CBD5E1',
              background: '#F8FAFC',
              borderRadius: 8,
              width: 30,
              height: 30,
              display: 'inline-flex',
              alignItems: 'center',
              justifyContent: 'center',
              cursor: 'pointer',
            }}
          >
            <X size={16} />
          </button>
        </div>

        <p style={{ fontSize: 12, color: '#475569', lineHeight: 1.5, marginBottom: 12 }}>
          Mở ứng dụng <strong>FEFO-Mobile.apk</strong> trên điện thoại khác (cùng Wi-Fi LAN) và quét/dán chuỗi QR JSON bên dưới để kết nối trực tiếp TCP Socket tới Server:
        </p>

        <div
          style={{
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            background: '#F8FAFC',
            border: '1px solid #E2E8F0',
            borderRadius: 14,
            padding: 14,
            marginBottom: 12,
          }}
        >
          <svg
            width={196}
            height={196}
            viewBox={`0 0 ${viewSize} ${viewSize}`}
            shapeRendering="crispEdges"
            role="img"
            aria-label={`Mã QR kết nối TCP ${shortDisplayEndpoint}`}
          >
            <rect x={0} y={0} width={viewSize} height={viewSize} fill="#FFFFFF" />
            {qrMatrix.cells.map((cell) => (
              <rect
                key={`${cell.y}-${cell.x}`}
                x={cell.x + quietZone}
                y={cell.y + quietZone}
                width={1}
                height={1}
                fill="#0F172A"
              />
            ))}
          </svg>
          <div
            style={{
              marginTop: 8,
              fontSize: 12,
              fontWeight: 700,
              color: '#0F766E',
              fontFamily: 'monospace',
              wordBreak: 'break-all',
              textAlign: 'center',
            }}
          >
            {shortDisplayEndpoint}
          </div>
          <div style={{ marginTop: 4, fontSize: 11, color: '#64748B', display: 'flex', flexWrap: 'wrap', justifyContent: 'center', gap: 10 }}>
            <span>
              <Wifi size={12} style={{ verticalAlign: 'middle' }} />{' '}
              {lanInfo.wifiSsid ? `${lanInfo.wifiSsid} (${lanInfo.lanIp})` : `TCP ${lanInfo.lanIp}:${lanInfo.port}`}
            </span>
            <span>
              <Smartphone size={12} style={{ verticalAlign: 'middle' }} /> {lanInfo.connectedCount} thiết bị online
            </span>
          </div>
        </div>

        <button
          type="button"
          onClick={handleCopy}
          style={{
            width: '100%',
            padding: '10px 12px',
            borderRadius: 10,
            border: 'none',
            background: copied ? '#15803D' : '#0F766E',
            color: '#FFFFFF',
            fontWeight: 700,
            fontSize: 13,
            display: 'inline-flex',
            alignItems: 'center',
            justifyContent: 'center',
            gap: 6,
            cursor: 'pointer',
          }}
        >
          {copied ? <Check size={16} /> : <Copy size={16} />}
          <span>{copied ? 'Đã copy chuỗi QR JSON!' : 'Copy chuỗi QR kết nối TCP :9000'}</span>
        </button>
      </div>
    </div>
  );
}
