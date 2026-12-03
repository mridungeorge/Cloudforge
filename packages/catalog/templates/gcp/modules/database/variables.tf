variable "name" {
  type        = string
  description = "Prefix for resource names."
}

variable "region" {
  type        = string
  description = "Region data is stored in."
}

variable "suffix" {
  type        = string
  description = "Stable suffix for unique names."
}

variable "network_id" {
  type        = string
  description = "Network the servers get private addresses in."
}

variable "protect" {
  type        = bool
  description = "Block deletion of databases."
}

variable "members" {
  type        = map(string)
  description = "IAM member by workload."
}

variable "sql_databases" {
  type = map(object({
    database_version       = string
    tier                   = string
    storage_gb             = number
    multi_zone             = bool
    retained_backups       = number
    point_in_time_recovery = bool
  }))
  description = "SQL databases, by node."
  default     = {}
}

variable "sql_access" {
  type = map(object({
    database = string
    workload = string
  }))
  description = "Which workload may read which database password."
  default     = {}
}

variable "caches" {
  type = map(object({
    memory_gb         = number
    high_availability = bool
  }))
  description = "Redis instances, by node."
  default     = {}
}
