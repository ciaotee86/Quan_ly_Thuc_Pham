import { useMemo } from 'react';
import QRCode from 'qrcode';

interface PairingQrCodeProps {
  ip: string;
  port: number;
  pin: string;
  wifiSsid?: string;
  size?: number;
}

export function PairingQrCode({ ip, port, pin, wifiSsid, size = 148 }: PairingQrCodeProps) {
  const mobileUrl = `http://${ip}:${port}/mobile/?autoconnect=1&pin=${encodeURIComponent(pin)}`;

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

  const quietZone = 2;
  const viewSize = qrMatrix.count + quietZone * 2;

  return (
    <div className="qr-preview-box" aria-label={`Mã QR kết nối ${ip}:${port}`}>
      <svg
        width={size}
        height={size}
        viewBox={`0 0 ${viewSize} ${viewSize}`}
        shapeRendering="crispEdges"
        role="img"
        aria-label={`Mã QR ghép nối Server ${ip}:${port} PIN ${pin}`}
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
      <div className="qr-caption mono-num">
        {ip}:{port} · PIN {pin}
      </div>
      {wifiSsid ? (
        <div style={{ marginTop: 4, fontSize: 11, fontWeight: 600, color: '#0369a1' }}>
          📶 Wi-Fi đang kết nối: {wifiSsid}
        </div>
      ) : null}
      <div style={{ marginTop: 6, textAlign: 'center', display: 'flex', flexDirection: 'column', gap: 4 }}>
        <a
          href="/mobile/"
          target="_blank"
          rel="noreferrer"
          style={{ fontSize: 12, fontWeight: 600, color: '#0f766e', textDecoration: 'underline' }}
        >
          📱 Mobile Client: http://{ip}:{port}/mobile/
        </a>
        <a
          href="/"
          target="_blank"
          rel="noreferrer"
          style={{ fontSize: 11, fontWeight: 500, color: '#334155', textDecoration: 'underline' }}
        >
          💻 Web Client (PC): http://{ip}:{port}/
        </a>
      </div>
    </div>
  );
}
