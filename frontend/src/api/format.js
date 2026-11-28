const date = new Intl.DateTimeFormat("en-IN", { day: "2-digit", month: "short", year: "numeric" });

export function formatDate(value) {
  return value ? date.format(new Date(value)) : "No date";
}

// Maps the backend's processing statuses onto the three states people care about.
export function meetingStatus(status) {
  if (status === "COMPLETED") return { label: "Completed", kind: "done" };
  if (status === "FAILED") return { label: "Failed", kind: "failed" };
  if (status === "UPLOADED" || status === "QUEUED") return { label: "Queued", kind: "" };
  return { label: "Processing", kind: "progress" };
}
