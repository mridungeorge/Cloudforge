output "alert_topic_arn" {
  description = "Topic that receives alarms."
  value       = aws_sns_topic.alerts.arn
}

output "trail_arn" {
  description = "ARN of the audit trail."
  value       = aws_cloudtrail.this.arn
}
