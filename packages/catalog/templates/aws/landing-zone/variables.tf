variable "name" {
  type        = string
  description = "Prefix for the organizational units, accounts and policies."
}

variable "region" {
  type        = string
  description = "Region the provider signs in to."
}

variable "account_emails" {
  type        = map(string)
  description = "A unique email address for each environment's account. AWS sends its root user mail there."

  validation {
    condition     = length(distinct(values(var.account_emails))) == length(var.account_emails)
    error_message = "Every AWS account needs its own email address."
  }
}

variable "admin_role_name" {
  type        = string
  description = "Role the management account uses to administer each new account."
  default     = "OrganizationAccountAccessRole"
}
