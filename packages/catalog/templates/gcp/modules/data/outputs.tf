output "table_names" {
  description = "Database name by node."
  value       = { for k, v in google_firestore_database.this : k => v.name }
}

output "queue_topics" {
  description = "Topic id by queue node."
  value       = { for k, v in google_pubsub_topic.queue : k => v.id }
}

output "queue_subscriptions" {
  description = "Subscription name by queue node."
  value       = { for k, v in google_pubsub_subscription.queue : k => v.name }
}

output "dead_letter_subscriptions" {
  description = "Dead-letter subscription name by queue node."
  value       = { for k, v in google_pubsub_subscription.dead_letter : k => v.name }
}
