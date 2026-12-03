variable "name" {
  type        = string
  description = "Prefix for resource names."
}

variable "region" {
  type        = string
  description = "Region the workloads run in."
}

variable "project_id" {
  type        = string
  description = "Project the workloads run in."
}

variable "suffix" {
  type        = string
  description = "Stable suffix for unique names."
}

variable "service_accounts" {
  type        = map(string)
  description = "Service account email by workload."
}

variable "members" {
  type        = map(string)
  description = "IAM member by workload."
}

variable "functions" {
  type = map(object({
    runtime         = string
    source_files    = map(string)
    memory_mb       = number
    timeout_seconds = number
    public          = bool
    settings        = map(string)
  }))
  description = "Functions, by node."
}

variable "invokers" {
  type = map(object({
    function = string
    caller   = string
  }))
  description = "Which identity may call which function."
}
