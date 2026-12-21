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
  count = local.has_functions ? 1 : 0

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
  bucket = google_storage_bucket.source[0].name
  source = data.archive_file.placeholder[each.key].output_path
}

# Builds run as their own account instead of the broad default one.
resource "google_service_account" "builder" {
  count = local.has_functions ? 1 : 0

  account_id   = "build-${var.suffix}"
  display_name = "${var.name} function builds"
}

resource "google_project_iam_member" "builder" {
  for_each = toset(local.has_functions ? [
    "roles/artifactregistry.writer",
    "roles/logging.logWriter",
    "roles/storage.objectViewer",
  ] : [])

  project = var.project_id
  role    = each.value
  member  = google_service_account.builder[0].member
}

resource "google_cloudfunctions2_function" "this" {
  #checkov:skip=CKV_GCP_124:Ingress is limited per function; public ones require an IAM identity.
  for_each = var.functions

  name     = "${var.name}-${replace(each.key, "_", "-")}"
  location = var.region

  build_config {
    runtime         = each.value.runtime
    entry_point     = "handler"
    service_account = google_service_account.builder[0].name

    source {
      storage_source {
        bucket = google_storage_bucket.source[0].name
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

# A service behind the load balancer takes traffic from it, so the invoker check is turned off
# in place of granting access to everyone. Its ingress also admits requests from inside this
# project's VPC networks: those callers are trusted, so keep untrusted workloads out of them.
resource "google_cloud_run_v2_service" "this" {
  for_each = var.services

  name                 = "${var.name}-${replace(each.key, "_", "-")}"
  location             = var.region
  ingress              = each.value.behind_load_balancer ? "INGRESS_TRAFFIC_INTERNAL_LOAD_BALANCER" : "INGRESS_TRAFFIC_INTERNAL_ONLY"
  invoker_iam_disabled = each.value.behind_load_balancer
  deletion_protection  = var.protect

  template {
    service_account = var.service_accounts[each.key]

    scaling {
      min_instance_count = each.value.min_instances
      max_instance_count = each.value.max_instances
    }

    containers {
      image = var.images[each.key]

      ports {
        container_port = each.value.container_port
      }

      resources {
        limits = {
          cpu    = each.value.cpu
          memory = each.value.memory
        }
      }

      dynamic "env" {
        for_each = each.value.settings

        content {
          name  = env.key
          value = env.value
        }
      }
    }

    dynamic "vpc_access" {
      for_each = each.value.subnet == null ? [] : [each.value.subnet]

      content {
        egress = "PRIVATE_RANGES_ONLY"

        network_interfaces {
          network    = var.network_id
          subnetwork = var.subnet_ids[vpc_access.value]
        }
      }
    }
  }
}

data "google_compute_image" "ubuntu" {
  count = length(var.vm_groups) + length(var.vms) > 0 ? 1 : 0

  family  = "ubuntu-2404-lts-amd64"
  project = "ubuntu-os-cloud"
}

resource "google_compute_instance_template" "this" {
  #checkov:skip=CKV_GCP_38:Disks use Google-managed encryption keys.
  for_each = var.vm_groups

  name_prefix  = "${var.name}-${replace(each.key, "_", "-")}-"
  region       = var.region
  machine_type = each.value.machine_type
  tags         = [replace(each.key, "_", "-")]
  labels       = { role = each.key } # Ansible groups hosts by this

  disk {
    source_image = data.google_compute_image.ubuntu[0].self_link
    disk_type    = "pd-balanced"
    disk_size_gb = each.value.disk_gb
    boot         = true
    auto_delete  = true
  }

  # No external address; outbound traffic leaves through Cloud NAT.
  network_interface {
    network    = var.network_id
    subnetwork = var.subnet_ids[each.value.subnet]
  }

  service_account {
    email  = var.service_accounts[each.key]
    scopes = ["cloud-platform"]
  }

  shielded_instance_config {
    enable_secure_boot          = true
    enable_vtpm                 = true
    enable_integrity_monitoring = true
  }

  metadata = {
    block-project-ssh-keys = "true"
    enable-oslogin         = "TRUE"
    serial-port-enable     = "FALSE"
  }

  lifecycle {
    create_before_destroy = true
  }
}

resource "google_compute_health_check" "this" {
  for_each = var.vm_groups

  name = "${var.name}-${replace(each.key, "_", "-")}"

  dynamic "https_health_check" {
    for_each = each.value.protocol == "HTTPS" ? [1] : []

    content {
      port         = each.value.port
      request_path = each.value.health_check_path
    }
  }

  dynamic "http_health_check" {
    for_each = each.value.protocol == "HTTP" ? [1] : []

    content {
      port         = each.value.port
      request_path = each.value.health_check_path
    }
  }

  log_config {
    enable = true
  }
}

resource "google_compute_region_instance_group_manager" "this" {
  for_each = var.vm_groups

  name                      = "${var.name}-${replace(each.key, "_", "-")}"
  region                    = var.region
  base_instance_name        = "${var.name}-${replace(each.key, "_", "-")}"
  distribution_policy_zones = each.value.zones

  version {
    instance_template = google_compute_instance_template.this[each.key].id
  }

  named_port {
    name = "app"
    port = each.value.port
  }

  # Replacing on health is slow to start, so a new machine gets time to boot.
  auto_healing_policies {
    health_check      = google_compute_health_check.this[each.key].id
    initial_delay_sec = 600
  }
}

resource "google_compute_region_autoscaler" "this" {
  for_each = var.vm_groups

  name   = "${var.name}-${replace(each.key, "_", "-")}"
  region = var.region
  target = google_compute_region_instance_group_manager.this[each.key].id

  autoscaling_policy {
    min_replicas = each.value.min_instances
    max_replicas = each.value.max_instances

    cpu_utilization {
      target = 0.6
    }
  }
}

locals {
  has_functions = length(var.functions) > 0
}

resource "google_compute_instance" "this" {
  #checkov:skip=CKV_GCP_38:Disks use Google-managed encryption keys.
  for_each = var.vms

  name         = "${var.name}-${replace(each.key, "_", "-")}"
  zone         = each.value.zone
  machine_type = each.value.machine_type
  tags         = [replace(each.key, "_", "-")]
  labels       = { role = each.key } # Ansible groups hosts by this

  deletion_protection = var.protect

  boot_disk {
    initialize_params {
      image = data.google_compute_image.ubuntu[0].self_link
      type  = "pd-balanced"
      size  = each.value.disk_gb
    }
  }

  # No external address; outbound traffic leaves through Cloud NAT.
  network_interface {
    network    = var.network_id
    subnetwork = var.subnet_ids[each.value.subnet]
  }

  service_account {
    email  = var.service_accounts[each.key]
    scopes = ["cloud-platform"]
  }

  shielded_instance_config {
    enable_secure_boot          = true
    enable_vtpm                 = true
    enable_integrity_monitoring = true
  }

  metadata = {
    block-project-ssh-keys = "true"
    enable-oslogin         = "TRUE"
    serial-port-enable     = "FALSE"
  }
}

# Nodes get their own identity, with only what a node needs.
resource "google_service_account" "node" {
  for_each = var.clusters

  account_id   = "${trim(substr(replace(each.key, "_", "-"), 0, 16), "-")}-node-${var.suffix}"
  display_name = "${var.name} ${each.key} nodes"
}

resource "google_project_iam_member" "node" {
  for_each = var.clusters

  project = var.project_id
  role    = "roles/container.defaultNodeServiceAccount"
  member  = "serviceAccount:${google_service_account.node[each.key].email}"
}

# Private nodes and a private control plane. Pods get Google access through Workload Identity.
resource "google_container_cluster" "this" {
  #checkov:skip=CKV_GCP_12:The advanced datapath enforces network policy itself.
  #checkov:skip=CKV_GCP_65:Google Groups for RBAC needs a group your organisation owns.
  #checkov:skip=CKV_GCP_66:Binary Authorization needs a policy for your images.
  #checkov:skip=CKV_GCP_69:The default pool is removed; the node pool sets the metadata server.
  for_each = var.clusters

  name               = "${var.name}-${replace(each.key, "_", "-")}"
  location           = var.region
  node_locations     = each.value.zones
  network            = var.network_id
  subnetwork         = var.subnet_ids[each.value.subnet]
  min_master_version = each.value.version

  deletion_protection      = var.protect
  remove_default_node_pool = true
  initial_node_count       = 1

  networking_mode             = "VPC_NATIVE"
  datapath_provider           = "ADVANCED_DATAPATH"
  enable_shielded_nodes       = true
  enable_intranode_visibility = true

  resource_labels = { role = each.key }

  ip_allocation_policy {}

  private_cluster_config {
    enable_private_nodes    = true
    enable_private_endpoint = true
  }

  # No public ranges may reach the control plane.
  master_authorized_networks_config {}

  master_auth {
    client_certificate_config {
      issue_client_certificate = false
    }
  }

  release_channel {
    channel = "REGULAR"
  }

  workload_identity_config {
    workload_pool = "${var.project_id}.svc.id.goog"
  }

  node_config {
    service_account = google_service_account.node[each.key].email

    shielded_instance_config {
      enable_secure_boot          = true
      enable_integrity_monitoring = true
    }

    workload_metadata_config {
      mode = "GKE_METADATA"
    }

    metadata = {
      disable-legacy-endpoints = "true"
    }
  }

  depends_on = [google_project_iam_member.node]
}

resource "google_container_node_pool" "this" {
  for_each = var.clusters

  name           = "default"
  cluster        = google_container_cluster.this[each.key].id
  node_locations = each.value.zones

  initial_node_count = 1

  # Limits for the whole pool, as the design states them.
  autoscaling {
    total_min_node_count = each.value.min_nodes
    total_max_node_count = each.value.max_nodes
    location_policy      = "BALANCED"
  }

  management {
    auto_repair  = true
    auto_upgrade = true
  }

  node_config {
    machine_type    = each.value.machine_type
    image_type      = "COS_CONTAINERD"
    service_account = google_service_account.node[each.key].email
    oauth_scopes    = ["https://www.googleapis.com/auth/cloud-platform"]

    shielded_instance_config {
      enable_secure_boot          = true
      enable_integrity_monitoring = true
    }

    workload_metadata_config {
      mode = "GKE_METADATA"
    }

    metadata = {
      disable-legacy-endpoints = "true"
    }
  }
}
