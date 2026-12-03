// MeetFlow's shared waveform orb. Keep the SVG geometry and native SVG motion
// in sync with backend/app/services/login_approval_logic.py::_orb_svg.
const COUNT = 56;

export default function Orb({ className = "" }) {
  return (
    <svg className={className} viewBox="-110 -110 220 220" aria-hidden="true" focusable="false">
      <defs>
        <radialGradient id="orb-core" cx="35%" cy="30%" r="80%">
          <stop offset="0" stopColor="#29292c" />
          <stop offset="0.72" stopColor="#151516" />
          <stop offset="1" stopColor="#09090a" />
        </radialGradient>
        <linearGradient id="orb-sweep" x1="0" y1="-1" x2="0" y2="1">
          <stop offset="0" stopColor="#ffd000" stopOpacity="0" />
          <stop offset="0.52" stopColor="#ffd000" stopOpacity="0.5" />
          <stop offset="1" stopColor="#ffd000" stopOpacity="0" />
        </linearGradient>
      </defs>

      <circle className="orb__aura" r="72" fill="none" />
      <circle className="orb__core" r="62" fill="url(#orb-core)" stroke="rgba(255,255,255,0.14)" />

      {/* The dot and its short trail revolve together around the stationary core. */}
      <g className="orb__orbit">
        <animateTransform
          className="orb__orbit-rotation"
          attributeName="transform"
          attributeType="XML"
          type="rotate"
          from="0 0 0"
          to="-360 0 0"
          dur="42s"
          calcMode="linear"
          begin="0s"
          restart="always"
          repeatCount="indefinite"
        />
        <circle className="orb__orbit-track" r="77" fill="none" />
        <path className="orb__orbit-sweep" d="M0 -77 A77 77 0 0 1 48 -60" fill="none" stroke="url(#orb-sweep)" strokeWidth="2" strokeLinecap="round" />
        <circle className="orb__orbit-point" cx="0" cy="-77" r="2.1" />
      </g>

      {/* Tick ring rotates around the exact SVG origin; the core never moves. */}
      <g className="orb__ring">
        <animateTransform
          className="orb__ring-rotation"
          attributeName="transform"
          attributeType="XML"
          type="rotate"
          from="0 0 0"
          to="360 0 0"
          dur="90s"
          calcMode="linear"
          begin="0s"
          restart="always"
          repeatCount="indefinite"
        />
        {Array.from({ length: COUNT }, (_, k) => {
          const h = 8 + Math.abs(Math.sin(k * 1.7) * Math.cos(k * 0.45)) * 26;
          const accent = k % 14 === 0;
          const phase = ((k * 7) % 13) * 0.17;
          const extension = Math.max(1.25, h * 0.13);
          return (
            <g key={k} transform={`rotate(${(k * 360) / COUNT}) translate(0 -68)`}>
              <rect
                className={`orb__bar${accent ? " orb__bar--accent" : ""}`}
                x={accent ? "-1.15" : "-0.8"}
                y={-h}
                width={accent ? "2.3" : "1.6"}
                height={h}
                fill={accent ? "#ffd000" : "rgba(255,255,255,0.58)"}
              >
                {/* Extend each line slightly outwards while its inner end stays anchored. */}
                <animate
                  className="orb__bar-pulse-y"
                  attributeName="y"
                  values={`${-h}; ${-(h + extension)}; ${-h}`}
                  keyTimes="0; 0.5; 1"
                  keySplines="0.42 0 0.58 1; 0.42 0 0.58 1"
                  calcMode="spline"
                  dur="4.2s"
                  begin={`${phase}s`}
                  repeatCount="indefinite"
                />
                <animate
                  className="orb__bar-pulse-height"
                  attributeName="height"
                  values={`${h}; ${h + extension}; ${h}`}
                  keyTimes="0; 0.5; 1"
                  keySplines="0.42 0 0.58 1; 0.42 0 0.58 1"
                  calcMode="spline"
                  dur="4.2s"
                  begin={`${phase}s`}
                  repeatCount="indefinite"
                />
              </rect>
            </g>
          );
        })}
      </g>

      <circle className="orb__inner-trace" r="54" fill="none" />
      <circle className="orb__core-glint" cx="-19" cy="-26" r="1.6" />
    </svg>
  );
}
