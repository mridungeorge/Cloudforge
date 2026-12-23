# Container images -------------------------------------------------------------------------------

# The Standard tier. Private networking, zone redundancy, signing, quarantine and clean-up rules need
# the Premium tier, at about two and a half times the price: change sku and add them if you need them.
resource "azurerm_container_registry" "this" {
  #checkov:skip=CKV_AZURE_139:Reached with Entra ID roles only; private networking needs Premium.
  #checkov:skip=CKV_AZURE_164:Image signing needs Premium.
  #checkov:skip=CKV_AZURE_165:One region, as the design has.
  #checkov:skip=CKV_AZURE_166:Quarantine needs Premium.
  #checkov:skip=CKV_AZURE_167:Clean-up rules need Premium; the README says how to remove old images.
  #checkov:skip=CKV_AZURE_233:Zone redundancy needs Premium.
  #checkov:skip=CKV_AZURE_237:Dedicated data endpoints need Premium.
  for_each = var.registries

  name                   = "cr${substr(replace(replace(each.key, "_", ""), "-", ""), 0, 20)}${var.suffix}"
  location               = var.location
  resource_group_name    = var.resource_group_name
  sku                    = "Standard"
  admin_enabled          = false
  anonymous_pull_enabled = false
  tags                   = merge(var.tags, { node = each.key })
}

# Event streams ----------------------------------------------------------------------------------

resource "azurerm_eventhub_namespace" "this" {
  for_each = var.event_streams

  name                         = "${substr(replace("${var.name}-${each.key}", "_", "-"), 0, 40)}-${var.suffix}"
  location                     = var.location
  resource_group_name          = var.resource_group_name
  sku                          = "Standard"
  capacity                     = each.value.capacity_units
  local_authentication_enabled = false
  minimum_tls_version          = "1.2"
  tags                         = merge(var.tags, { node = each.key })
}

resource "azurerm_eventhub" "this" {
  for_each = var.event_streams

  name            = "events"
  namespace_id    = azurerm_eventhub_namespace.this[each.key].id
  partition_count = max(2, min(32, each.value.capacity_units))

  retention_description {
    cleanup_policy          = "Delete"
    retention_time_in_hours = each.value.retention_hours
  }
}

# Access: one role for each connection -----------------------------------------------------------

locals {
  roles = {
    pull    = "AcrPull"
    write   = "Azure Event Hubs Data Sender"
    read    = "Azure Event Hubs Data Receiver"
    search  = "Search Index Data Contributor"
    files   = "Storage File Data SMB Share Contributor"
    publish = "EventGrid Data Sender"
  }
  scopes = merge(
    { for k, v in azurerm_container_registry.this : k => v.id },
    { for k, v in azurerm_eventhub.this : k => v.id },
    { for k, v in azurerm_search_service.this : k => v.id },
    { for k, v in azurerm_storage_account.files : k => v.id },
    { for k, v in azurerm_eventgrid_topic.this : k => v.id },
  )
}

resource "azurerm_role_assignment" "access" {
  # Access to a warehouse is given inside its Fabric workspace; a Logic App is started by a trigger.
  for_each = { for k, g in var.grants : k => g if contains(keys(local.roles), g.access) }

  scope                = local.scopes[each.value.target]
  role_definition_name = local.roles[each.value.access]
  principal_id         = var.principal_ids[each.value.workload]
  principal_type       = "ServicePrincipal"
}

# Search ------------------------------------------------------------------------------------------

resource "azurerm_search_service" "this" {
  #checkov:skip=CKV_AZURE_124:Reached with Entra ID roles only; keys are off.
  #checkov:skip=CKV_AZURE_208:Copies follow the design.
  #checkov:skip=CKV_AZURE_209:Copies follow the design.
  #checkov:skip=CKV_AZURE_210:Reached with Entra ID roles only; keys are off.
  for_each = var.search_indexes

  name                         = "${substr(replace("${var.name}-${each.key}", "_", "-"), 0, 40)}-${var.suffix}"
  location                     = var.location
  resource_group_name          = var.resource_group_name
  sku                          = each.value.azure_sku
  replica_count                = each.value.copies
  partition_count              = 1
  local_authentication_enabled = false
  tags                         = merge(var.tags, { node = each.key })

  identity {
    type = "SystemAssigned"
  }
}

# Data warehouse: the capacity only; the warehouse itself is made in the Fabric portal --------------

