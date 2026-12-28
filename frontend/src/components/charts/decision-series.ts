/** The three decisions, with the same look in the chart and in the mix. */
export const DECISION_SERIES = [
  {
    key: "approve",
    label: "Approve",
    color: "var(--color-series)",
    soft: "var(--color-series-soft)",
    className: "bg-series-soft",
  },
  {
    key: "review",
    label: "Review",
    color: "var(--color-series-other)",
    soft: "var(--color-series-other-soft)",
    className: "bg-series-other-soft",
  },
  {
    key: "decline",
    label: "Decline",
    color: "var(--color-rose)",
    soft: "var(--color-series-other)",
    className: "bg-rose text-panel",
  },
] as const;
