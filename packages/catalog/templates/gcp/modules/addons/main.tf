resource "google_project_service" "this" {
  for_each = toset(concat(
    length(var.registries) > 0 ? ["artifactregistry.googleapis.com"] : [],
    length(var.event_streams) > 0 ? ["pubsub.googleapis.com"] : [],
    length(var.data_warehouses) > 0 ? ["bigquery.googleapis.com"] : [],
    length(var.file_shares) > 0 ? ["file.googleapis.com"] : [],
    length(var.workflows) > 0 ? ["workflows.googleapis.com"] : [],
    length(var.ai_models) > 0 ? ["aiplatform.googleapis.com"] : [],
    length(var.user_directories) > 0 ? ["identitytoolkit.googleapis.com"] : [],
  ))

  project            = var.project_id
  service            = each.key
  disable_on_destroy = false
}

# Container images -------------------------------------------------------------------------------

resource "google_artifact_registry_repository" "this" {
  #checkov:skip=CKV_GCP_84:Encrypted with Google-managed keys.
  for_each = var.registries

  location      = var.region
  repository_id = "${var.name}-${replace(each.key, "_", "-")}"
  format        = "DOCKER"
  labels        = { node = lower(each.key) }

  docker_config {
    immutable_tags = true
  }

  cleanup_policies {
    id     = "keep-newest"
    action = "KEEP"

    most_recent_versions {
      keep_count = each.value.keep_images
    }
  }

  cleanup_policies {
    id     = "delete-the-rest"
    action = "DELETE"

    condition {
      tag_state = "ANY"
    }
  }

  depends_on = [google_project_service.this]
}

resource "google_artifact_registry_repository_iam_member" "pull" {
  for_each = { for k, g in var.grants : k => g if g.access == "pull" }

  location   = var.region
  repository = google_artifact_registry_repository.this[each.value.target].name
  role       = "roles/artifactregistry.reader"
  member     = var.members[each.value.workload]
}

# Event streams: a topic that keeps its events, and a subscription for each reader ----------------

resource "google_pubsub_topic" "stream" {
  #checkov:skip=CKV_GCP_83:Encrypted with Google-managed keys.
  for_each = var.event_streams

  name                       = "${var.name}-${each.key}"
  message_retention_duration = "${each.value.retention_hours * 3600}s"

  message_storage_policy {
    allowed_persistence_regions = [var.region]
  }

  depends_on = [google_project_service.this]
}

resource "google_pubsub_subscription" "reader" {
  for_each = { for k, g in var.grants : k => g if g.access == "read" }

  name                         = "${var.name}-${replace(each.key, ".", "-")}"
  topic                        = google_pubsub_topic.stream[each.value.target].id
  enable_message_ordering      = true
  enable_exactly_once_delivery = true
}

resource "google_pubsub_topic_iam_member" "write" {
  for_each = { for k, g in var.grants : k => g if g.access == "write" }

  topic  = google_pubsub_topic.stream[each.value.target].id
  role   = "roles/pubsub.publisher"
  member = var.members[each.value.workload]
}

resource "google_pubsub_subscription_iam_member" "read" {
  for_each = google_pubsub_subscription.reader

  subscription = each.value.id
  role         = "roles/pubsub.subscriber"
  member       = var.members[var.grants[each.key].workload]
}

# User sign-in: Identity Platform has one configuration for the project --------------------------

resource "google_identity_platform_config" "this" {
  for_each = var.user_directories

  project = var.project_id

  sign_in {
    allow_duplicate_emails = false

    email {
      enabled           = true
      password_required = true
    }
  }

  client {
    permissions {
      disabled_user_signup = !each.value.self_sign_up
    }
  }

  mfa {
    state = each.value.mfa == "required" ? "MANDATORY" : "ENABLED"

    provider_configs {
      state = "ENABLED"

      totp_provider_config {
        adjacent_intervals = 1
      }
    }
  }

  depends_on = [google_project_service.this]
}

# Data warehouse ----------------------------------------------------------------------------------

resource "google_bigquery_dataset" "this" {
  #checkov:skip=CKV_GCP_81:Encrypted with Google-managed keys.
  for_each = var.data_warehouses

  dataset_id  = replace("${var.name}_${each.key}", "-", "_")
  location    = var.region
  description = "Data warehouse"
  labels      = { node = lower(each.key) }

  depends_on = [google_project_service.this]
}

resource "google_bigquery_dataset_iam_member" "query" {
  for_each = { for k, g in var.grants : k => g if g.access == "query" }

  dataset_id = google_bigquery_dataset.this[each.value.target].dataset_id
  role       = "roles/bigquery.dataEditor"
  member     = var.members[each.value.workload]
}

