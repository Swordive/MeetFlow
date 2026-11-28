export default function Frame({ as: Tag = "div", className = "", children, ...rest }) {
  return <Tag className={`frame ${className}`} {...rest}>{children}</Tag>;
}
