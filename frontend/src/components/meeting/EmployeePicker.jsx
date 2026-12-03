import { useMemo, useState } from "react";

/** Searchable, keyboard-accessible employee selector styled with MeetFlow's dark UI. */
export default function EmployeePicker({
  employees = [],
  value = [],
  onChange,
  label = "Employee participants",
  hint = "Select everyone who should be included in this meeting.",
}) {
  const [query, setQuery] = useState("");
  const selected = useMemo(() => new Set(value.map(String)), [value]);
  const filtered = useMemo(() => {
    const needle = query.trim().toLowerCase();
    if (!needle) return employees;
    return employees.filter((employee) =>
      [employee.full_name, employee.email, employee.employee_code]
        .filter(Boolean)
        .some((part) => String(part).toLowerCase().includes(needle)),
    );
  }, [employees, query]);

  function toggle(id) {
    const next = new Set(selected);
    const key = String(id);
    if (next.has(key)) next.delete(key);
    else next.add(key);
    onChange?.(Array.from(next));
  }

  return (
    <div className="field employee-picker">
      <div className="employee-picker__heading">
        <span className="label">{label}</span>
        <span className="employee-picker__count">{selected.size} selected</span>
      </div>
      <input
        className="employee-picker__search"
        type="search"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
        placeholder="Search employees by name or email"
        aria-label={`Search ${label.toLowerCase()}`}
      />
      <div className="employee-picker__list" role="group" aria-label={label}>
        {filtered.map((employee) => {
          const id = String(employee.id);
          return (
            <label className="employee-picker__option" key={id}>
              <input
                type="checkbox"
                checked={selected.has(id)}
                onChange={() => toggle(id)}
              />
              <span className="employee-picker__person">
                <strong>{employee.full_name || employee.email || "Unnamed employee"}</strong>
                {employee.email && <small>{employee.email}</small>}
              </span>
            </label>
          );
        })}
        {filtered.length === 0 && (
          <p className="employee-picker__empty">
            {employees.length ? "No employees match that search." : "No active employees found."}
          </p>
        )}
      </div>
      {hint && <small className="muted">{hint}</small>}
    </div>
  );
}
