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
  count = length(var.functions) > 0 ? 1 : 0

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
      APPLICATIONINSIGHTS_CONNECTION_STRING     = azurerm_application_insights.this[0].connection_string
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

# Each container service gets its own environment in its own subnet, reachable only from
# inside the network.
resource "azurerm_container_app_environment" "this" {
  for_each = var.container_services

  name                           = "${var.name}-${replace(each.key, "_", "-")}"
  location                       = var.location
  resource_group_name            = var.resource_group_name
  infrastructure_subnet_id       = each.value.subnet_id
  internal_load_balancer_enabled = true
  zone_redundancy_enabled        = var.zone_redundant
  logs_destination               = "log-analytics"
  log_analytics_workspace_id     = var.workspace_id
  tags                           = var.tags

  workload_profile {
    name                  = "Consumption"
    workload_profile_type = "Consumption"
  }
}

resource "azurerm_container_app" "this" {
  for_each = var.container_services

  name                         = substr("${var.name}-${replace(each.key, "_", "-")}", 0, 32)
  resource_group_name          = var.resource_group_name
  container_app_environment_id = azurerm_container_app_environment.this[each.key].id
  revision_mode                = "Single"
  workload_profile_name        = "Consumption"
  tags                         = var.tags

  identity {
    type         = "UserAssigned"
    identity_ids = [each.value.identity_id]
  }

  # "External" here means reachable from the virtual network, because the environment is internal.
  ingress {
    external_enabled           = true
    target_port                = each.value.port
    transport                  = "http"
    allow_insecure_connections = false

    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }

  template {
    min_replicas = each.value.min_instances
    max_replicas = each.value.max_instances

    container {
      name   = "app"
      image  = each.value.image
      cpu    = each.value.cpu
      memory = each.value.memory

      dynamic "env" {
        for_each = merge({ AZURE_CLIENT_ID = each.value.client_id }, each.value.settings)
        content {
          name  = env.key
          value = env.value
        }
      }
    }
  }
}

# The internal environment's names resolve through a private zone in the same network.
resource "azurerm_private_dns_zone" "apps" {
  for_each = var.container_services

  name                = azurerm_container_app_environment.this[each.key].default_domain
  resource_group_name = var.resource_group_name
  tags                = var.tags
}

resource "azurerm_private_dns_a_record" "apps" {
  for_each = var.container_services

  name                = "*"
  private_dns_zone_id = azurerm_private_dns_zone.apps[each.key].id
  ttl                 = 300
  records             = [azurerm_container_app_environment.this[each.key].static_ip_address]
}

resource "azurerm_private_dns_zone_virtual_network_link" "apps" {
  for_each = var.container_services

  name                = "network"
  private_dns_zone_id = azurerm_private_dns_zone.apps[each.key].id
  virtual_network_id  = var.vnet_id
  tags                = var.tags
}

resource "azurerm_linux_virtual_machine_scale_set" "this" {
  #checkov:skip=CKV_AZURE_97:Encryption at host is on; the check does not read the attribute under this name.
  #checkov:skip=CKV_AZURE_49:Password authentication is disabled; only the SSH key below is accepted.
  for_each = var.vm_groups

  name                            = "${var.name}-${replace(each.key, "_", "-")}"
  location                        = var.location
  resource_group_name             = var.resource_group_name
  sku                             = each.value.sku
  instances                       = each.value.min_instances
  zones                           = var.zones
  zone_balance                    = var.zone_redundant
  admin_username                  = "azureuser"
  disable_password_authentication = true
  encryption_at_host_enabled      = true
  secure_boot_enabled             = true
  vtpm_enabled                    = true
  tags                            = merge(var.tags, { role = each.key })

  admin_ssh_key {
    username   = "azureuser"
    public_key = var.admin_ssh_public_key
  }

  source_image_reference {
    publisher = "Canonical"
    offer     = "ubuntu-24_04-lts"
    sku       = "server"
    version   = "latest"
  }

  os_disk {
    caching              = "ReadWrite"
    storage_account_type = "Premium_LRS"
    disk_size_gb         = each.value.os_disk_gb
  }

  identity {
    type         = "UserAssigned"
    identity_ids = [each.value.identity_id]
  }

  # No public address. Port 22 is not open to the internet.
  network_interface {
    name    = "primary"
    primary = true

    ip_configuration {
      name                                         = "internal"
      primary                                      = true
      subnet_id                                    = each.value.subnet_id
      application_gateway_backend_address_pool_ids = each.value.backend_pool_ids
    }
  }

  # The autoscale setting owns the instance count after creation.
  lifecycle {
    ignore_changes = [instances]
  }
}

