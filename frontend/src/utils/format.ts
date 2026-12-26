export function formatInt(value: number): string {
  return new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 }).format(value);
}

export function formatDzd(value: number): string {
  return `${new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 }).format(value)} DZD`;
}

export function formatCompactDzd(value: number): string {
  if (Math.abs(value) >= 1_000_000) {
    return `${(value / 1_000_000).toFixed(1)}M DZD`;
  }
  if (Math.abs(value) >= 1_000) {
    return `${(value / 1_000).toFixed(1)}K DZD`;
  }
  return formatDzd(value);
}

export function formatPercent(rate: number, digits = 2): string {
  return `${(rate * 100).toFixed(digits)}%`;
}

const ANOMALY_TYPE_LABELS: Record<string, string> = {
  INTERRUPTION: "Service Interruption",
  SPIKE_DECLINED: "Decline Rate Spike",
  DROP_VOLUME: "Activity Drop",
  ATYPICAL_SURGE: "Unusual Surge",
  SPIKE_AMOUNT: "Ticket Amount Spike",
  SPIKE_CANCELLED: "Cancellation Spike",
  CHANNEL_SHIFT: "Channel Mix Shift",
  MULTIVARIATE_SHIFT: "Combined Pattern Shift",
  COLD_START_DEVIATION: "Cold-Start Deviation",
  NORMAL: "Normal Operation",
};

export function formatAnomalyLabel(code: string): string {
  return ANOMALY_TYPE_LABELS[code] ?? code.replace(/_/g, " ");
}
