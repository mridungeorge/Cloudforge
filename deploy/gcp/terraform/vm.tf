# One VM runs the whole app with Docker Compose; releases are put on it by
# .github/workflows/gcp-deploy.yml. Its disk holds
# people's accounts and designs, so Terraform may not delete or replace it.
data "google_compute_image" "debian" {
  family  = "debian-12"
  project = "debian-cloud"
}

resource "google_compute_instance" "app" {
  name                      = "cloudforge"
  zone                      = var.zone
  machine_type              = var.machine_type
  tags                      = ["cloudforge"]
  allow_stopping_for_update = true
  deletion_protection       = true

  boot_disk {
    initialize_params {
      image = data.google_compute_image.debian.self_link
      size  = 50
      type  = "pd-balanced"
    }
  }

  network_interface {
    subnetwork = google_compute_subnetwork.app.id
    access_config {
      nat_ip = google_compute_address.app.address
    }
  }

  service_account {
    email  = google_service_account.vm.email
    scopes = ["cloud-platform"]
  }

  shielded_instance_config {
    enable_secure_boot          = true
    enable_vtpm                 = true
    enable_integrity_monitoring = true
  }

  metadata = {
    enable-oslogin         = "TRUE"
    block-project-ssh-keys = "TRUE"
    startup-script         = file("${path.module}/../vm-startup.sh")
  }

  lifecycle {
    # A newer Debian image must not replace a running VM; rebuild it on purpose instead.
    ignore_changes = [boot_disk[0].initialize_params[0].image]
  }

  depends_on = [google_project_iam_member.vm]
}

# The VM disk holds the accounts, the designs and the research review queue.
# A daily snapshot kept 30 days in Sydney is the recovery point the self-design asks for
# (docs/architecture/self-design.json, ADR 6). 16:00 UTC is early morning in Sydney.
resource "google_compute_resource_policy" "daily_snapshot" {
  name   = "cloudforge-daily-snapshot"
  region = var.region

  snapshot_schedule_policy {
    schedule {
      daily_schedule {
        days_in_cycle = 1
        start_time    = "16:00"
      }
    }
    retention_policy {
      max_retention_days    = 30
      on_source_disk_delete = "KEEP_AUTO_SNAPSHOTS"
    }
    snapshot_properties {
      storage_locations = [var.region]
    }
  }

  depends_on = [google_project_service.enabled]
}

resource "google_compute_disk_resource_policy_attachment" "daily_snapshot" {
  name = google_compute_resource_policy.daily_snapshot.name
  disk = google_compute_instance.app.name # the boot disk takes the instance's name
  zone = var.zone
}
