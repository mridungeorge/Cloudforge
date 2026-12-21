# CloudForge's own Google Cloud project (deploy/gcp/README.md). State is kept in a bucket that
# bootstrap.sh creates: terraform init -backend-config="bucket=<project>-tfstate"
terraform {
  required_version = ">= 1.11, < 2.0" # write-only arguments, database.tf
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 8.12"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.9"
    }
  }
  backend "gcs" {
    prefix = "cloudforge"
  }
}

provider "google" {
  project               = var.project_id
  region                = var.region
  zone                  = var.zone
  billing_project       = var.project_id
  user_project_override = true # budgets are billed to this project's quota
}
