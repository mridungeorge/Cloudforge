# Where the environments live: one project each, in a folder for production and one for everything
# else, with organization policies that apply to every project below them.
resource "random_string" "suffix" {
  length  = 4
  special = false
  upper   = false
}

resource "google_folder" "project" {
  display_name        = var.name
  parent              = var.parent
  deletion_protection = true
}

resource "google_folder" "class" {
  for_each = toset(distinct([for e in local.environments : e.class]))

  display_name        = each.key
  parent              = google_folder.project.name
  deletion_protection = true
}

resource "google_project" "environment" {
  for_each = local.environments

  name                = "${var.name}-${each.key}"
  project_id          = "${var.name}-${each.key}-${random_string.suffix.result}"
  folder_id           = google_folder.class[each.value.class].folder_id
  billing_account     = var.billing_account
  auto_create_network = false
  deletion_policy     = "PREVENT"
}

# Who read and changed what, for every service in every project.
resource "google_project_iam_audit_config" "environment" {
  for_each = local.environments

  project = google_project.environment[each.key].project_id
  service = "allServices"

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

# "global" stays allowed: the default log bucket of every project is there.
resource "google_org_policy_policy" "locations" {
  name   = "${google_folder.project.name}/policies/gcp.resourceLocations"
  parent = google_folder.project.name

  spec {
    rules {
      values {
        allowed_values = concat([for r in local.allowed_regions : "in:${r}-locations"], ["global"])
      }
    }
  }
}

resource "google_org_policy_policy" "enforced" {
  for_each = toset([
    "compute.skipDefaultNetworkCreation",
    "iam.disableServiceAccountKeyCreation",
    "storage.publicAccessPrevention",
  ])

  name   = "${google_folder.project.name}/policies/${each.key}"
  parent = google_folder.project.name

  spec {
    rules {
      enforce = "TRUE"
    }
  }
}
