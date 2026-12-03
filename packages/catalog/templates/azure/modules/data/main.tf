# One serverless Cosmos DB account per table node, with Entra ID access only.
resource "azurerm_cosmosdb_account" "this" {
  #checkov:skip=CKV_AZURE_140:False positive; local_authentication_enabled is false below.
  #checkov:skip=CKV_AZURE_99:Public access is off when only workloads in the network reach it; otherwise Entra ID roles only.
  #checkov:skip=CKV_AZURE_101:Public access is off when only workloads in the network reach it; otherwise Entra ID roles only.
  #checkov:skip=CKV_AZURE_100:Encrypted with Microsoft-managed keys.
  for_each = var.tables

  name                               = "${substr(replace("${var.name}-${each.key}", "_", "-"), 0, 37)}-${var.suffix}"
  location                           = var.location
  resource_group_name                = var.resource_group_name
  offer_type                         = "Standard"
  kind                               = "GlobalDocumentDB"
  local_authentication_enabled       = false
  access_key_metadata_writes_enabled = false
  public_network_access_enabled      = !each.value.private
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
  count = length(var.queues) + length(var.topics) > 0 ? 1 : 0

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

resource "azurerm_servicebus_topic" "this" {
  for_each = var.topics

  name         = each.key
  namespace_id = azurerm_servicebus_namespace.this[0].id
}

# A subscription forwards each topic message to its queue.
resource "azurerm_servicebus_subscription" "this" {
  for_each = var.subscriptions

  name               = each.value.queue
  topic_id           = azurerm_servicebus_topic.this[each.value.topic].id
  max_delivery_count = 10
  forward_to         = azurerm_servicebus_queue.this[each.value.queue].name
}

# Database administrator passwords are generated at apply time, written straight to the server
# and a vault through write-only arguments, and never stored in state or files.
# The fixed prefix guarantees the character classes the servers demand; the rest is random.
ephemeral "random_password" "sql" {
  for_each = var.sql_databases

  length  = 32
  special = false
}

#trivy:ignore:AVD-AZU-0013 Terraform writes the password through the vault's data plane; Entra ID roles control access.
resource "azurerm_key_vault" "sql" {
  #checkov:skip=CKV_AZURE_109:Terraform writes the password through the vault's data plane; Entra ID roles control access.
  #checkov:skip=CKV_AZURE_189:Terraform writes the password through the vault's data plane; Entra ID roles control access.
  #checkov:skip=CKV2_AZURE_32:Terraform writes the password through the vault's data plane; Entra ID roles control access.
  for_each = var.sql_databases

  name                       = "kv-db-${substr(replace(each.key, "_", ""), 0, 9)}-${var.suffix}"
  location                   = var.location
  resource_group_name        = var.resource_group_name
  tenant_id                  = var.tenant_id
  sku_name                   = "standard"
  rbac_authorization_enabled = true
  purge_protection_enabled   = true
  tags                       = var.tags
}

# The deployer needs to write the password.
resource "azurerm_role_assignment" "sql_vault_writer" {
  for_each = var.sql_databases

  principal_id         = var.deployer_object_id
  role_definition_name = "Key Vault Secrets Officer"
  scope                = azurerm_key_vault.sql[each.key].id
}

resource "azurerm_key_vault_secret" "sql" {
  #checkov:skip=CKV_AZURE_41:Rotating the password means a new write-only version, not an expiry date.
  for_each = var.sql_databases

  name             = "admin-password"
  key_vault_id     = azurerm_key_vault.sql[each.key].id
  content_type     = "text/plain"
  value_wo         = "Aa1${ephemeral.random_password.sql[each.key].result}"
  value_wo_version = 1

  depends_on = [azurerm_role_assignment.sql_vault_writer]
}

resource "azurerm_private_dns_zone" "sql" {
  for_each = var.sql_databases

  name                = "${var.name}-${replace(each.key, "_", "-")}.private.${each.value.engine}.database.azure.com"
  resource_group_name = var.resource_group_name
  tags                = var.tags
}

resource "azurerm_private_dns_zone_virtual_network_link" "sql" {
  for_each = var.sql_databases

  name                = "network"
  private_dns_zone_id = azurerm_private_dns_zone.sql[each.key].id
  virtual_network_id  = var.vnet_id
  tags                = var.tags
}

resource "azurerm_mysql_flexible_server" "this" {
  #checkov:skip=CKV_AZURE_94:Geo-redundant backup is a DR choice made per design.
  #checkov:skip=CKV_AZURE_53:False positive; public_network_access is Disabled below.
  #checkov:skip=CKV2_AZURE_56:Private through a delegated subnet instead of a private endpoint.
  for_each = { for k, v in var.sql_databases : k => v if v.engine == "mysql" }

  name                              = "${var.name}-${replace(each.key, "_", "-")}-${var.suffix}"
  location                          = var.location
  resource_group_name               = var.resource_group_name
  version                           = "8.4"
  sku_name                          = each.value.sku_name
  administrator_login               = "dbadmin"
  administrator_password_wo         = "Aa1${ephemeral.random_password.sql[each.key].result}"
  administrator_password_wo_version = 1
  backup_retention_days             = each.value.backup_retention_days
  delegated_subnet_id               = each.value.subnet_id
  private_dns_zone_id               = azurerm_private_dns_zone.sql[each.key].id
  public_network_access             = "Disabled"
  tags                              = var.tags

  storage {
    size_gb           = each.value.storage_gb
    auto_grow_enabled = true
  }

  dynamic "high_availability" {
    for_each = each.value.multi_zone ? [1] : []
    content {
      mode = "ZoneRedundant"
    }
  }

  depends_on = [azurerm_private_dns_zone_virtual_network_link.sql]

  # stateful
}

resource "azurerm_mysql_flexible_server_configuration" "tls" {
  for_each = azurerm_mysql_flexible_server.this

  name                = "require_secure_transport"
  resource_group_name = var.resource_group_name
  server_name         = each.value.name
  value               = "ON"
}

resource "azurerm_postgresql_flexible_server" "this" {
  #checkov:skip=CKV_AZURE_136:Geo-redundant backup is a DR choice made per design.
  #checkov:skip=CKV2_AZURE_57:Private through a delegated subnet instead of a private endpoint.
  for_each = { for k, v in var.sql_databases : k => v if v.engine == "postgresql" }

  name                              = "${var.name}-${replace(each.key, "_", "-")}-${var.suffix}"
  location                          = var.location
  resource_group_name               = var.resource_group_name
  version                           = "17"
  sku_name                          = each.value.sku_name
  storage_mb                        = each.value.storage_gb * 1024
  administrator_login               = "dbadmin"
  administrator_password_wo         = "Aa1${ephemeral.random_password.sql[each.key].result}"
  administrator_password_wo_version = 1
  backup_retention_days             = each.value.backup_retention_days
  delegated_subnet_id               = each.value.subnet_id
  private_dns_zone_id               = azurerm_private_dns_zone.sql[each.key].id
  public_network_access_enabled     = false
  auto_grow_enabled                 = true
  tags                              = var.tags

  dynamic "high_availability" {
    for_each = each.value.multi_zone ? [1] : []
    content {
      mode = "ZoneRedundant"
    }
  }

  depends_on = [azurerm_private_dns_zone_virtual_network_link.sql]

  # stateful
}

# Object storage: private containers, versioning and Entra ID access only.
#trivy:ignore:AVD-AZU-0012 Public access is off when only workloads in the network reach it; otherwise Entra ID roles only.
resource "azurerm_storage_account" "objects" {
  #checkov:skip=CKV_AZURE_33:Holds blobs only.
  #checkov:skip=CKV_AZURE_59:Public access is off when only workloads in the network reach it; otherwise Entra ID roles only.
  #checkov:skip=CKV2_AZURE_33:Public access is off when only workloads in the network reach it; otherwise Entra ID roles only.
  #checkov:skip=CKV2_AZURE_1:Encrypted with Microsoft-managed keys.
  #checkov:skip=CKV_AZURE_206:Replication follows the design's zone setting.
  for_each = var.buckets

  name                            = "st${substr(replace(replace(each.key, "_", ""), "-", ""), 0, 16)}${var.suffix}"
  location                        = var.location
  resource_group_name             = var.resource_group_name
  account_tier                    = "Standard"
  account_replication_type        = var.zone_redundant ? "ZRS" : "LRS"
  min_tls_version                 = "TLS1_2"
  https_traffic_only_enabled      = true
  shared_access_key_enabled       = false
  public_network_access_enabled   = !each.value.private
  allow_nested_items_to_be_public = false
  local_user_enabled              = false
  tags                            = var.tags

  blob_properties {
    versioning_enabled = each.value.versioning

    delete_retention_policy {
      days = 7
    }

    container_delete_retention_policy {
      days = 7
    }
  }

  sas_policy {
    expiration_period = "01.00:00:00"
  }

  # stateful
}

resource "azurerm_storage_container" "objects" {
  #checkov:skip=CKV2_AZURE_21:Blob read logging is a cost choice left to the owner.
  for_each = var.buckets

  name                  = "data"
  storage_account_id    = azurerm_storage_account.objects[each.key].id
  container_access_type = "private"
}

resource "azurerm_storage_management_policy" "objects" {
  for_each = { for k, v in var.buckets : k => v if v.versioning }

  storage_account_id = azurerm_storage_account.objects[each.key].id

  rule {
    name    = "expire-old-versions"
    enabled = true

    filters {
      blob_types = ["blockBlob"]
    }

    actions {
      version {
        delete_after_days_since_creation = each.value.noncurrent_expiry_days
      }
    }
  }
}

resource "azurerm_managed_redis" "this" {
  for_each = var.caches

  name                      = "${var.name}-${replace(each.key, "_", "-")}-${var.suffix}"
  location                  = var.location
  resource_group_name       = var.resource_group_name
  sku_name                  = each.value.sku_name
  high_availability_enabled = each.value.multi_zone
  public_network_access     = "Disabled"
  tags                      = var.tags

  default_database {
    access_keys_authentication_enabled = false
    client_protocol                    = "Encrypted"
  }
}

resource "azurerm_managed_redis_access_policy_assignment" "this" {
  for_each = var.cache_access

  managed_redis_id = azurerm_managed_redis.this[each.value.cache].id
  object_id        = each.value.principal_id
}

resource "azurerm_private_dns_zone" "redis" {
  count = length(var.caches) > 0 ? 1 : 0

  name                = "privatelink.redis.azure.net"
  resource_group_name = var.resource_group_name
  tags                = var.tags
}

resource "azurerm_private_dns_zone_virtual_network_link" "redis" {
  count = length(var.caches) > 0 ? 1 : 0

  name                = "network"
  private_dns_zone_id = azurerm_private_dns_zone.redis[0].id
  virtual_network_id  = var.vnet_id
  tags                = var.tags
}

resource "azurerm_private_endpoint" "redis" {
  for_each = var.caches

  name                = "${var.name}-${replace(each.key, "_", "-")}"
  location            = var.location
  resource_group_name = var.resource_group_name
  subnet_id           = each.value.subnet_id
  tags                = var.tags

  private_service_connection {
    name                           = "redis"
    private_connection_resource_id = azurerm_managed_redis.this[each.key].id
    subresource_names              = ["redisEnterprise"]
    is_manual_connection           = false
  }

  private_dns_zone_group {
    name                 = "redis"
    private_dns_zone_ids = [azurerm_private_dns_zone.redis[0].id]
  }
}

# Stores reached only from inside the network get a private endpoint, and their public
# endpoint is closed above. Name resolution goes through private DNS zones linked to the network.
locals {
  private_tables  = { for k, v in var.tables : k => v if v.private }
  private_buckets = { for k, v in var.buckets : k => v if v.private }
  private_zones = merge(
    length(local.private_tables) > 0 ? { cosmos = "privatelink.documents.azure.com" } : {},
    length(local.private_buckets) > 0 ? { blob = "privatelink.blob.core.windows.net" } : {},
  )
}

resource "azurerm_private_dns_zone" "stores" {
  for_each = local.private_zones

  name                = each.value
  resource_group_name = var.resource_group_name
  tags                = var.tags
}

resource "azurerm_private_dns_zone_virtual_network_link" "stores" {
  for_each = local.private_zones

  name                = "network"
  private_dns_zone_id = azurerm_private_dns_zone.stores[each.key].id
  virtual_network_id  = var.vnet_id
  tags                = var.tags
}

resource "azurerm_private_endpoint" "tables" {
  for_each = local.private_tables

  name                = "${var.name}-${replace(each.key, "_", "-")}-cosmos"
  location            = var.location
  resource_group_name = var.resource_group_name
  subnet_id           = var.endpoint_subnet_id
  tags                = var.tags

  private_service_connection {
    name                           = "cosmos"
    private_connection_resource_id = azurerm_cosmosdb_account.this[each.key].id
    subresource_names              = ["Sql"]
    is_manual_connection           = false
  }

  private_dns_zone_group {
    name                 = "cosmos"
    private_dns_zone_ids = [azurerm_private_dns_zone.stores["cosmos"].id]
  }
}

resource "azurerm_private_endpoint" "buckets" {
  for_each = local.private_buckets

  name                = "${var.name}-${replace(each.key, "_", "-")}-blob"
  location            = var.location
  resource_group_name = var.resource_group_name
  subnet_id           = var.endpoint_subnet_id
  tags                = var.tags

  private_service_connection {
    name                           = "blob"
    private_connection_resource_id = azurerm_storage_account.objects[each.key].id
    subresource_names              = ["blob"]
    is_manual_connection           = false
  }

  private_dns_zone_group {
    name                 = "blob"
    private_dns_zone_ids = [azurerm_private_dns_zone.stores["blob"].id]
  }
}
