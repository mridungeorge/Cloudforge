resource "azurerm_virtual_network" "this" {
  name                = "${var.name}-vnet"
  location            = var.location
  resource_group_name = var.resource_group_name
  address_space       = [var.vnet_cidr]
  tags                = var.tags
}

# One subnet per placed workload. Azure delegates a whole subnet to one service, and Azure
# subnets already span the zones of a region.
resource "azurerm_subnet" "this" {
  #checkov:skip=CKV2_AZURE_31:Each subnet is associated with its security group below.
  for_each = var.subnets

  name                            = each.key
  resource_group_name             = var.resource_group_name
  virtual_network_name            = azurerm_virtual_network.this.name
  address_prefixes                = [cidrsubnet(var.vnet_cidr, 8, each.value.index)]
  default_outbound_access_enabled = false

  dynamic "delegation" {
    for_each = each.value.delegation == null ? [] : [each.value.delegation]
    content {
      name = "service"
      service_delegation {
        name    = delegation.value
        actions = ["Microsoft.Network/virtualNetworks/subnets/join/action"]
      }
    }
  }
}

resource "azurerm_network_security_group" "this" {
  for_each = var.subnets

  name                = "${var.name}-${each.key}"
  location            = var.location
  resource_group_name = var.resource_group_name
  tags                = var.tags
}

resource "azurerm_subnet_network_security_group_association" "this" {
  for_each = var.subnets

  subnet_id                 = azurerm_subnet.this[each.key].id
  network_security_group_id = azurerm_network_security_group.this[each.key].id
}

# Allow rules come from the design's edges.
resource "azurerm_network_security_rule" "edge" {
  for_each = var.flows

  name                        = "from-${each.value.from}"
  priority                    = each.value.priority
  direction                   = "Inbound"
  access                      = "Allow"
  protocol                    = each.value.protocol
  source_port_range           = "*"
  destination_port_range      = tostring(each.value.port)
  source_address_prefix       = azurerm_subnet.this[each.value.from].address_prefixes[0]
  destination_address_prefix  = azurerm_subnet.this[each.value.to].address_prefixes[0]
  resource_group_name         = var.resource_group_name
  network_security_group_name = azurerm_network_security_group.this[each.value.to].name
}

# Services talk among their own instances (replication, internal load balancing).
resource "azurerm_network_security_rule" "within" {
  for_each = var.subnets

  name                        = "within-subnet"
  priority                    = 3900
  direction                   = "Inbound"
  access                      = "Allow"
  protocol                    = "*"
  source_port_range           = "*"
  destination_port_range      = "*"
  source_address_prefix       = azurerm_subnet.this[each.key].address_prefixes[0]
  destination_address_prefix  = azurerm_subnet.this[each.key].address_prefixes[0]
  resource_group_name         = var.resource_group_name
  network_security_group_name = azurerm_network_security_group.this[each.key].name
}

# Azure allows all traffic inside a network by default. Only the edges above are allowed here.
resource "azurerm_network_security_rule" "deny_network" {
  for_each = var.subnets

  name                        = "deny-other-network"
  priority                    = 4000
  direction                   = "Inbound"
  access                      = "Deny"
  protocol                    = "*"
  source_port_range           = "*"
  destination_port_range      = "*"
  source_address_prefix       = "VirtualNetwork"
  destination_address_prefix  = "*"
  resource_group_name         = var.resource_group_name
  network_security_group_name = azurerm_network_security_group.this[each.key].name
}

# Public entry points whose design edge says exposure public.
#trivy:ignore:AVD-AZU-0047 Only entry points whose design edge says exposure public.
resource "azurerm_network_security_rule" "public" {
  #checkov:skip=CKV_AZURE_160:Port 80 is open only to redirect to HTTPS.
  for_each = var.public_ingress

  name                        = "internet-${each.value.port}"
  priority                    = each.value.priority
  direction                   = "Inbound"
  access                      = "Allow"
  protocol                    = "Tcp"
  source_port_range           = "*"
  destination_port_range      = tostring(each.value.port)
  source_address_prefix       = "Internet"
  destination_address_prefix  = "*"
  resource_group_name         = var.resource_group_name
  network_security_group_name = azurerm_network_security_group.this[each.value.to].name
}

# Application Gateway v2 requires its control plane to reach these ports.
resource "azurerm_network_security_rule" "gateway_manager" {
  for_each = var.gateway_subnets

  name                        = "gateway-manager"
  priority                    = 200
  direction                   = "Inbound"
  access                      = "Allow"
  protocol                    = "Tcp"
  source_port_range           = "*"
  destination_port_range      = "65200-65535"
  source_address_prefix       = "GatewayManager"
  destination_address_prefix  = "*"
  resource_group_name         = var.resource_group_name
  network_security_group_name = azurerm_network_security_group.this[each.value].name
}

resource "azurerm_public_ip" "nat" {
  count = var.nat ? 1 : 0

  name                = "${var.name}-nat"
  location            = var.location
  resource_group_name = var.resource_group_name
  allocation_method   = "Static"
  sku                 = "Standard"
  tags                = var.tags
}

resource "azurerm_nat_gateway" "this" {
  count = var.nat ? 1 : 0

  name                = "${var.name}-nat"
  location            = var.location
  resource_group_name = var.resource_group_name
  sku_name            = "Standard"
  tags                = var.tags
}

resource "azurerm_nat_gateway_public_ip_association" "this" {
  count = var.nat ? 1 : 0

  nat_gateway_id       = azurerm_nat_gateway.this[0].id
  public_ip_address_id = azurerm_public_ip.nat[0].id
}

# Data subnets get no outbound path.
resource "azurerm_subnet_nat_gateway_association" "this" {
  for_each = var.nat ? { for k, v in var.subnets : k => v if v.tier == "private" } : {}

  subnet_id      = azurerm_subnet.this[each.key].id
  nat_gateway_id = azurerm_nat_gateway.this[0].id
}

# Entry points behind the CDN accept traffic from Front Door only.
resource "azurerm_network_security_rule" "from_cdn" {
  for_each = var.cdn_ingress

  name                        = "front-door"
  priority                    = each.value.priority
  direction                   = "Inbound"
  access                      = "Allow"
  protocol                    = "Tcp"
  source_port_range           = "*"
  destination_port_range      = "443"
  source_address_prefix       = "AzureFrontDoor.Backend"
  destination_address_prefix  = "*"
  resource_group_name         = var.resource_group_name
  network_security_group_name = azurerm_network_security_group.this[each.value.to].name
}
