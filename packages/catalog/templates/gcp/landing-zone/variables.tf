variable "name" {
  type        = string
  description = "Prefix for the folders and projects."
}

variable "admin_project_id" {
  type        = string
  description = "Existing project whose quota these calls use. It needs the Resource Manager, Billing and Organization Policy APIs."
}

variable "parent" {
  type        = string
  description = "Where the folders go: organizations/NUMBER or folders/NUMBER."

  validation {
    condition     = can(regex("^(organizations|folders)/[0-9]+$", var.parent))
    error_message = "Use organizations/NUMBER or folders/NUMBER."
  }
}

variable "billing_account" {
  type        = string
  description = "Billing account that pays for the projects."
}
