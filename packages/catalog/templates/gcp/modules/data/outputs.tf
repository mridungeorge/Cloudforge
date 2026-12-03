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

output "topic_ids" {
  description = "Fan-out topic id by node."
  value       = { for k, v in google_pubsub_topic.fan_out : k => v.id }
}

output "bucket_names" {
  description = "Bucket name by node."
  value       = { for k, v in google_storage_bucket.this : k => v.name }
}
