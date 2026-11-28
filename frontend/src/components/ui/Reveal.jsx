// Staggered entrance. `i` is the position in the sequence: higher numbers appear later.
// The animation itself lives in styles/animations.css (.reveal); this only sets the delay.
export default function Reveal({ i = 0, as: Tag = "div", className = "", children, ...rest }) {
  return (
    <Tag className={`reveal ${className}`} style={{ "--i": i }} {...rest}>
      {children}
    </Tag>
  );
}

// Headline line that slides up from behind a mask.
export function MaskLine({ i = 0, children }) {
  return (
    <span className="mask" style={{ "--i": i }}>
      <span>{children}</span>
    </span>
  );
}
