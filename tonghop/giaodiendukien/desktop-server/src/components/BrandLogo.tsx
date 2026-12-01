interface BrandLogoProps {
  size?: number;
  className?: string;
}

/**
 * Bespoke Maison FEFO crest: Deep Emerald Velvet medallion with Brushed Champagne Gold
 * double-rim, culinary cloche dome, botanical freshness leaf, and star finial.
 */
export function BrandLogo({ size = 30, className }: BrandLogoProps) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 48 48"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className={className}
      aria-hidden="true"
    >
      <defs>
        <linearGradient id="mf-bg-dsk" x1="6" y1="4" x2="42" y2="44" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#14564E" />
          <stop offset="55%" stopColor="#0A332F" />
          <stop offset="100%" stopColor="#051C1A" />
        </linearGradient>
        <linearGradient id="mf-gold-dsk" x1="8" y1="6" x2="40" y2="42" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#F5E1A8" />
          <stop offset="48%" stopColor="#D6AE5B" />
          <stop offset="100%" stopColor="#A67C2E" />
        </linearGradient>
      </defs>
      {/* Crest medallion base */}
      <rect x="2" y="2" width="44" height="44" rx="12" fill="url(#mf-bg-dsk)" />
      {/* Outer brushed gold rim */}
      <rect
        x="2.75"
        y="2.75"
        width="42.5"
        height="42.5"
        rx="11.25"
        stroke="url(#mf-gold-dsk)"
        strokeWidth="1.5"
      />
      {/* Inner filigree hairline */}
      <rect
        x="5.5"
        y="5.5"
        width="37"
        height="37"
        rx="8.5"
        stroke="url(#mf-gold-dsk)"
        strokeOpacity="0.32"
        strokeWidth="0.9"
      />
      {/* Top 4-point star finial */}
      <path
        d="M24 9.5L25.1 12.4L28 13.5L25.1 14.6L24 17.5L22.9 14.6L20 13.5L22.9 12.4L24 9.5Z"
        fill="url(#mf-gold-dsk)"
      />
      {/* Culinary cloche dome */}
      <path
        d="M12.5 31.5C12.5 24.6 17.65 19.2 24 19.2C30.35 19.2 35.5 24.6 35.5 31.5"
        stroke="url(#mf-gold-dsk)"
        strokeWidth="2.1"
        strokeLinecap="round"
      />
      {/* Botanical freshness leaf inside cloche */}
      <path
        d="M24 29.8C24 25.6 26.6 23 30.2 22.8C29.8 26.4 27.6 29.2 24 29.8Z"
        fill="url(#mf-gold-dsk)"
        fillOpacity="0.9"
      />
      <path
        d="M24 29.8C24 26.3 21.8 24.1 18.8 23.9C19.1 26.9 21 29.2 24 29.8Z"
        fill="#7CE6CE"
        fillOpacity="0.88"
      />
      {/* Serving platter base line */}
      <path
        d="M10.5 34.2H37.5"
        stroke="url(#mf-gold-dsk)"
        strokeWidth="2"
        strokeLinecap="round"
      />
      <path
        d="M17.5 37.4H30.5"
        stroke="url(#mf-gold-dsk)"
        strokeOpacity="0.65"
        strokeWidth="1.4"
        strokeLinecap="round"
      />
    </svg>
  );
}
