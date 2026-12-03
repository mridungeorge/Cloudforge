# Each function gets a placeholder package so the first apply succeeds. Publish real code from
# your delivery pipeline; Terraform then leaves the code alone.
data "archive_file" "placeholder" {
  for_each = var.functions

  type        = "zip"
  output_path = "${path.module}/.build/${each.key}.zip"

  dynamic "source" {
    for_each = each.value.source_files

    content {
      filename = source.key
      content  = source.value
    }
  }
}

#trivy:ignore:AVD-GCP-0066 Encrypted with Google-managed keys.
resource "google_storage_bucket" "source" {
  #checkov:skip=CKV_GCP_62:Access is recorded in the project's audit logs.
  name                        = "${var.name}-source-${var.suffix}"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"

  versioning {
    enabled = true
  }
}

resource "google_storage_bucket_object" "source" {
  for_each = var.functions

  name   = "${each.key}-${data.archive_file.placeholder[each.key].output_md5}.zip"
  bucket = google_storage_bucket.source.name
  source = data.archive_file.placeholder[each.key].output_path
}

# Builds run as their own account instead of the broad default one.
resource "google_service_account" "builder" {
  account_id   = "build-${var.suffix}"
  display_name = "${var.name} function builds"
}

resource "google_project_iam_member" "builder" {
  for_each = toset([
    "roles/artifactregistry.writer",
    "roles/logging.logWriter",
    "roles/storage.objectViewer",
  ])

  project = var.project_id
  role    = each.value
  member  = google_service_account.builder.member
}

resource "google_cloudfunctions2_function" "this" {
  #checkov:skip=CKV_GCP_124:Ingress is limited per function; public ones require an IAM identity.
  for_each = var.functions

  name     = "${var.name}-${replace(each.key, "_", "-")}"
  location = var.region

  build_config {
    runtime         = each.value.runtime
    entry_point     = "handler"
    service_account = google_service_account.builder.name

    source {
      storage_source {
        bucket = google_storage_bucket.source.name
        object = google_storage_bucket_object.source[each.key].name
      }
    }
  }

  service_config {
    service_account_email          = var.service_accounts[each.key]
    available_memory               = "${each.value.memory_mb}M"
    timeout_seconds                = each.value.timeout_seconds
    max_instance_count             = 40
    ingress_settings               = each.value.public ? "ALLOW_ALL" : "ALLOW_INTERNAL_ONLY"
    all_traffic_on_latest_revision = true
    environment_variables          = each.value.settings
  }

  lifecycle {
    ignore_changes = [build_config[0].source]
  }

  depends_on = [google_project_iam_member.builder]
}

# Only the callers the design draws may invoke a function.
resource "google_cloud_run_v2_service_iam_member" "invoker" {
  for_each = var.invokers

  name     = google_cloudfunctions2_function.this[each.value.function].name
  location = var.region
  role     = "roles/run.invoker"
  member   = var.members[each.value.caller]
}
