const toolLabels = {
  search_sections: "Search sections",
  get_section: "Read section",
  view_toc: "Browse chapters",
  get_act: "Find Act",
};

export function initialSteps() {
  return [
    { phase: "intent", status: "running", label: "Understanding the question" },
    { phase: "rag", status: "pending", label: "Waiting to search the legal index" },
  ];
}

function searchLabel({ status, count }) {
  switch (status) {
    case "complete":
      return count > 0
        ? `Found ${count} matching section${count === 1 ? "" : "s"}`
        : "Search finished without a result count";
    case "failed":
      return "Legal search unavailable";
    case "empty":
      return "No matching sections in the initial search";
    case "skipped":
      return "Initial search skipped for this question";
    default:
      return "Searching the legal index";
  }
}

export function updateSteps(steps, event, data) {
  if (event === "phase") {
    return steps.map((step) => {
      if (step.phase !== data.phase) return step;
      if (step.phase === "intent") {
        const label = {
          complete: "Question processed",
          fallback: "Using the original question for search",
        }[data.status] || "Understanding the question";
        return { ...step, status: data.status, label };
      }
      const status = data.status === "complete" && !(data.count > 0) ? "unknown" : data.status;
      return { ...step, status, label: searchLabel(data) };
    });
  }
  if (event === "thinking_start") {
    return [...steps, {
      id: data.id, tool: data.tool, label: toolLabels[data.tool] || data.tool,
      args: data.args, status: "running",
    }];
  }
  if (event === "thinking_end") {
    const index = steps.findIndex((s) => s.status === "running" && s.tool === data.tool &&
      (!data.id || s.id === data.id));
    return steps.map((step, i) => {
      if (i !== index) return step;
      const suffix = { failed: " (failed)", empty: " (no matches)" }[data.status] || "";
      return { ...step, status: data.status || "unknown", label: step.label + suffix };
    });
  }
  return steps;
}
