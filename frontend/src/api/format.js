const date = new Intl.DateTimeFormat("en-IN", { day: "2-digit", month: "short", year: "numeric" });

export function formatDate(value) {
  if (!value) return "No date";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? "Date unavailable" : date.format(parsed);
}

// Maps the backend's processing statuses onto the three states people care about.
export function meetingStatus(status) {
  if (status === "COMPLETED") return { label: "Completed", kind: "done" };
  if (status === "FAILED") return { label: "Failed", kind: "failed" };
  if (status === "UPLOADED") return { label: "Ready to process", kind: "" };
  if (status === "QUEUED") return { label: "Queued", kind: "progress" };
  return { label: "Processing", kind: "progress" };
}
