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
  firewall_policy_id = (
    each.value.cdn != null ? azurerm_web_application_firewall_policy.origin[each.key].id :
    each.value.waf != null ? azurerm_web_application_firewall_policy.this[each.value.waf].id : null
  )
  tags = var.tags

  identity {
    type         = "UserAssigned"
    identity_ids = [each.value.identity_id]
  }

  sku {
    name = each.value.waf == null && each.value.cdn == null ? "Standard_v2" : "WAF_v2"
    tier = each.value.waf == null && each.value.cdn == null ? "Standard_v2" : "WAF_v2"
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
    fqdns = each.value.backend_fqdn == null ? null : [each.value.backend_fqdn]
  }

  probe {
    name                                      = "health"
    protocol                                  = each.value.backend_protocol
    path                                      = each.value.health_check_path
    interval                                  = 30
    timeout                                   = 10
    unhealthy_threshold                       = 3
    host                                      = each.value.backend_fqdn == null ? var.domain_name : null
    pick_host_name_from_backend_http_settings = each.value.backend_fqdn != null
  }

  backend_http_settings {
    name                                = "backend"
    protocol                            = each.value.backend_protocol
    port                                = each.value.backend_port
    cookie_based_affinity               = "Disabled"
    host_name                           = each.value.backend_fqdn == null ? var.domain_name : null
    pick_host_name_from_backend_address = each.value.backend_fqdn != null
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

# A load balancer behind the CDN rejects anything that did not come through this Front Door.
resource "azurerm_web_application_firewall_policy" "origin" {
  #checkov:skip=CKV_AZURE_135:Microsoft_DefaultRuleSet 2.1 includes the Log4j rules; the check only knows OWASP sets.
  for_each = { for k, v in var.load_balancers : k => v if v.cdn != null }

  name                = "${var.name}-${replace(each.key, "_", "-")}-origin"
  location            = var.location
  resource_group_name = var.resource_group_name
  tags                = var.tags

  policy_settings {
    enabled = true
    mode    = "Prevention"
  }

  custom_rules {
    name      = "frontdooronly"
    priority  = 10
    rule_type = "MatchRule"
    action    = "Block"

    match_conditions {
      operator           = "Equal"
      negation_condition = true
      match_values       = [azurerm_cdn_frontdoor_profile.this[each.value.cdn].resource_guid]

      match_variables {
        variable_name = "RequestHeaders"
        selector      = "X-Azure-FDID"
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

resource "azurerm_cdn_frontdoor_profile" "this" {
  for_each = var.cdns

  name                = "${var.name}-${replace(each.key, "_", "-")}"
  resource_group_name = var.resource_group_name
  sku_name            = "Premium_AzureFrontDoor"
  tags                = var.tags
}

resource "azurerm_cdn_frontdoor_endpoint" "this" {
  for_each = var.cdns

  name                     = "${var.name}-${replace(each.key, "_", "-")}-${var.suffix}"
  cdn_frontdoor_profile_id = azurerm_cdn_frontdoor_profile.this[each.key].id
  tags                     = var.tags
}

resource "azurerm_cdn_frontdoor_origin_group" "this" {
  for_each = var.cdns

  name                     = "origin"
  cdn_frontdoor_profile_id = azurerm_cdn_frontdoor_profile.this[each.key].id

  load_balancing {}

  health_probe {
    protocol            = "Https"
    path                = var.load_balancers[each.value.origin].health_check_path
    interval_in_seconds = 60
  }
}

resource "azurerm_cdn_frontdoor_origin" "this" {
  for_each = var.cdns

  name                           = "gateway"
  cdn_frontdoor_origin_group_id  = azurerm_cdn_frontdoor_origin_group.this[each.key].id
  host_name                      = azurerm_public_ip.gateway[each.value.origin].ip_address
  origin_host_header             = var.domain_name
  certificate_name_check_enabled = true
  https_port                     = 443
}

resource "azurerm_cdn_frontdoor_custom_domain" "this" {
  for_each = var.cdns

  name                     = "site"
  cdn_frontdoor_profile_id = azurerm_cdn_frontdoor_profile.this[each.key].id
  host_name                = var.domain_name

  tls {
    certificate_type = "ManagedCertificate"
    minimum_version  = "TLS12"
  }
}

# The origin is an application gateway in front of a dynamic app, and Front Door caches a
# response that has no Cache-Control under the URL alone. With no cache block this route caches
# nothing, so one user's page is never served to another.
resource "azurerm_cdn_frontdoor_route" "this" {
  for_each = var.cdns

  name                            = "all"
  cdn_frontdoor_endpoint_id       = azurerm_cdn_frontdoor_endpoint.this[each.key].id
  cdn_frontdoor_origin_group_id   = azurerm_cdn_frontdoor_origin_group.this[each.key].id
  cdn_frontdoor_origin_ids        = [azurerm_cdn_frontdoor_origin.this[each.key].id]
  cdn_frontdoor_custom_domain_ids = [azurerm_cdn_frontdoor_custom_domain.this[each.key].id]
  patterns_to_match               = ["/*"]
  supported_protocols             = ["Http", "Https"]
  forwarding_protocol             = "HttpsOnly"
  https_redirect_enabled          = true
  link_to_default_domain          = false
}

resource "azurerm_cdn_frontdoor_firewall_policy" "this" {
  for_each = var.cdn_wafs

  name                = "waf${replace(replace(each.key, "_", ""), "-", "")}${var.suffix}"
  resource_group_name = var.resource_group_name
  sku_name            = "Premium_AzureFrontDoor"
  mode                = "Prevention"
  tags                = var.tags

  custom_rule {
    name                           = "ratelimit"
    action                         = "Block"
    type                           = "RateLimitRule"
    priority                       = 10
    rate_limit_duration_in_minutes = 5
    rate_limit_threshold           = each.value.rate_limit

    match_condition {
      match_variable = "RemoteAddr"
      operator       = "IPMatch"
      match_values   = ["0.0.0.0/0"]
    }
  }

  managed_rule {
    type    = "Microsoft_DefaultRuleSet"
    version = "2.1"
    action  = "Block"
  }
}

resource "azurerm_cdn_frontdoor_security_policy" "this" {
  for_each = var.cdn_wafs

  name                     = "waf"
  cdn_frontdoor_profile_id = azurerm_cdn_frontdoor_profile.this[each.value.cdn].id

  security_policies {
    firewall {
      cdn_frontdoor_firewall_policy_id = azurerm_cdn_frontdoor_firewall_policy.this[each.key].id

      association {
        patterns_to_match = ["/*"]

        domain {
          cdn_frontdoor_domain_id = azurerm_cdn_frontdoor_custom_domain.this[each.value.cdn].id
        }
      }
    }
  }
}

resource "azurerm_dns_zone" "this" {
  for_each = var.dns_zones

  name                = each.value.domain
  resource_group_name = var.resource_group_name
  tags                = var.tags
}

# Proves ownership of the domain so Front Door can issue its certificate.
resource "azurerm_dns_txt_record" "validation" {
  for_each = var.dns_records

  name                = "_dnsauth"
  zone_name           = azurerm_dns_zone.this[each.value.zone].name
  resource_group_name = var.resource_group_name
  ttl                 = 300

  record {
    value = azurerm_cdn_frontdoor_custom_domain.this[each.value.cdn].validation_token
  }
}

resource "azurerm_dns_a_record" "site" {
  for_each = var.dns_records

  name                = "@"
  zone_name           = azurerm_dns_zone.this[each.value.zone].name
  resource_group_name = var.resource_group_name
  ttl                 = 300
  target_resource_id  = azurerm_cdn_frontdoor_endpoint.this[each.value.cdn].id

  depends_on = [azurerm_cdn_frontdoor_route.this]
}

resource "azurerm_static_web_app" "this" {
  for_each = var.static_sites

  name                = "${var.name}-${replace(each.key, "_", "-")}-${var.suffix}"
  location            = var.static_site_location
  resource_group_name = var.resource_group_name
  sku_tier            = "Standard"
  sku_size            = "Standard"
  tags                = var.tags
}
