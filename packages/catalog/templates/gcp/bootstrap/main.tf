variable "project_id" {
  type        = string
  description = "Project to deploy into."
}

variable "name" {
  type        = string
  description = "Prefix for the state bucket."
}

variable "region" {
  type        = string
  description = "Region the state is stored in."
}

terraform {
  required_version = ">= 1.11.0, < 2.0.0"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 8.0"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.0"
    }
  }
}

provider "google" {
  project = var.project_id
  region  = var.region
}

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

output "state_bucket" {
  description = "Pass to terraform init as -backend-config=bucket=NAME."
  value       = google_storage_bucket.state.name
}
