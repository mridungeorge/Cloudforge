# Passwords are generated at apply time and written straight to the server and Secret Manager
# through write-only arguments, so they are never stored in state or files.
ephemeral "random_password" "sql" {
  for_each = var.sql_databases

  length  = 32
  special = false
}

resource "google_secret_manager_secret" "sql" {
  #checkov:skip=CKV_GCP_141:Encrypted with Google-managed keys.
  for_each = var.sql_databases

  secret_id = "${var.name}-${each.key}-password"

  replication {
    user_managed {
      replicas {
        location = var.region
      }
    }
  }
}

resource "google_secret_manager_secret_version" "sql" {
  for_each = var.sql_databases

  secret                 = google_secret_manager_secret.sql[each.key].id
  secret_data_wo         = "Aa1-${ephemeral.random_password.sql[each.key].result}"
  secret_data_wo_version = 1
}

resource "google_secret_manager_secret_iam_member" "sql" {
  for_each = var.sql_access

  secret_id = google_secret_manager_secret.sql[each.value.database].id
  role      = "roles/secretmanager.secretAccessor"
  member    = var.members[each.value.workload]
}

# Private address only. High availability and backups follow the design.
resource "google_sql_database_instance" "this" {
  #checkov:skip=CKV_GCP_6:TLS is required through ssl_mode.
  #checkov:skip=CKV_GCP_79:The newest major version this generator uses.
  #checkov:skip=CKV_GCP_51:Set from local.postgres_flags, which Checkov cannot evaluate.
  #checkov:skip=CKV_GCP_52:Set from local.postgres_flags, which Checkov cannot evaluate.
  #checkov:skip=CKV_GCP_53:Set from local.postgres_flags, which Checkov cannot evaluate.
  #checkov:skip=CKV_GCP_54:Set from local.postgres_flags, which Checkov cannot evaluate.
  #checkov:skip=CKV_GCP_108:Set from local.postgres_flags, which Checkov cannot evaluate.
  #checkov:skip=CKV_GCP_109:Set from local.postgres_flags, which Checkov cannot evaluate.
  #checkov:skip=CKV_GCP_110:Set from local.postgres_flags, which Checkov cannot evaluate.
  #checkov:skip=CKV_GCP_111:Set from local.postgres_flags, which Checkov cannot evaluate.
  #checkov:skip=CKV_GCP_137:Set from local.postgres_flags, which Checkov cannot evaluate.
  #checkov:skip=CKV_GCP_145:Set from local.postgres_flags, which Checkov cannot evaluate.
  #checkov:skip=CKV2_GCP_13:Set from local.postgres_flags, which Checkov cannot evaluate.
  #checkov:skip=CKV_GCP_138:Set from local.mysql_flags, which Checkov cannot evaluate.
  #checkov:skip=CKV2_GCP_20:MySQL binary logging is switched on by binary_log_enabled below.
  for_each = var.sql_databases

  name                = "${var.name}-${replace(each.key, "_", "-")}-${var.suffix}"
  region              = var.region
  database_version    = each.value.database_version
  deletion_protection = var.protect

  settings {
    tier                        = each.value.tier
    edition                     = "ENTERPRISE"
    availability_type           = each.value.multi_zone ? "REGIONAL" : "ZONAL"
    disk_type                   = "PD_SSD"
    disk_size                   = each.value.storage_gb
    disk_autoresize             = true
    deletion_protection_enabled = var.protect

    ip_configuration {
      ipv4_enabled    = false
      private_network = var.network_id
      ssl_mode        = "ENCRYPTED_ONLY"
    }

    backup_configuration {
      enabled                        = true
      binary_log_enabled             = startswith(each.value.database_version, "MYSQL")
      point_in_time_recovery_enabled = startswith(each.value.database_version, "POSTGRES") ? each.value.point_in_time_recovery : null
      transaction_log_retention_days = min(each.value.retained_backups, 7)

      backup_retention_settings {
        retained_backups = each.value.retained_backups
      }
    }

    password_validation_policy {
      enable_password_policy = true
      min_length             = 16
      complexity             = "COMPLEXITY_DEFAULT"
    }

    dynamic "database_flags" {
      for_each = startswith(each.value.database_version, "POSTGRES") ? local.postgres_flags : local.mysql_flags

      content {
        name  = database_flags.key
        value = database_flags.value
      }
    }
  }
  # stateful
}

resource "google_sql_user" "this" {
  for_each = var.sql_databases

  name                = "dbadmin"
  instance            = google_sql_database_instance.this[each.key].name
  password_wo         = "Aa1-${ephemeral.random_password.sql[each.key].result}"
  password_wo_version = 1
}

resource "google_redis_instance" "this" {
  for_each = var.caches

  name                    = "${var.name}-${replace(each.key, "_", "-")}"
  region                  = var.region
  tier                    = each.value.high_availability ? "STANDARD_HA" : "BASIC"
  memory_size_gb          = each.value.memory_gb
  authorized_network      = var.network_id
  connect_mode            = "PRIVATE_SERVICE_ACCESS"
  auth_enabled            = true
  transit_encryption_mode = "SERVER_AUTHENTICATION"
}

locals {
  postgres_flags = {
    log_checkpoints            = "on"
    log_connections            = "on"
    log_disconnections         = "on"
    log_duration               = "on"
    log_hostname               = "on"
    log_lock_waits             = "on"
    log_min_duration_statement = "-1"
    log_min_error_statement    = "error"
    log_min_messages           = "warning"
    log_error_verbosity        = "default"
    log_statement              = "ddl"
    "cloudsql.enable_pgaudit"  = "on"
  }
  mysql_flags = {
    local_infile       = "off"
    skip_show_database = "on"
  }
}
