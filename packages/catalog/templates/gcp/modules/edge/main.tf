resource "google_api_gateway_api" "this" {
  for_each = var.apis
  provider = google-beta

  api_id = "${var.name}-${replace(each.key, "_", "-")}"
}

resource "google_api_gateway_api_config" "this" {
  for_each = var.apis
  provider = google-beta

  api                  = google_api_gateway_api.this[each.key].api_id
  api_config_id_prefix = "config-"

  openapi_documents {
    document {
      path     = "openapi.json"
      contents = base64encode(jsonencode(local.documents[each.key]))
    }
  }

  gateway_config {
    backend_config {
      google_service_account = var.gateway_service_account
    }
  }

  lifecycle {
    create_before_destroy = true
  }
}

resource "google_api_gateway_gateway" "this" {
  for_each = var.apis
  provider = google-beta

  gateway_id = "${var.name}-${replace(each.key, "_", "-")}"
  api_config = google_api_gateway_api_config.this[each.key].id
  region     = var.gateway_region
}

locals {
  waf_rules = {
    "sqli-v33-stable" = 1000
    "xss-v33-stable"  = 1001
    "lfi-v33-stable"  = 1002
    "rce-v33-stable"  = 1003
  }

  # API Gateway reads OpenAPI 2.0. A caller must send a Google-signed ID token for the audience
  # when the design asks for authentication.
  documents = {
    for key, api in var.apis : key => {
      swagger             = "2.0"
      info                = { title = "${var.name}-${key}", version = "1.0.0" }
      schemes             = ["https"]
      produces            = ["application/json"]
      securityDefinitions = api.require_auth ? local.google_id_token : {}
      security            = api.require_auth ? [{ google_id_token = [] }] : []
      paths = {
        for backend, route in api.routes : route => {
          for verb in ["get", "post", "put", "delete"] : verb => {
            operationId = "${verb}_${backend}"
            responses   = { "200" = { description = "OK" } }
            "x-google-backend" = {
              address      = var.function_urls[backend]
              jwt_audience = var.function_urls[backend]
            }
          }
        }
      }
    }
  }

  google_id_token = {
    google_id_token = {
      authorizationUrl     = ""
      flow                 = "implicit"
      type                 = "oauth2"
      "x-google-issuer"    = "https://accounts.google.com"
      "x-google-jwks_uri"  = "https://www.googleapis.com/oauth2/v3/certs"
      "x-google-audiences" = var.api_audience
    }
  }
}

resource "google_compute_global_address" "this" {
  for_each = var.load_balancers

  name = "${var.name}-${replace(each.key, "_", "-")}"
}

resource "google_compute_region_network_endpoint_group" "this" {
  for_each = { for k, v in var.load_balancers : k => v if v.backend_kind == "service" }

  name                  = "${var.name}-${replace(each.key, "_", "-")}"
  region                = var.region
  network_endpoint_type = "SERVERLESS"

  cloud_run {
    service = var.service_names[each.value.backend]
  }
}

# Cloud Armor: common attacks are blocked, and clients over the design's rate are refused.
resource "google_compute_security_policy" "this" {
  for_each = { for k, v in var.load_balancers : k => v if v.rate_limit_per_5_min != null }

  name = "${var.name}-${replace(each.key, "_", "-")}"

  dynamic "rule" {
    for_each = local.waf_rules

    content {
      action   = "deny(403)"
      priority = rule.value

      match {
        expr {
          expression = "evaluatePreconfiguredWaf('${rule.key}')"
        }
      }
    }
  }

  rule {
    action   = "deny(403)"
    priority = 900

    match {
      expr {
        expression = "evaluatePreconfiguredExpr('cve-canary')"
      }
    }
  }

  rule {
    action   = "throttle"
    priority = 2000

    match {
      versioned_expr = "SRC_IPS_V1"

      config {
        src_ip_ranges = ["*"]
      }
    }

    rate_limit_options {
      conform_action = "allow"
      exceed_action  = "deny(429)"
      enforce_on_key = "IP"

      rate_limit_threshold {
        count        = each.value.rate_limit_per_5_min
        interval_sec = 300
      }
    }
  }

  rule {
    action   = "allow"
    priority = 2147483647

    match {
      versioned_expr = "SRC_IPS_V1"

      config {
        src_ip_ranges = ["*"]
      }
    }
  }
}

