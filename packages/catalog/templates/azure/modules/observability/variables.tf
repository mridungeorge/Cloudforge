variable "name" {
  type        = string
  description = "Prefix for resource names."
}

variable "resource_group_name" {
  type        = string
  description = "Resource group to create in."
}

variable "resource_group_id" {
  type        = string
  description = "Resource group the budget watches."
}

variable "subscription_id" {
  type        = string
  description = "Subscription whose activity log is kept."
}

variable "tags" {
  type        = map(string)
  description = "Tags applied to every resource."
}

variable "workspace_id" {
  type        = string
  description = "Log Analytics workspace."
}

variable "alert_email" {
  type        = string
  description = "Address that receives alerts."
}

variable "insights_ids" {
  type        = map(string)
  description = "Application Insights components to watch for failed requests."
  default     = {}
}

variable "servicebus_namespace_ids" {
  type        = map(string)
  description = "Service Bus namespaces to watch for dead letters."
  default     = {}
}

variable "log_sources" {
  type        = map(string)
  description = "Resource ids whose logs go to the workspace."
}

variable "monthly_budget_usd" {
  type        = number
  description = "Monthly budget alert, or null for none."
  default     = null

  validation {
    condition     = var.monthly_budget_usd == null || var.monthly_budget_usd > 0
    error_message = "The monthly budget must be more than zero."
  }
}

variable "budget_start_date" {
  type        = string
  description = "First day of the month the budget starts, as YYYY-MM-01T00:00:00Z."
  default     = null
}

variable "location" {
  type        = string
  description = "Azure region."
}

variable "suffix" {
  type        = string
  description = "Suffix for globally unique names."
}

variable "gateway_ids" {
  type        = map(string)
  description = "Application gateways to watch."
  default     = {}
}

variable "database_ids" {
  type = map(object({
    id        = string
    namespace = string
  }))
  description = "Databases to watch for CPU and storage."
  default     = {}
}

variable "networks" {
  type        = map(string)
  description = "Virtual networks whose flows are logged."
  default     = {}
}

variable "scale_set_ids" {
  type        = map(string)
  description = "Virtual machine scale sets to watch for CPU."
  default     = {}
}

variable "vm_ids" {
  type        = map(string)
  description = "Single virtual machines to watch for CPU."
  default     = {}
}