resource "azurerm_monitor_autoscale_setting" "this" {
  for_each = var.vm_groups

  name                = "${var.name}-${replace(each.key, "_", "-")}"
  location            = var.location
  resource_group_name = var.resource_group_name
  target_resource_id  = azurerm_linux_virtual_machine_scale_set.this[each.key].id
  tags                = var.tags

  profile {
    name = "cpu"

    capacity {
      minimum = each.value.min_instances
      default = each.value.min_instances
      maximum = each.value.max_instances
    }

    dynamic "rule" {
      for_each = {
        Increase = { operator = "GreaterThan", threshold = 70 }
        Decrease = { operator = "LessThan", threshold = 30 }
      }
      content {
        metric_trigger {
          metric_name        = "Percentage CPU"
          metric_resource_id = azurerm_linux_virtual_machine_scale_set.this[each.key].id
          operator           = rule.value.operator
          threshold          = rule.value.threshold
          statistic          = "Average"
          time_aggregation   = "Average"
          time_grain         = "PT1M"
          time_window        = "PT5M"
        }

        scale_action {
          direction = rule.key
          type      = "ChangeCount"
          value     = 1
          cooldown  = "PT5M"
        }
      }
    }
  }
}

resource "azurerm_network_interface" "vm" {
  for_each = var.vms

  name                = "${var.name}-${replace(each.key, "_", "-")}"
  location            = var.location
  resource_group_name = var.resource_group_name
  tags                = var.tags

  # No public address. Port 22 is not open to the internet.
  ip_configuration {
    name                          = "internal"
    subnet_id                     = each.value.subnet_id
    private_ip_address_allocation = "Dynamic"
  }
}

resource "azurerm_linux_virtual_machine" "this" {
  #checkov:skip=CKV_AZURE_50:Ansible configures the machine; no VM extensions are added.
  for_each = var.vms

  name                            = "${var.name}-${replace(each.key, "_", "-")}"
  location                        = var.location
  resource_group_name             = var.resource_group_name
  size                            = each.value.sku
  zone                            = var.zones[0]
  network_interface_ids           = [azurerm_network_interface.vm[each.key].id]
  admin_username                  = "azureuser"
  disable_password_authentication = true
  encryption_at_host_enabled      = true
  secure_boot_enabled             = true
  vtpm_enabled                    = true
  allow_extension_operations      = false
  tags                            = merge(var.tags, { role = each.key })

  admin_ssh_key {
    username   = "azureuser"
    public_key = var.admin_ssh_public_key
  }

  source_image_reference {
    publisher = "Canonical"
    offer     = "ubuntu-24_04-lts"
    sku       = "server"
    version   = "latest"
  }

  os_disk {
    caching              = "ReadWrite"
    storage_account_type = "Premium_LRS"
    disk_size_gb         = each.value.os_disk_gb
  }

  identity {
    type         = "UserAssigned"
    identity_ids = [each.value.identity_id]
  }
}

# The cluster's own identity manages its network; workloads use their node identity instead.
resource "azurerm_user_assigned_identity" "cluster" {
  for_each = var.clusters

  name                = "${var.name}-${replace(each.key, "_", "-")}-control"
  location            = var.location
  resource_group_name = var.resource_group_name
  tags                = var.tags
}

resource "azurerm_role_assignment" "cluster_network" {
  for_each = var.clusters

  principal_id         = azurerm_user_assigned_identity.cluster[each.key].principal_id
  principal_type       = "ServicePrincipal"
  role_definition_name = "Network Contributor"
  scope                = each.value.subnet_id
}

# Private API server, Entra ID sign-in only, no local accounts.
resource "azurerm_kubernetes_cluster" "this" {
  #checkov:skip=CKV_AZURE_117:Disks use Microsoft-managed keys.
  #checkov:skip=CKV_AZURE_232:One node pool runs system and application pods to keep the minimum cost low.
  #checkov:skip=CKV_AZURE_226:Ephemeral OS disks depend on the node size the design picks.
  for_each = var.clusters

  name                              = "${var.name}-${replace(each.key, "_", "-")}"
  location                          = var.location
  resource_group_name               = var.resource_group_name
  dns_prefix                        = "${var.name}-${replace(each.key, "_", "-")}"
  kubernetes_version                = each.value.version
  sku_tier                          = "Standard"
  private_cluster_enabled           = true
  local_account_disabled            = true
  role_based_access_control_enabled = true
  azure_policy_enabled              = true
  oidc_issuer_enabled               = true
  workload_identity_enabled         = true
  automatic_upgrade_channel         = "patch"
  node_os_upgrade_channel           = "NodeImage"
  tags                              = var.tags

  # The design sets the node size and limits, so the cluster does not provision nodes itself.
  node_provisioning_profile {
    mode = "Manual"
  }

  default_node_pool {
    name                    = "default"
    vm_size                 = each.value.node_sku
    vnet_subnet_id          = each.value.subnet_id
    zones                   = var.zones
    auto_scaling_enabled    = true
    min_count               = each.value.min_nodes
    max_count               = each.value.max_nodes
    max_pods                = 50
    host_encryption_enabled = true

    upgrade_settings {
      max_surge = "10%"
    }
  }

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.cluster[each.key].id]
  }

  azure_active_directory_role_based_access_control {
    azure_rbac_enabled = true
    tenant_id          = var.tenant_id
  }

  network_profile {
    network_plugin      = "azure"
    network_plugin_mode = "overlay"
    network_policy      = "azure"
    outbound_type       = "userAssignedNATGateway"
  }

  key_vault_secrets_provider {
    secret_rotation_enabled = true
  }

  oms_agent {
    log_analytics_workspace_id      = var.workspace_id
    msi_auth_for_monitoring_enabled = true
  }

  depends_on = [azurerm_role_assignment.cluster_network]
}
