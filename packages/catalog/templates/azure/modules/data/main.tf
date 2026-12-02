# One serverless Cosmos DB account per table node, with Entra ID access only.
resource "azurerm_cosmosdb_account" "this" {
  #checkov:skip=CKV_AZURE_140:False positive; local_authentication_enabled is false below.
  #checkov:skip=CKV_AZURE_99:This design has no virtual network, so access is limited by Entra ID roles.
  #checkov:skip=CKV_AZURE_101:This design has no virtual network, so access is limited by Entra ID roles.
  #checkov:skip=CKV_AZURE_100:Encrypted with Microsoft-managed keys.
  for_each = var.tables

  name                               = "${substr(replace("${var.name}-${each.key}", "_", "-"), 0, 37)}-${var.suffix}"
  location                           = var.location
  resource_group_name                = var.resource_group_name
  offer_type                         = "Standard"
  kind                               = "GlobalDocumentDB"
  local_authentication_enabled       = false
  access_key_metadata_writes_enabled = false
  minimal_tls_version                = "Tls12"
  automatic_failover_enabled         = true
  tags                               = var.tags

  capabilities {
    name = "EnableServerless"
  }

  consistency_policy {
    consistency_level = "Session"
  }

  geo_location {
    location          = var.location
    failover_priority = 0
    zone_redundant    = var.zone_redundant
  }

  backup {
    type = each.value.continuous_backup_tier == null ? "Periodic" : "Continuous"
    tier = each.value.continuous_backup_tier
  }

  # stateful
}

resource "azurerm_cosmosdb_sql_database" "this" {
  for_each = var.tables

  name                = "app"
  resource_group_name = var.resource_group_name
  account_name        = azurerm_cosmosdb_account.this[each.key].name
}

resource "azurerm_cosmosdb_sql_container" "this" {
  for_each = var.tables

  name                = each.key
  resource_group_name = var.resource_group_name
  account_name        = azurerm_cosmosdb_account.this[each.key].name
  database_name       = azurerm_cosmosdb_sql_database.this[each.key].name
  partition_key_paths = ["/${each.value.partition_key}"]

  # stateful
}

# Data-plane access uses Cosmos DB's own roles. 0..02 is the built-in data contributor.
resource "azurerm_cosmosdb_sql_role_assignment" "this" {
  for_each = var.table_access

  resource_group_name = var.resource_group_name
  account_name        = azurerm_cosmosdb_account.this[each.value.table].name
  role_definition_id  = "${azurerm_cosmosdb_account.this[each.value.table].id}/sqlRoleDefinitions/00000000-0000-0000-0000-000000000002"
  principal_id        = each.value.principal_id
  scope               = azurerm_cosmosdb_account.this[each.value.table].id
}

resource "azurerm_servicebus_namespace" "this" {
  #checkov:skip=CKV_AZURE_199:Encrypted with Microsoft-managed keys.
  #checkov:skip=CKV_AZURE_201:Customer-managed keys need the premium tier.
  #checkov:skip=CKV_AZURE_202:Used by identities, not by the namespace.
  #checkov:skip=CKV_AZURE_204:Private networking needs the premium tier; local keys are disabled instead.
  count = length(var.queues) > 0 ? 1 : 0

  name                = "${var.name}-bus-${var.suffix}"
  location            = var.location
  resource_group_name = var.resource_group_name
  sku                 = "Standard"
  local_auth_enabled  = false
  minimum_tls_version = "1.2"
  tags                = var.tags
}

resource "azurerm_servicebus_queue" "this" {
  for_each = var.queues

  name                                 = each.key
  namespace_id                         = azurerm_servicebus_namespace.this[0].id
  lock_duration                        = "PT${each.value.lock_seconds}S"
  max_delivery_count                   = each.value.max_receive_count
  dead_lettering_on_message_expiration = true
}
