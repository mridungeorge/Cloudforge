# Each Flex Consumption function app has its own plan and storage account.
#trivy:ignore:AVD-AZU-0012 No virtual network in this design; shared keys are disabled.
resource "azurerm_storage_account" "this" {
  #checkov:skip=CKV_AZURE_33:The account holds deployment packages; no queues are used.
  #checkov:skip=CKV_AZURE_59:This design has no virtual network; shared keys are disabled instead.
  #checkov:skip=CKV2_AZURE_33:A private endpoint needs a virtual network, which this design does not draw.
  #checkov:skip=CKV2_AZURE_1:Encrypted with Microsoft-managed keys.
  #checkov:skip=CKV_AZURE_206:Replication follows the design's zone setting.
  for_each = var.functions

  name                            = "st${substr(replace(replace(each.key, "_", ""), "-", ""), 0, 16)}${var.suffix}"
  location                        = var.location
  resource_group_name             = var.resource_group_name
  account_tier                    = "Standard"
  account_replication_type        = var.zone_redundant ? "ZRS" : "LRS"
  min_tls_version                 = "TLS1_2"
  https_traffic_only_enabled      = true
  shared_access_key_enabled       = false
  allow_nested_items_to_be_public = false
  local_user_enabled              = false
  tags                            = var.tags

  blob_properties {
    delete_retention_policy {
      days = 7
    }
  }

  sas_policy {
    expiration_period = "01.00:00:00"
  }
}

resource "azurerm_storage_container" "this" {
  #checkov:skip=CKV2_AZURE_21:Deployment packages only; blob read logging adds cost without a consumer.
  for_each = var.functions

  name                  = "deployments"
  storage_account_id    = azurerm_storage_account.this[each.key].id
  container_access_type = "private"
}

# The Functions host needs its own storage and nothing else's.
resource "azurerm_role_assignment" "storage" {
  for_each = var.functions

  principal_id         = each.value.principal_id
  principal_type       = "ServicePrincipal"
  role_definition_name = "Storage Blob Data Owner"
  scope                = azurerm_storage_account.this[each.key].id
}

resource "azurerm_application_insights" "this" {
  name                         = "${var.name}-insights"
  location                     = var.location
  resource_group_name          = var.resource_group_name
  application_type             = "web"
  workspace_id                 = var.workspace_id
  local_authentication_enabled = false
  tags                         = var.tags
}

resource "azurerm_service_plan" "this" {
  #checkov:skip=CKV_AZURE_212:Flex Consumption manages instance counts itself.
  #checkov:skip=CKV_AZURE_225:Zone balancing follows the design's zone setting.
  #checkov:skip=CKV_AZURE_211:Flex Consumption is the serverless plan.
  for_each = var.functions

  name                   = "${var.name}-${each.key}"
  location               = var.location
  resource_group_name    = var.resource_group_name
  os_type                = "Linux"
  sku_name               = "FC1"
  zone_balancing_enabled = var.zone_redundant
  tags                   = var.tags
}

resource "azurerm_function_app_flex_consumption" "this" {
  for_each = var.functions

  name                = "${var.name}-${each.key}-${var.suffix}"
  location            = var.location
  resource_group_name = var.resource_group_name
  service_plan_id     = azurerm_service_plan.this[each.key].id

  runtime_name           = each.value.runtime_name
  runtime_version        = each.value.runtime_version
  instance_memory_in_mb  = each.value.memory_mb
  maximum_instance_count = 40

  storage_container_type            = "blobContainer"
  storage_container_endpoint        = "${azurerm_storage_account.this[each.key].primary_blob_endpoint}${azurerm_storage_container.this[each.key].name}"
  storage_authentication_type       = "UserAssignedIdentity"
  storage_user_assigned_identity_id = each.value.identity_id

  https_only                                     = true
  webdeploy_publish_basic_authentication_enabled = false

  identity {
    type         = "UserAssigned"
    identity_ids = [each.value.identity_id]
  }

  app_settings = merge(
    {
      AzureWebJobsStorage__accountName          = azurerm_storage_account.this[each.key].name
      AzureWebJobsStorage__credential           = "managedidentity"
      AzureWebJobsStorage__clientId             = each.value.client_id
      AzureFunctionsJobHost__functionTimeout    = each.value.timeout
      APPLICATIONINSIGHTS_CONNECTION_STRING     = azurerm_application_insights.this.connection_string
      APPLICATIONINSIGHTS_AUTHENTICATION_STRING = "ClientId=${each.value.client_id};Authorization=AAD"
      AZURE_CLIENT_ID                           = each.value.client_id
    },
    each.value.settings
  )

  site_config {
    minimum_tls_version           = "1.2"
    scm_minimum_tls_version       = "1.2"
    http2_enabled                 = true
    ip_restriction_default_action = "Deny"

    # Only API-backed functions accept inbound calls, and only from API Management.
    dynamic "ip_restriction" {
      for_each = each.value.behind_gateway ? [1] : []
      content {
        name        = "api-management"
        priority    = 100
        action      = "Allow"
        service_tag = "ApiManagement"
      }
    }
  }

  # Callers must present a token for the backend registration, issued to the gateway identity.
  dynamic "auth_settings_v2" {
    for_each = each.value.behind_gateway ? [1] : []
    content {
      auth_enabled           = true
      require_authentication = true
      require_https          = true
      unauthenticated_action = "Return401"

      active_directory_v2 {
        client_id            = var.backend_client_id
        tenant_auth_endpoint = "https://login.microsoftonline.com/${var.tenant_id}/v2.0"
        allowed_applications = [var.gateway_client_id]
        allowed_audiences    = [var.backend_client_id]
      }

      login {}
    }
  }

  tags = var.tags

  depends_on = [azurerm_role_assignment.storage]
}
