data "google_project" "this" {
  project_id = var.project_id
}

# Several names are global or must be unique in a project. One stable suffix keeps them apart.
resource "random_string" "suffix" {
  length  = 6
  upper   = false
  special = false
}

resource "google_project_service" "this" {
  for_each = var.services

  service            = each.value
  disable_on_destroy = false
}

# One service account per workload. No keys are ever created.
resource "google_service_account" "this" {
  for_each = var.workloads

  account_id   = "${trim(substr(replace(each.key, "_", "-"), 0, 22), "-")}-${random_string.suffix.result}"
  display_name = "${var.name} ${each.key}"

  depends_on = [google_project_service.this]
}

# Values are added outside Terraform so they never reach state.
resource "google_secret_manager_secret" "this" {
  #checkov:skip=CKV_GCP_141:Encrypted with Google-managed keys.
  for_each = var.secrets

  secret_id           = "${var.name}-${each.key}"
  version_destroy_ttl = "${each.value.recovery_window_days * 86400}s"

  # Keep the value in the chosen region.
  replication {
    user_managed {
      replicas {
        location = var.region
      }
    }
  }

  depends_on = [google_project_service.this]
}

resource "google_secret_manager_secret_iam_member" "accessor" {
  for_each = var.secret_access

  secret_id = google_secret_manager_secret.this[each.value.secret].id
  role      = "roles/secretmanager.secretAccessor"
  member    = google_service_account.this[each.value.workload].member
}

# Record reads and writes of data, not only changes to resources.
resource "google_project_iam_audit_config" "this" {
  for_each = var.audited_services

  project = var.project_id
  service = each.value

  audit_log_config {
    log_type = "ADMIN_READ"
  }

  audit_log_config {
    log_type = "DATA_READ"
  }

  audit_log_config {
    log_type = "DATA_WRITE"
  }
}

resource "google_kms_key_ring" "this" {
  count = length(var.kms_keys) > 0 ? 1 : 0

  name     = "${var.name}-${random_string.suffix.result}"
  location = var.region

  depends_on = [google_project_service.this]
}

resource "google_kms_crypto_key" "this" {
  for_each = var.kms_keys

  name                       = replace(each.key, "_", "-")
  key_ring                   = google_kms_key_ring.this[0].id
  rotation_period            = "7776000s"
  destroy_scheduled_duration = "${each.value.deletion_window_days * 86400}s"

  lifecycle {
    prevent_destroy = true
  }
}

# Machines may write logs and metrics, nothing else.
resource "google_project_iam_member" "machine_logs" {
  for_each = { for k, v in var.workloads : k => v if contains(["vm_group", "vm_single"], v.kind) }

  project = var.project_id
  role    = "roles/logging.logWriter"
  member  = "serviceAccount:${google_service_account.this[each.key].email}"
}

resource "google_project_iam_member" "machine_metrics" {
  for_each = { for k, v in var.workloads : k => v if contains(["vm_group", "vm_single"], v.kind) }

  project = var.project_id
  role    = "roles/monitoring.metricWriter"
  member  = "serviceAccount:${google_service_account.this[each.key].email}"
}