resource "azurerm_fabric_capacity" "this" {
  for_each = var.data_warehouses

  name                   = "fc${substr(replace(replace(each.key, "_", ""), "-", ""), 0, 20)}${var.suffix}"
  location               = var.location
  resource_group_name    = var.resource_group_name
  administration_members = [var.admin_object_id]
  tags                   = merge(var.tags, { node = each.key })

  sku {
    name = each.value.azure_sku
    tier = "Fabric"
  }
}

# VPN to an office: one gateway for the network, one connection for each office ---------------------

locals {
  vnet_name = var.vnet_id == null ? null : reverse(split("/", var.vnet_id))[0]
}

# Azure requires this exact name. The last block of the network is kept for it.
resource "azurerm_subnet" "gateway" {
  #checkov:skip=CKV2_AZURE_31:Azure does not allow a security group on a gateway subnet.
  count = length(var.vpns) > 0 ? 1 : 0

  name                 = "GatewaySubnet"
  resource_group_name  = var.resource_group_name
  virtual_network_name = local.vnet_name
  address_prefixes     = [cidrsubnet(var.network_cidr, 8, 255)]
}

resource "azurerm_public_ip" "vpn" {
  count = length(var.vpns) > 0 ? 1 : 0

  name                = "${var.name}-vpn"
  location            = var.location
  resource_group_name = var.resource_group_name
  allocation_method   = "Static"
  sku                 = "Standard"
  zones               = ["1", "2", "3"]
  tags                = var.tags
}

resource "azurerm_virtual_network_gateway" "this" {
  count = length(var.vpns) > 0 ? 1 : 0

  name                = "${var.name}-vpn"
  location            = var.location
  resource_group_name = var.resource_group_name
  type                = "Vpn"
  vpn_type            = "RouteBased"
  sku                 = "VpnGw1AZ"
  tags                = var.tags

  ip_configuration {
    name                 = "gateway"
    public_ip_address_id = azurerm_public_ip.vpn[0].id
    subnet_id            = azurerm_subnet.gateway[0].id
  }
}

resource "azurerm_local_network_gateway" "this" {
  for_each = var.vpns

  name                = "${var.name}-${each.key}"
  location            = var.location
  resource_group_name = var.resource_group_name
  gateway_address     = each.value.peer_ip
  address_space       = [each.value.remote_cidr]
  tags                = merge(var.tags, { node = each.key })
}

resource "random_password" "vpn" {
  for_each = var.vpns

  length  = 48
  special = false
}

resource "azurerm_virtual_network_gateway_connection" "this" {
  for_each = var.vpns

  name                       = "${var.name}-${each.key}"
  location                   = var.location
  resource_group_name        = var.resource_group_name
  type                       = "IPsec"
  virtual_network_gateway_id = azurerm_virtual_network_gateway.this[0].id
  local_network_gateway_id   = azurerm_local_network_gateway.this[each.key].id
  shared_key                 = random_password.vpn[each.key].result
  tags                       = merge(var.tags, { node = each.key })
}

resource "azurerm_network_security_rule" "office" {
  for_each = var.office_flows

  name                       = "office-${each.value.vpn}"
  priority                   = each.value.priority
  direction                  = "Inbound"
  access                     = "Allow"
  protocol                   = "Tcp"
  source_port_range          = "*"
  destination_port_range     = tostring(each.value.port)
  source_address_prefix      = var.vpns[each.value.vpn].remote_cidr
  destination_address_prefix = "*"
  resource_group_name        = var.resource_group_name
  # The security group is named after the subnet it is on.
  network_security_group_name = "${var.name}-${reverse(split("/", var.subnet_ids[each.value.target]))[0]}"
}

# Shared files: SMB over a private endpoint, signed in with each workload's identity -----------------

resource "azurerm_subnet" "files" {
  #checkov:skip=CKV2_AZURE_31:It holds private endpoints only, and the share asks for a role.
  count = length(var.file_shares) > 0 ? 1 : 0

  name                            = "shared-files"
  resource_group_name             = var.resource_group_name
  virtual_network_name            = local.vnet_name
  address_prefixes                = [cidrsubnet(var.network_cidr, 8, 254)]
  default_outbound_access_enabled = false
}

