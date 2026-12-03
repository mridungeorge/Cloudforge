output "notification_channel_id" {
  description = "The email channel every alert goes to."
  value       = google_monitoring_notification_channel.email.id
}

output "alert_policy_ids" {
  description = "Alert policies by what they watch."
  value = merge(
    { for k, v in google_monitoring_alert_policy.server_errors : "errors.${k}" => v.id },
    { for k, v in google_monitoring_alert_policy.dead_letters : "dead_letters.${k}" => v.id },
    { for k, v in google_monitoring_alert_policy.database_cpu : "database_cpu.${k}" => v.id },
    { for k, v in google_monitoring_alert_policy.load_balancer_errors : "load_balancer" => v.id },
  )
}
