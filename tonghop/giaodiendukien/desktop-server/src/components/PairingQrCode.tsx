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
  const qrPayload = useMemo(
    () => JSON.stringify({ ip, port, pin }),
    [ip, port, pin],
  );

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

  const quietZone = 2;
  const viewSize = qrMatrix.count + quietZone * 2;

  return (
    <div className="qr-preview-box" aria-label={`Mã QR kết nối TCP ${ip}:${port}`}>
      <svg
        width={size}
        height={size}
        viewBox={`0 0 ${viewSize} ${viewSize}`}
        shapeRendering="crispEdges"
        role="img"
        aria-label={`Mã QR ghép nối TCP Socket Server ${ip}:${port} PIN ${pin}`}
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
      <div className="qr-caption mono-num" style={{ textAlign: 'center', wordBreak: 'break-all' }}>
        {ip}:{port} · PIN {pin}
      </div>
      <div style={{ marginTop: 2, fontSize: 11, fontWeight: 600, color: '#0E695F', textAlign: 'center' }}>
        TCP Socket LAN{wifiSsid ? ` · ${wifiSsid}` : ''}
      </div>
    </div>
  );
}
