# Static sites. The bucket stays private: only the load balancer's service account may read it
# (Cloud CDN private bucket access), so visitors reach the files through the site address.
resource "google_storage_bucket" "site" {
  #checkov:skip=CKV_GCP_62:Requests are logged by the load balancer in front of the bucket.
  for_each = var.static_sites

  name                        = "${var.name}-${replace(each.key, "_", "-")}-${var.suffix}"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"

  versioning {
    enabled = true
  }

  website {
    main_page_suffix = each.value.index_document
  }
}

resource "google_compute_backend_bucket" "site" {
  for_each = var.static_sites

  name        = "${var.name}-${replace(each.key, "_", "-")}"
  bucket_name = google_storage_bucket.site[each.key].name
  enable_cdn  = true

  # Private bucket access needs every response cached.
  cdn_policy {
    cache_mode  = "FORCE_CACHE_ALL"
    default_ttl = 3600
    client_ttl  = 3600
  }
}

# The service account exists once the project has a backend bucket.
resource "google_storage_bucket_iam_member" "balancer" {
  for_each = var.static_sites

  bucket = google_storage_bucket.site[each.key].name
  role   = "roles/storage.objectViewer"
  member = "serviceAccount:service-${var.project_number}@https-lb.iam.gserviceaccount.com"

  depends_on = [google_compute_backend_bucket.site]
}

resource "google_compute_url_map" "site" {
  for_each = var.static_sites

  name            = "${var.name}-${replace(each.key, "_", "-")}"
  default_service = google_compute_backend_bucket.site[each.key].id
}

resource "google_compute_managed_ssl_certificate" "site" {
  for_each = var.static_sites

  name = "${var.name}-${replace(each.key, "_", "-")}"

  managed {
    domains = [var.site_domains[each.key]]
  }
}

resource "google_compute_ssl_policy" "site" {
  name            = "${var.name}-site-tls"
  profile         = "MODERN"
  min_tls_version = "TLS_1_2"
}

resource "google_compute_target_https_proxy" "site" {
  for_each = var.static_sites

  name             = "${var.name}-${replace(each.key, "_", "-")}"
  url_map          = google_compute_url_map.site[each.key].id
  ssl_certificates = [google_compute_managed_ssl_certificate.site[each.key].id]
  ssl_policy       = google_compute_ssl_policy.site.id
}

resource "google_compute_global_address" "site" {
  for_each = var.static_sites

  name = "${var.name}-${replace(each.key, "_", "-")}"
}

resource "google_compute_global_forwarding_rule" "site" {
  for_each = var.static_sites

  name                  = "${var.name}-${replace(each.key, "_", "-")}"
  load_balancing_scheme = "EXTERNAL_MANAGED"
  ip_address            = google_compute_global_address.site[each.key].id
  port_range            = "443"
  target                = google_compute_target_https_proxy.site[each.key].id
}