resource "google_compute_backend_service" "this" {
  for_each = var.load_balancers

  name                  = "${var.name}-${replace(each.key, "_", "-")}"
  load_balancing_scheme = "EXTERNAL_MANAGED"
  protocol              = each.value.protocol
  port_name             = each.value.backend_kind == "vm_group" ? "app" : null
  health_checks         = each.value.backend_kind == "vm_group" ? [var.health_check_ids[each.value.backend]] : null
  security_policy       = each.value.rate_limit_per_5_min == null ? null : google_compute_security_policy.this[each.key].id
  enable_cdn            = each.value.cache_seconds != null

  backend {
    group           = each.value.backend_kind == "vm_group" ? var.instance_groups[each.value.backend] : google_compute_region_network_endpoint_group.this[each.key].id
    balancing_mode  = each.value.backend_kind == "vm_group" ? "UTILIZATION" : null
    capacity_scaler = each.value.backend_kind == "vm_group" ? 1 : null
  }

  dynamic "cdn_policy" {
    for_each = each.value.cache_seconds == null ? [] : [each.value.cache_seconds]

    content {
      cache_mode  = "CACHE_ALL_STATIC"
      default_ttl = cdn_policy.value
      client_ttl  = min(cdn_policy.value, 86400)
      max_ttl     = max(cdn_policy.value, 86400)

      cache_key_policy {
        include_host         = true
        include_protocol     = true
        include_query_string = true
      }
    }
  }

  log_config {
    enable      = true
    sample_rate = 1
  }
}

resource "google_compute_url_map" "this" {
  for_each = var.load_balancers

  name            = "${var.name}-${replace(each.key, "_", "-")}"
  default_service = google_compute_backend_service.this[each.key].id
}

resource "google_compute_managed_ssl_certificate" "this" {
  for_each = var.load_balancers

  name = "${var.name}-${replace(each.key, "_", "-")}"

  managed {
    domains = [var.domain_name]
  }
}

resource "google_compute_ssl_policy" "this" {
  count = length(var.load_balancers) > 0 ? 1 : 0

  name            = "${var.name}-tls"
  profile         = "MODERN"
  min_tls_version = "TLS_1_2"
}

resource "google_compute_target_https_proxy" "this" {
  for_each = var.load_balancers

  name             = "${var.name}-${replace(each.key, "_", "-")}"
  url_map          = google_compute_url_map.this[each.key].id
  ssl_certificates = [google_compute_managed_ssl_certificate.this[each.key].id]
  ssl_policy       = google_compute_ssl_policy.this[0].id
}

resource "google_compute_global_forwarding_rule" "this" {
  for_each = var.load_balancers

  name                  = "${var.name}-${replace(each.key, "_", "-")}"
  load_balancing_scheme = "EXTERNAL_MANAGED"
  ip_address            = google_compute_global_address.this[each.key].id
  port_range            = "443"
  target                = google_compute_target_https_proxy.this[each.key].id
}

resource "google_dns_managed_zone" "this" {
  for_each = var.dns_zones

  name     = "${var.name}-${replace(each.key, "_", "-")}"
  dns_name = "${each.value.domain}."

  dnssec_config {
    state = "on"
  }
}

resource "google_dns_record_set" "this" {
  for_each = var.dns_zones

  name         = "${each.value.domain}."
  managed_zone = google_dns_managed_zone.this[each.key].name
  type         = "A"
  ttl          = 300
  rrdatas      = [google_compute_global_address.this[each.value.load_balancer].address]
}
