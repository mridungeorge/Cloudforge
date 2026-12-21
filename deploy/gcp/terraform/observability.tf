# Alerts by email: the site is down, or spending passes the budget's thresholds.
resource "google_monitoring_notification_channel" "email" {
  count        = nonsensitive(var.alert_email) == "" ? 0 : 1
  display_name = "CloudForge owner"
  type         = "email"
  labels = {
    email_address = var.alert_email
  }
  depends_on = [google_project_service.enabled]
}

# The web app forwards /api/health to the API, so this checks Caddy, web and API together.
resource "google_monitoring_uptime_check_config" "app" {
  count        = var.domain == "" ? 0 : 1
  display_name = "CloudForge health"
  timeout      = "10s"
  period       = "300s"

  http_check {
    path         = "/api/health"
    port         = 443
    use_ssl      = true
    validate_ssl = true
  }

  monitored_resource {
    type = "uptime_url"
    labels = {
      project_id = var.project_id
      host       = var.domain
    }
  }
  depends_on = [google_project_service.enabled]
}

resource "google_monitoring_alert_policy" "down" {
  count        = var.domain != "" && nonsensitive(var.alert_email) != "" ? 1 : 0
  display_name = "CloudForge is down"
  combiner     = "OR"

  conditions {
    display_name = "Health check failing"
    condition_threshold {
      filter          = "metric.type=\"monitoring.googleapis.com/uptime_check/check_passed\" AND resource.type=\"uptime_url\" AND metric.label.check_id=\"${google_monitoring_uptime_check_config.app[0].uptime_check_id}\""
      comparison      = "COMPARISON_GT"
      threshold_value = 1
      duration        = "600s"
      aggregations {
        alignment_period     = "1200s"
        per_series_aligner   = "ALIGN_NEXT_OLDER"
        cross_series_reducer = "REDUCE_COUNT_FALSE"
        group_by_fields      = ["resource.label.*"]
      }
      trigger {
        count = 1
      }
    }
  }

  notification_channels = [google_monitoring_notification_channel.email[0].id]
}

resource "google_billing_budget" "monthly" {
  count           = nonsensitive(var.billing_account) == "" ? 0 : 1
  billing_account = var.billing_account
  display_name    = "CloudForge monthly"

  # Count spending before credits, so the free trial's credit does not hide it.
  budget_filter {
    projects               = ["projects/${data.google_project.this.number}"]
    credit_types_treatment = "EXCLUDE_ALL_CREDITS"
  }

  amount {
    specified_amount {
      currency_code = var.budget_currency
      units         = tostring(var.budget_amount)
    }
  }

  dynamic "threshold_rules" {
    for_each = [0.5, 0.9, 1.0]
    content {
      threshold_percent = threshold_rules.value
    }
  }

  all_updates_rule {
    monitoring_notification_channels = google_monitoring_notification_channel.email[*].id
    disable_default_iam_recipients   = false
  }
  depends_on = [google_project_service.enabled]
}

data "google_project" "this" {}

# Optional: run the domain's DNS in Google. The registrar must then use the name servers in the
# output; until it does, keep the A record wherever the domain is managed now.
resource "google_dns_managed_zone" "app" {
  count      = var.manage_dns && var.domain != "" ? 1 : 0
  name       = "cloudforge"
  dns_name   = "${var.domain}."
  depends_on = [google_project_service.enabled]
}

resource "google_dns_record_set" "app" {
  count        = length(google_dns_managed_zone.app)
  managed_zone = google_dns_managed_zone.app[0].name
  name         = "${var.domain}."
  type         = "A"
  ttl          = 300
  rrdatas      = [google_compute_address.app.address]
}

# Logs are kept a year, the minimum CloudForge's own catalog accepts for a design
# (packages/catalog/kinds/observability.yaml). Google keeps 30 days unless told otherwise.
resource "google_logging_project_bucket_config" "default" {
  project        = var.project_id
  location       = "global"
  bucket_id      = "_Default"
  retention_days = 365

  depends_on = [google_project_service.enabled]
}
