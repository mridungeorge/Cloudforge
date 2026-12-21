# Accounts and designs live in Cloud SQL for PostgreSQL. It has a private address only, reached
# from the VM over a peering to Google's service network, and refuses unencrypted connections.
resource "google_compute_global_address" "services" {
  name          = "cloudforge-services"
  purpose       = "VPC_PEERING"
  address_type  = "INTERNAL"
  address       = "10.30.0.0"
  prefix_length = 20
  network       = google_compute_network.app.id
}

resource "google_service_networking_connection" "services" {
  network                 = google_compute_network.app.id
  service                 = "servicenetworking.googleapis.com"
  reserved_peering_ranges = [google_compute_global_address.services.name]
  depends_on              = [google_project_service.enabled, google_project_iam_member.terraform]
}

# db-f1-micro is the cheapest tier: shared CPU, 25 connections, and no Google SLA. Change
# var.database_tier for more; that restarts the database.
resource "google_sql_database_instance" "app" {
  name                = "cloudforge"
  region              = var.region
  database_version    = "POSTGRES_17"
  deletion_protection = true # Terraform may not delete it; the setting below stops everyone else

  settings {
    tier                        = var.database_tier
    edition                     = "ENTERPRISE"
    availability_type           = "ZONAL"
    disk_type                   = "PD_SSD"
    disk_size                   = 10
    disk_autoresize             = true
    disk_autoresize_limit       = 20 # GB; a cap on what a runaway table can cost
    deletion_protection_enabled = true

    location_preference {
      zone = var.zone # beside the VM
    }

    ip_configuration {
      ipv4_enabled    = false
      private_network = google_compute_network.app.id
      ssl_mode        = "ENCRYPTED_ONLY"
    }

    # A daily backup kept 14 days, and any minute of the last 7 days. 17:00 UTC is after the
    # VM's own snapshot.
    backup_configuration {
      enabled                        = true
      start_time                     = "17:00"
      location                       = var.region
      point_in_time_recovery_enabled = true
      transaction_log_retention_days = 7
      backup_retention_settings {
        retained_backups = 14
      }
    }

    # Sunday 18:00 UTC, early Monday in Sydney.
    maintenance_window {
      day          = 7
      hour         = 18
      update_track = "stable"
    }
  }

  depends_on = [google_service_networking_connection.services]
}

resource "google_sql_database" "app" {
  name     = "cloudforge"
  instance = google_sql_database_instance.app.name
}

# The password is made during the apply and written only to the database and Secret Manager.
# Both arguments are write-only, so it is in no plan or state file. To change it, or if an apply
# stopped between the two, raise var.database_password_version by one and release again.
ephemeral "random_password" "database" {
  length  = 40
  special = false
}

resource "google_sql_user" "app" {
  name                = "cloudforge"
  instance            = google_sql_database_instance.app.name
  password_wo         = ephemeral.random_password.database.result
  password_wo_version = var.database_password_version
}

resource "google_secret_manager_secret" "database" {
  secret_id = "cloudforge-database"
  replication {
    user_managed {
      replicas {
        location = var.region
      }
    }
  }
  depends_on = [google_project_service.enabled]
}

# Line one is the API's setting; the rest is the server's certificate authority, which release.sh
# saves as the file the address names, so the API checks it is talking to this database.
resource "google_secret_manager_secret_version" "database" {
  secret                 = google_secret_manager_secret.database.id
  secret_data_wo_version = var.database_password_version
  secret_data_wo = join("\n", [
    "CLOUDFORGE_DATABASE_URL=postgresql://${google_sql_user.app.name}:${ephemeral.random_password.database.result}@${google_sql_database_instance.app.private_ip_address}:5432/${google_sql_database.app.name}?sslmode=verify-ca&sslrootcert=/etc/cloudforge-db/ca.pem",
    google_sql_database_instance.app.server_ca_cert[0].cert,
  ])
}

resource "google_secret_manager_secret_iam_member" "vm_database" {
  secret_id = google_secret_manager_secret.database.id
  role      = "roles/secretmanager.secretAccessor"
  member    = google_service_account.vm.member
}
