resource "azurerm_api_management" "this" {
  #checkov:skip=CKV_AZURE_107:The consumption tier cannot join a virtual network.
  #checkov:skip=CKV_AZURE_174:This is the public entry point the design draws.
  #checkov:skip=CKV_AZURE_173:The consumption tier chooses the platform API version.
  for_each = var.apis

  name                = "${var.name}-${each.key}-${var.suffix}"
  location            = var.location
  resource_group_name = var.resource_group_name
  publisher_name      = var.name
  publisher_email     = var.publisher_email
  sku_name            = "Consumption_0"
  tags                = var.tags

  identity {
    type         = "UserAssigned"
    identity_ids = [var.gateway_identity_id]
  }
}

resource "azurerm_api_management_api" "this" {
  for_each = var.api_functions

  name                  = each.value.function
  api_management_name   = azurerm_api_management.this[each.value.api].name
  resource_group_name   = var.resource_group_name
  revision              = "1"
  display_name          = each.value.function
  path                  = each.value.path
  protocols             = ["https"]
  service_url           = "https://${each.value.hostname}/api"
  subscription_required = var.apis[each.value.api].require_auth
}

resource "azurerm_api_management_api_operation" "this" {
  for_each = merge([
    for key, route in var.api_functions : {
      for method in ["GET", "POST", "PUT", "PATCH", "DELETE"] :
      "${key}.${method}" => { route = key, method = method }
    }
  ]...)

  operation_id        = lower(each.value.method)
  api_name            = azurerm_api_management_api.this[each.value.route].name
  api_management_name = azurerm_api_management_api.this[each.value.route].api_management_name
  resource_group_name = var.resource_group_name
  display_name        = each.value.method
  method              = each.value.method
  url_template        = "/*"
}

# Throttle callers, then call the function with a token for the gateway identity.
resource "azurerm_api_management_api_policy" "this" {
  for_each = var.api_functions

  api_name            = azurerm_api_management_api.this[each.key].name
  api_management_name = azurerm_api_management_api.this[each.key].api_management_name
  resource_group_name = var.resource_group_name

  xml_content = <<-XML
    <policies>
      <inbound>
        <base />
        %{if var.apis[each.value.api].require_auth}<rate-limit calls="${var.apis[each.value.api].throttle_rps * 60}" renewal-period="60" />%{endif}
        <authentication-managed-identity resource="${var.backend_client_id}" client-id="${var.gateway_client_id}" />
      </inbound>
      <backend>
        <base />
      </backend>
      <outbound>
        <base />
      </outbound>
      <on-error>
        <base />
      </on-error>
    </policies>
  XML
}

resource "azurerm_web_application_firewall_policy" "this" {
  #checkov:skip=CKV_AZURE_135:Microsoft_DefaultRuleSet 2.1 includes the Log4j rules; the check only knows OWASP sets.
  for_each = var.wafs

  name                = "${var.name}-${replace(each.key, "_", "-")}"
  location            = var.location
  resource_group_name = var.resource_group_name
  tags                = var.tags

  policy_settings {
    enabled = true
    mode    = "Prevention"
  }

  custom_rules {
    name                 = "ratelimit"
    priority             = 10
    rule_type            = "RateLimitRule"
    action               = "Block"
    rate_limit_duration  = "FiveMins"
    rate_limit_threshold = each.value.rate_limit
    group_rate_limit_by  = "ClientAddr"

    match_conditions {
      operator     = "IPMatch"
      match_values = ["0.0.0.0/0"]

      match_variables {
        variable_name = "RemoteAddr"
      }
    }
  }

  managed_rules {
    managed_rule_set {
      type    = "Microsoft_DefaultRuleSet"
      version = "2.1"
    }
  }
}

resource "azurerm_public_ip" "gateway" {
  for_each = var.load_balancers

  name                = "${var.name}-${replace(each.key, "_", "-")}"
  location            = var.location
  resource_group_name = var.resource_group_name
  allocation_method   = "Static"
  sku                 = "Standard"
  zones               = var.zones
  tags                = var.tags
}

resource "azurerm_application_gateway" "this" {
  #checkov:skip=CKV_AZURE_217:Port 80 only redirects to HTTPS.
  #checkov:skip=CKV_AZURE_120:A firewall policy is attached when the design draws one.
  for_each = var.load_balancers

  name                = "${var.name}-${replace(each.key, "_", "-")}"
  location            = var.location
  resource_group_name = var.resource_group_name
  zones               = var.zones
  http2_enabled       = true
  firewall_policy_id  = each.value.waf == null ? null : azurerm_web_application_firewall_policy.this[each.value.waf].id
  tags                = var.tags

  identity {
    type         = "UserAssigned"
    identity_ids = [each.value.identity_id]
  }

  sku {
    name = each.value.waf == null ? "Standard_v2" : "WAF_v2"
    tier = each.value.waf == null ? "Standard_v2" : "WAF_v2"
  }

  autoscale_configuration {
    min_capacity = max(length(var.zones), 1)
    max_capacity = 10
  }

  ssl_policy {
    policy_type = "Predefined"
    policy_name = "AppGwSslPolicy20220101S"
  }

  ssl_certificate {
    name                = "tls"
    key_vault_secret_id = var.certificate_secret_id
  }

  gateway_ip_configuration {
    name      = "gateway"
    subnet_id = each.value.subnet_id
  }

  frontend_ip_configuration {
    name                 = "public"
    public_ip_address_id = azurerm_public_ip.gateway[each.key].id
  }

  frontend_port {
    name = "https"
    port = 443
  }

  frontend_port {
    name = "http"
    port = 80
  }

  backend_address_pool {
    name  = "backend"
    fqdns = [each.value.backend_fqdn]
  }

  probe {
    name                                      = "health"
    protocol                                  = "Https"
    path                                      = each.value.health_check_path
    interval                                  = 30
    timeout                                   = 10
    unhealthy_threshold                       = 3
    pick_host_name_from_backend_http_settings = true
  }

  backend_http_settings {
    name                                = "backend"
    protocol                            = "Https"
    port                                = 443
    cookie_based_affinity               = "Disabled"
    pick_host_name_from_backend_address = true
    request_timeout                     = 30
    probe_name                          = "health"
  }

  http_listener {
    name                           = "https"
    protocol                       = "Https"
    frontend_ip_configuration_name = "public"
    frontend_port_name             = "https"
    ssl_certificate_name           = "tls"
  }

  http_listener {
    name                           = "http"
    protocol                       = "Http"
    frontend_ip_configuration_name = "public"
    frontend_port_name             = "http"
  }

  redirect_configuration {
    name                 = "to-https"
    redirect_type        = "Permanent"
    target_listener_name = "https"
    include_path         = true
    include_query_string = true
  }

  request_routing_rule {
    name                       = "https"
    rule_type                  = "Basic"
    priority                   = 100
    http_listener_name         = "https"
    backend_address_pool_name  = "backend"
    backend_http_settings_name = "backend"
  }

  request_routing_rule {
    name                        = "http"
    rule_type                   = "Basic"
    priority                    = 200
    http_listener_name          = "http"
    redirect_configuration_name = "to-https"
  }
}
