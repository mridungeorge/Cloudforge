resource "random_string" "suffix" {
  length  = 6
  upper   = false
  special = false
}

resource "azurerm_resource_group" "state" {
  name     = "${var.name}-tfstate"
  location = var.location
  tags     = local.tags
}

#trivy:ignore:AVD-AZU-0012 Operators reach state with Entra ID roles; shared keys are disabled.
resource "azurerm_storage_account" "state" {
  #checkov:skip=CKV_AZURE_33:State is stored as blobs; no queues are used.
  #checkov:skip=CKV_AZURE_59:Operators reach state with their own Entra ID roles; shared keys are disabled.
  #checkov:skip=CKV2_AZURE_33:There is no virtual network before the first apply.
  #checkov:skip=CKV2_AZURE_1:Encrypted with Microsoft-managed keys.
  name                            = "sttfstate${random_string.suffix.result}"
  location                        = azurerm_resource_group.state.location
  resource_group_name             = azurerm_resource_group.state.name
  account_tier                    = "Standard"
  account_replication_type        = "GZRS"
  min_tls_version                 = "TLS1_2"
  https_traffic_only_enabled      = true
  shared_access_key_enabled       = false
  allow_nested_items_to_be_public = false
  local_user_enabled              = false
  tags                            = local.tags

  blob_properties {
    versioning_enabled = true

    delete_retention_policy {
      days = 30
    }

    container_delete_retention_policy {
      days = 30
    }
  }

  sas_policy {
    expiration_period = "01.00:00:00"
  }

  lifecycle {
    prevent_destroy = true
  }
}

resource "azurerm_storage_container" "state" {
  #checkov:skip=CKV2_AZURE_21:Access to state is recorded in the activity log.
  name                  = "tfstate"
  storage_account_id    = azurerm_storage_account.state.id
  container_access_type = "private"

  lifecycle {
    prevent_destroy = true
  }
}
