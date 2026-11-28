// The one decorative visual: a ring of audio-waveform bars around a dark disc.
// Bars are static geometry; the slow rotation and pulsing are CSS (animations.css).
const COUNT = 56;

export default function Orb({ className = "" }) {
  return (
    <svg className={className} viewBox="-110 -110 220 220" aria-hidden="true">
      <defs>
        <radialGradient id="orb-core" cx="35%" cy="30%" r="80%">
          <stop offset="0" stopColor="#2c2c2f" />
          <stop offset="1" stopColor="#0a0a0b" />
        </radialGradient>
      </defs>
      <circle r="62" fill="url(#orb-core)" stroke="rgba(255,255,255,0.12)" />
      <g className="orb__ring">
        <circle r="105" fill="none" />
        {Array.from({ length: COUNT }, (_, k) => {
          const h = 8 + Math.abs(Math.sin(k * 1.7) * Math.cos(k * 0.45)) * 26;
          return (
            <g key={k} transform={`rotate(${(k * 360) / COUNT}) translate(0 -68)`}>
              <rect
                className="orb__bar"
                x="-0.8" y={-h} width="1.6" height={h}
                fill={k % 14 === 0 ? "#ffd000" : "rgba(255,255,255,0.55)"}
                style={{ animationDelay: `${(k % 9) * -0.35}s` }}
              />
            </g>
          );
        })}
      </g>
    </svg>
  );
}
