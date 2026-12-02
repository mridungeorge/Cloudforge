data "azurerm_client_config" "current" {}

# Several Azure names are global. One stable suffix keeps them unique.
resource "random_string" "suffix" {
  length  = 6
  upper   = false
  special = false
}

resource "azurerm_resource_group" "this" {
  name     = "${var.name}-rg"
  location = var.location
  tags     = var.tags
}

resource "azurerm_log_analytics_workspace" "this" {
  name                         = "${var.name}-logs"
  location                     = azurerm_resource_group.this.location
  resource_group_name          = azurerm_resource_group.this.name
  sku                          = "PerGB2018"
  retention_in_days            = min(var.log_retention_days, 730)
  local_authentication_enabled = false
  tags                         = var.tags
}

# One vault per secrets node. Values are written outside Terraform so they never reach state.
#trivy:ignore:AVD-AZU-0013 No virtual network in this design; Entra ID roles control access.
resource "azurerm_key_vault" "this" {
  #checkov:skip=CKV_AZURE_109:This design has no virtual network, so access is limited by Entra ID roles.
  #checkov:skip=CKV_AZURE_189:This design has no virtual network, so access is limited by Entra ID roles.
  #checkov:skip=CKV2_AZURE_32:A private endpoint needs a virtual network, which this design does not draw.
  for_each = var.secrets

  name                       = "kv-${substr(replace(each.key, "_", ""), 0, 12)}-${random_string.suffix.result}"
  location                   = azurerm_resource_group.this.location
  resource_group_name        = azurerm_resource_group.this.name
  tenant_id                  = data.azurerm_client_config.current.tenant_id
  sku_name                   = "standard"
  rbac_authorization_enabled = true
  purge_protection_enabled   = true
  soft_delete_retention_days = each.value.recovery_window_days
  tags                       = var.tags
}

# Vault for the design's encryption keys.
#trivy:ignore:AVD-AZU-0013 No virtual network in this design; Entra ID roles control access.
resource "azurerm_key_vault" "keys" {
  #checkov:skip=CKV_AZURE_109:This design has no virtual network, so access is limited by Entra ID roles.
  #checkov:skip=CKV_AZURE_189:This design has no virtual network, so access is limited by Entra ID roles.
  #checkov:skip=CKV2_AZURE_32:A private endpoint needs a virtual network, which this design does not draw.
  count = length(var.kms_keys) > 0 ? 1 : 0

  name                       = "kv-keys-${random_string.suffix.result}"
  location                   = azurerm_resource_group.this.location
  resource_group_name        = azurerm_resource_group.this.name
  tenant_id                  = data.azurerm_client_config.current.tenant_id
  sku_name                   = "standard"
  rbac_authorization_enabled = true
  purge_protection_enabled   = true
  soft_delete_retention_days = 90
  tags                       = var.tags
}

resource "azurerm_key_vault_key" "this" {
  #checkov:skip=CKV_AZURE_112:Software keys; HSM keys need the premium vault tier.
  #checkov:skip=CKV_AZURE_40:The key rotates on a schedule instead of expiring.
  for_each = var.kms_keys

  name         = replace(each.key, "_", "-")
  key_vault_id = azurerm_key_vault.keys[0].id
  key_type     = "RSA"
  key_size     = 3072
  key_opts     = ["decrypt", "encrypt", "sign", "unwrapKey", "verify", "wrapKey"]

  rotation_policy {
    automatic {
      time_before_expiry = "P30D"
    }
    expire_after         = "P1Y"
    notify_before_expiry = "P29D"
  }
}

# One identity per workload. No client secrets exist.
resource "azurerm_user_assigned_identity" "this" {
  for_each = var.workload_roles

  name                = "${var.name}-${replace(each.key, ".", "-")}"
  location            = azurerm_resource_group.this.location
  resource_group_name = azurerm_resource_group.this.name
  tags                = var.tags
}

# Exactly the roles each workload's edges call for, each scoped to one resource.
resource "azurerm_role_assignment" "this" {
  for_each = merge([
    for node, workload in var.workload_roles : {
      for key, assignment in workload.assignments :
      "${node}.${key}" => merge(assignment, { node = node })
    }
  ]...)

  principal_id         = azurerm_user_assigned_identity.this[each.value.node].principal_id
  principal_type       = "ServicePrincipal"
  role_definition_name = each.value.role
  scope                = each.value.secret == null ? each.value.scope : azurerm_key_vault.this[each.value.secret].id
}
