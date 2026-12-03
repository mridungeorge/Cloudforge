output "sql_hosts" {
  description = "Private address by database node."
  value       = { for k, v in google_sql_database_instance.this : k => v.private_ip_address }
}

output "sql_secret_ids" {
  description = "Password secret id by database node."
  value       = { for k, v in google_secret_manager_secret.sql : k => v.id }
}

output "sql_instance_names" {
  description = "Instance name by database node."
  value       = { for k, v in google_sql_database_instance.this : k => v.name }
}

output "cache_hosts" {
  description = "Private address by cache node."
  value       = { for k, v in google_redis_instance.this : k => v.host }
}

output "cache_ports" {
  description = "Port by cache node."
  value       = { for k, v in google_redis_instance.this : k => v.port }
}
