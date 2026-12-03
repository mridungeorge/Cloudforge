output "table_account_ids" {
  description = "Cosmos DB account ids by node id."
  value       = { for k, v in azurerm_cosmosdb_account.this : k => v.id }
}

output "table_endpoints" {
  description = "Cosmos DB endpoints by node id."
  value       = { for k, v in azurerm_cosmosdb_account.this : k => v.endpoint }
}

output "queue_ids" {
  description = "Queue ids by node id."
  value       = { for k, v in azurerm_servicebus_queue.this : k => v.id }
}

output "namespace_id" {
  description = "Service Bus namespace id, or null."
  value       = one(azurerm_servicebus_namespace.this[*].id)
}

output "namespace_fqdn" {
  description = "Service Bus host name, or null."
  value       = one([for n in azurerm_servicebus_namespace.this : "${n.name}.servicebus.windows.net"])
}

output "topic_ids" {
  description = "Topic ids by node id."
  value       = { for k, v in azurerm_servicebus_topic.this : k => v.id }
}

output "sql_server_ids" {
  description = "Database server ids by node id."
  value = merge(
    { for k, v in azurerm_mysql_flexible_server.this : k => v.id },
    { for k, v in azurerm_postgresql_flexible_server.this : k => v.id },
  )
}

output "sql_fqdns" {
  description = "Database host names by node id."
  value = merge(
    { for k, v in azurerm_mysql_flexible_server.this : k => v.fqdn },
    { for k, v in azurerm_postgresql_flexible_server.this : k => v.fqdn },
  )
}

output "sql_vault_ids" {
  description = "Vaults that hold each database password, by node id."
  value       = { for k, v in azurerm_key_vault.sql : k => v.id }
}

output "sql_vault_uris" {
  description = "Addresses of those vaults."
  value       = { for k, v in azurerm_key_vault.sql : k => v.vault_uri }
}

output "bucket_ids" {
  description = "Storage account ids by node id."
  value       = { for k, v in azurerm_storage_account.objects : k => v.id }
}

output "bucket_endpoints" {
  description = "Blob endpoints by node id."
  value       = { for k, v in azurerm_storage_account.objects : k => v.primary_blob_endpoint }
}

output "cache_ids" {
  description = "Cache ids by node id."
  value       = { for k, v in azurerm_managed_redis.this : k => v.id }
}

output "cache_hostnames" {
  description = "Cache host names by node id."
  value       = { for k, v in azurerm_managed_redis.this : k => v.hostname }
}
