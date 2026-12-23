// Plain names, with units, for the catalog's settings. Anything not listed shows its own name in words.
const LABELS: Record<string, string> = {
  ai_design: "AI design id",
  vcpu: "vCPUs",
  node_vcpu: "vCPUs per node",
  memory_gb: "Memory (GB)",
  node_memory_gb: "Memory per node (GB)",
  memory_mb: "Memory (MB)",
  os_disk_gb: "System disk (GB)",
  storage_gb: "Storage (GB)",
  min_instances: "Fewest instances",
  max_instances: "Most instances",
  min_nodes: "Fewest nodes",
  max_nodes: "Most nodes",
  multi_zone: "Standby in a second zone",
  per_zone: "One in every zone",
  cidr: "IP address range (CIDR)",
  tier: "Reachable from",
  timeout_seconds: "Time limit (seconds)",
  visibility_timeout_seconds: "Retry a message after (seconds)",
  max_receive_count: "Tries before the dead-letter queue",
  noncurrent_expiry_days: "Delete old versions after (days)",
  versioning: "Keep old versions",
  backup_retention_days: "Keep backups for (days)",
  retention_days: "Keep backups for (days)",
  log_retention_days: "Keep logs for (days)",
  recovery_window_days: "Can be restored for (days)",
  deletion_window_days: "Wait before deletion (days)",
  point_in_time_recovery: "Restore to any moment",
  throttle_rps: "Request limit (per second)",
  throttle_burst: "Short burst limit (requests)",
  require_auth: "Callers must sign in",
  rate_limit_per_5_min: "Limit per address (requests per 5 minutes)",
  cache_seconds: "Keep in cache for (seconds)",
  health_check_path: "Health check path",
  container_port: "Container port",
  hours_per_month: "Hours running a month",
};

/** "NAT: per_zone True -> False" in words. */
export function readableChange(change: string): string {
  const match = /^(.+): (\w+) (.+) -> (.+)$/.exec(change);
  if (!match) return change;
  const word = (value: string) => ({ True: "yes", False: "no", None: "none" })[value] ?? value.replaceAll("_", " ");
  return `${match[1]}: ${fieldLabel(match[2]).toLowerCase()}, from ${word(match[3])} to ${word(match[4])}`;
}

export function fieldLabel(name: string): string {
  if (LABELS[name]) return LABELS[name];
  const words = name.replaceAll("_", " ").replace(/\bgb\b/g, "GB").replace(/\bms\b/g, "(ms)");
  return words.charAt(0).toUpperCase() + words.slice(1);
}