resource "azurerm_storage_account" "files" {
  #checkov:skip=CKV_AZURE_59:Public access is off; the check reads the argument this replaced.
  #checkov:skip=CKV_AZURE_206:Copied across three zones; file storage has no second region.
  #checkov:skip=CKV2_AZURE_1:Encrypted with Microsoft-managed keys.
  #checkov:skip=CKV2_AZURE_18:Encrypted with Microsoft-managed keys.
  #checkov:skip=CKV_AZURE_33:No queue service on a file storage account.
  #checkov:skip=CKV2_AZURE_21:No blob service on a file storage account.
  #checkov:skip=CKV2_AZURE_38:No blob service on a file storage account; deleted shares are kept.
  for_each = var.file_shares

  name                            = "sf${substr(replace(replace(each.key, "_", ""), "-", ""), 0, 14)}${var.suffix}"
  location                        = var.location
  resource_group_name             = var.resource_group_name
  account_kind                    = "FileStorage"
  account_tier                    = "Premium"
  account_replication_type        = "ZRS"
  https_traffic_only_enabled      = true
  min_tls_version                 = "TLS1_2"
  shared_access_key_enabled       = false
  allow_nested_items_to_be_public = false
  public_network_access           = "Disabled"
  tags                            = merge(var.tags, { node = each.key })

  network_rules {
    default_action = "Deny"
    bypass         = ["AzureServices"]
  }

  share_properties {
    retention_policy {
      days = 14
    }
  }
}

resource "azurerm_storage_share" "this" {
  for_each = var.file_shares

  name               = "files"
  storage_account_id = azurerm_storage_account.files[each.key].id
  quota              = each.value.storage_gb
}

resource "azurerm_private_dns_zone" "files" {
  count = length(var.file_shares) > 0 ? 1 : 0

  name                = "privatelink.file.core.windows.net"
  resource_group_name = var.resource_group_name
  tags                = var.tags
}

resource "azurerm_private_dns_zone_virtual_network_link" "files" {
  count = length(var.file_shares) > 0 ? 1 : 0

  name                = "files"
  private_dns_zone_id = azurerm_private_dns_zone.files[0].id
  virtual_network_id  = var.vnet_id
  tags                = var.tags
}

resource "azurerm_private_endpoint" "files" {
  for_each = var.file_shares

  name                = "${var.name}-${each.key}"
  location            = var.location
  resource_group_name = var.resource_group_name
  subnet_id           = azurerm_subnet.files[0].id
  tags                = merge(var.tags, { node = each.key })

  private_service_connection {
    name                           = "files"
    private_connection_resource_id = azurerm_storage_account.files[each.key].id
    subresource_names              = ["file"]
    is_manual_connection           = false
  }

  private_dns_zone_group {
    name                 = "files"
    private_dns_zone_ids = [azurerm_private_dns_zone.files[0].id]
  }
}

# Workflows: empty until you add a trigger and steps -------------------------------------------------

resource "azurerm_logic_app_workflow" "this" {
  for_each = var.workflows

  name                = "${var.name}-${each.key}"
  location            = var.location
  resource_group_name = var.resource_group_name
  tags                = merge(var.tags, { node = each.key })

  identity {
    type = "SystemAssigned"
  }
}

# Event buses: every event goes to each connected queue ---------------------------------------------

resource "azurerm_eventgrid_topic" "this" {
  #checkov:skip=CKV_AZURE_193:Reached with Entra ID roles only; keys are off.
  for_each = var.event_buses

  name                = "${substr(replace("${var.name}-${each.key}", "_", "-"), 0, 40)}-${var.suffix}"
  location            = var.location
  resource_group_name = var.resource_group_name
  local_auth_enabled  = false
  tags                = merge(var.tags, { node = each.key })

  identity {
    type = "SystemAssigned"
  }
}

resource "azurerm_role_assignment" "deliver" {
  for_each = var.deliveries

  scope                = var.queue_ids[each.value.queue]
  role_definition_name = "Azure Service Bus Data Sender"
  principal_id         = azurerm_eventgrid_topic.this[each.value.bus].identity[0].principal_id
  principal_type       = "ServicePrincipal"
}

resource "azurerm_eventgrid_event_subscription" "deliver" {
  for_each = var.deliveries

  name                 = "to-${replace(each.value.queue, "_", "-")}"
  scope                = azurerm_eventgrid_topic.this[each.value.bus].id
  service_bus_queue_id = var.queue_ids[each.value.queue]

  delivery_identity {
    type = "SystemAssigned"
  }

  depends_on = [azurerm_role_assignment.deliver]
}
