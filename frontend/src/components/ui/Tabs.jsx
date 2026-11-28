// Filter tabs with a yellow underline on the active one (used by Meetings and Tasks later).
export default function Tabs({ tabs, value, onChange }) {
  return (
    <div className="tabs" role="tablist">
      {tabs.map((t) => (
        <button
          key={t.value}
          role="tab"
          aria-selected={value === t.value}
          className={`tab ${value === t.value ? "is-active" : ""}`}
          onClick={() => onChange(t.value)}
          style={{ background: "none", border: 0 }}
        >
          {t.label}
        </button>
      ))}
    </div>
  );
}
