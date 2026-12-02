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
