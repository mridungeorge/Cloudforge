# Bucket names are global. One stable suffix keeps this one unique.
resource "random_string" "suffix" {
  length  = 6
  upper   = false
  special = false
}

#trivy:ignore:AVD-GCP-0066 Encrypted with Google-managed keys.
resource "google_storage_bucket" "state" {
  #checkov:skip=CKV_GCP_62:Access to state is recorded in the project's audit logs.
  name                        = "${var.name}-tfstate-${random_string.suffix.result}"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"

  versioning {
    enabled = true
  }

  lifecycle {
    prevent_destroy = true
  }
}
