locals {
  services = [
    "artifactregistry.googleapis.com",
    "billingbudgets.googleapis.com",
    "cloudresourcemanager.googleapis.com",
    "compute.googleapis.com",
    "dns.googleapis.com",
    "iam.googleapis.com",
    "iamcredentials.googleapis.com",
    "iap.googleapis.com",
    "logging.googleapis.com",
    "monitoring.googleapis.com",
    "secretmanager.googleapis.com",
    "servicenetworking.googleapis.com",
    "serviceusage.googleapis.com",
    "sqladmin.googleapis.com",
    "sts.googleapis.com",
  ]
  registry = "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.images.repository_id}"
}

resource "google_project_service" "enabled" {
  for_each           = toset(local.services)
  service            = each.value
  disable_on_destroy = false
}

# Images for each release, tagged with the commit SHA. Old versions are removed after 30 days,
# but the 10 newest of each image always stay, so recent releases can be put back.
resource "google_artifact_registry_repository" "images" {
  repository_id = "cloudforge"
  location      = var.region
  format        = "DOCKER"
  description   = "CloudForge images"

  cleanup_policies {
    id     = "keep-recent"
    action = "KEEP"
    most_recent_versions {
      keep_count = 10
    }
  }
  cleanup_policies {
    id     = "delete-old"
    action = "DELETE"
    condition {
      tag_state  = "ANY"
      older_than = "2592000s"
    }
  }

  depends_on = [google_project_service.enabled]
}

# A network of its own, so the default network's open SSH rule never applies to the VM.
resource "google_compute_network" "app" {
  name                    = "cloudforge"
  auto_create_subnetworks = false
  depends_on              = [google_project_service.enabled]
}

resource "google_compute_subnetwork" "app" {
  name          = "cloudforge-${var.region}"
  network       = google_compute_network.app.id
  region        = var.region
  ip_cidr_range = "10.20.0.0/24"
}

resource "google_compute_firewall" "web" {
  name          = "cloudforge-web"
  network       = google_compute_network.app.id
  direction     = "INGRESS"
  source_ranges = ["0.0.0.0/0"]
  target_tags   = ["cloudforge"]
  allow {
    protocol = "tcp"
    ports    = ["80", "443"]
  }
  allow {
    protocol = "udp"
    ports    = ["443"]
  }
}

# SSH only through Identity-Aware Proxy, which checks Google sign-in first.
resource "google_compute_firewall" "iap_ssh" {
  name          = "cloudforge-iap-ssh"
  network       = google_compute_network.app.id
  direction     = "INGRESS"
  source_ranges = ["35.235.240.0/20"]
  target_tags   = ["cloudforge"]
  allow {
    protocol = "tcp"
    ports    = ["22"]
  }
}

resource "google_compute_address" "app" {
  name       = "cloudforge-ip"
  region     = var.region
  depends_on = [google_project_service.enabled]
}

# The app's settings and keys, as one environment file. Terraform creates the secret only; the
# owner adds its value (gcloud secrets versions add), so no key ever reaches Terraform state.
resource "google_secret_manager_secret" "app_env" {
  secret_id = "cloudforge-app-env"
  replication {
    user_managed {
      replicas {
        location = var.region
      }
    }
  }
  depends_on = [google_project_service.enabled]
}