# Running a query is a right on the project, not on a dataset.
resource "google_project_iam_member" "query" {
  for_each = toset([for g in values(var.grants) : g.workload if g.access == "query"])

  project = var.project_id
  role    = "roles/bigquery.jobUser"
  member  = var.members[each.key]
}

# VPN to an office with fixed routes. Use HA VPN instead when the office device speaks BGP ----------

resource "google_compute_vpn_gateway" "this" {
  count = length(var.vpns) > 0 ? 1 : 0

  name    = "${var.name}-vpn"
  network = var.network_id
  region  = var.region
}

resource "google_compute_address" "vpn" {
  count = length(var.vpns) > 0 ? 1 : 0

  name   = "${var.name}-vpn"
  region = var.region
}

resource "google_compute_forwarding_rule" "vpn" {
  for_each = length(var.vpns) > 0 ? { esp = null, udp500 = "500", udp4500 = "4500" } : {}

  name        = "${var.name}-vpn-${each.key}"
  region      = var.region
  ip_protocol = each.key == "esp" ? "ESP" : "UDP"
  port_range  = each.value
  ip_address  = google_compute_address.vpn[0].address
  target      = google_compute_vpn_gateway.this[0].id
}

resource "random_password" "vpn" {
  for_each = var.vpns

  length  = 48
  special = false
}

resource "google_compute_vpn_tunnel" "this" {
  for_each = var.vpns

  name                    = "${var.name}-${replace(each.key, "_", "-")}"
  region                  = var.region
  target_vpn_gateway      = google_compute_vpn_gateway.this[0].id
  peer_ip                 = each.value.peer_ip
  ike_version             = 2
  shared_secret           = random_password.vpn[each.key].result
  local_traffic_selector  = [var.network_cidr]
  remote_traffic_selector = [each.value.remote_cidr]

  depends_on = [google_compute_forwarding_rule.vpn]
}

resource "google_compute_route" "vpn" {
  for_each = var.vpns

  name                = "${var.name}-${replace(each.key, "_", "-")}"
  network             = var.network_id
  dest_range          = each.value.remote_cidr
  next_hop_vpn_tunnel = google_compute_vpn_tunnel.this[each.key].id
}

resource "google_compute_firewall" "office" {
  for_each = var.office_flows

  name          = "${var.name}-${replace(replace(each.key, "_", "-"), ".", "-")}"
  network       = var.network_id
  direction     = "INGRESS"
  source_ranges = [var.vpns[each.value.vpn].remote_cidr]
  target_tags   = [replace(each.value.target, "_", "-")]

  allow {
    protocol = "tcp"
    ports    = [tostring(each.value.port)]
  }

  log_config {
    metadata = "INCLUDE_ALL_METADATA"
  }
}

# Shared files: anything inside the network can reach the folder; Filestore has no sign-in ----------

resource "google_filestore_instance" "this" {
  for_each = var.file_shares

  name     = "${var.name}-${replace(each.key, "_", "-")}"
  location = var.region
  tier     = "REGIONAL"
  labels   = { node = lower(each.key) }

  file_shares {
    name        = "files"
    capacity_gb = max(1024, ceil(each.value.storage_gb / 256) * 256)
  }

  networks {
    network = var.network_id
    modes   = ["MODE_IPV4"]
  }

  depends_on = [google_project_service.this]
}

# Workflows ------------------------------------------------------------------------------------------

resource "google_service_account" "workflow" {
  for_each = var.workflows

  account_id   = "wf-${substr(replace(lower("${each.key}-${var.name}"), "_", "-"), 0, 24)}x"
  display_name = "Workflow ${each.key}"
}

resource "google_project_iam_member" "workflow_logs" {
  for_each = var.workflows

  project = var.project_id
  role    = "roles/logging.logWriter"
  member  = google_service_account.workflow[each.key].member
}

resource "google_workflows_workflow" "this" {
  for_each = var.workflows

  name                = "${var.name}-${replace(each.key, "_", "-")}"
  region              = var.region
  description         = each.value.name
  service_account     = google_service_account.workflow[each.key].id
  call_log_level      = "LOG_ERRORS_ONLY"
  deletion_protection = false
  labels              = { node = lower(each.key) }

  # Replace this one step with yours.
  source_contents = yamlencode({ main = { steps = [{ start = { return = "ok" } }] } })

  depends_on = [google_project_service.this]
}

# Google Cloud gives the rights to start a workflow and to call a model on the whole project.
resource "google_project_iam_member" "call" {
  for_each = { for k, g in var.grants : k => g if contains(["start", "invoke"], g.access) }

  project = var.project_id
  role    = each.value.access == "start" ? "roles/workflows.invoker" : "roles/aiplatform.user"
  member  = var.members[each.value.workload]
}
