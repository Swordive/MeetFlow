export default function Label({ children, className = "", ...rest }) {
  return <span className={`label ${className}`} {...rest}>{children}</span>;
}
