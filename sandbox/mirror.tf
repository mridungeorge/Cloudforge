terraform {
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "6.74.0"
    }
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "5.15.0"
    }
    google = {
      source  = "hashicorp/google"
      version = "8.12.0"
    }
    google-beta = {
      source  = "hashicorp/google-beta"
      version = "8.12.0"
    }
    random = {
      source  = "hashicorp/random"
      version = "3.9.1"
    }
    archive = {
      source  = "hashicorp/archive"
      version = "~> 2.0"
    }
  }
}
