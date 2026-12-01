import { useEffect, useMemo, useState } from 'react';
import { Check, Copy, QrCode, Smartphone, Wifi, X } from 'lucide-react';
import QRCode from 'qrcode';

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
    lanIp: typeof window !== 'undefined' && window.location?.hostname ? window.location.hostname : '127.0.0.1',
    wifiSsid: '',
    port: typeof window !== 'undefined' && Number(window.location?.port) ? Number(window.location.port) : 8080,
    pin: '4829',
    connectedCount: 1,
  }));
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    if (!open || typeof window === 'undefined' || typeof fetch !== 'function') return;
    let cancelled = false;
    const fetchLan = () => {
      void fetch(`${window.location.origin}/api/status`)
        .then((res) => (res.ok ? res.json() : null))
        .then((data) => {
          if (cancelled || !data || typeof data !== 'object') return;
          setLanInfo({
            lanIp: String(data.lan_ip || window.location.hostname || '127.0.0.1'),
            wifiSsid: String(data.wifi_ssid || ''),
            port: Number(data.port || window.location.port || 8080),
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

  const mobileUrl = `http://${lanInfo.lanIp}:${lanInfo.port}/mobile/?autoconnect=1&pin=${encodeURIComponent(lanInfo.pin)}`;
  const shortDisplayUrl = `http://${lanInfo.lanIp}:${lanInfo.port}/mobile/`;

  const qrMatrix = useMemo(() => {
    const qr = QRCode.create(mobileUrl, { errorCorrectionLevel: 'M' });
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
  }, [mobileUrl]);

  if (!open) return null;

  const quietZone = 2;
  const viewSize = qrMatrix.count + quietZone * 2;

  const handleCopy = () => {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      void navigator.clipboard.writeText(shortDisplayUrl).then(() => {
        setCopied(true);
        setTimeout(() => setCopied(false), 2200);
      });
    } else {
      window.prompt('Copy đường dẫn Mobile LAN:', shortDisplayUrl);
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
          Dùng camera điện thoại (cùng Wi-Fi / Hotspot) quét mã bên dưới để mở thẳng <strong>Mobile Client</strong> và tự động kết nối vào máy chủ SQLite:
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
            aria-label={`Mã QR mở ${shortDisplayUrl}`}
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
            {shortDisplayUrl}
          </div>
          <div style={{ marginTop: 4, fontSize: 11, color: '#64748B', display: 'flex', flexWrap: 'wrap', justifyContent: 'center', gap: 10 }}>
            <span>
              <Wifi size={12} style={{ verticalAlign: 'middle' }} />{' '}
              {lanInfo.wifiSsid ? `${lanInfo.wifiSsid} (${lanInfo.lanIp})` : `LAN ${lanInfo.lanIp}:${lanInfo.port}`}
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
          <span>{copied ? 'Đã copy đường dẫn Mobile LAN!' : 'Copy đường dẫn cho điện thoại'}</span>
        </button>
      </div>
    </div>
  );
}
