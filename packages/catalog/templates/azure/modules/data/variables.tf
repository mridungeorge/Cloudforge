variable "name" {
  type        = string
  description = "Prefix for resource names."
}

variable "location" {
  type        = string
  description = "Azure region."
}

variable "resource_group_name" {
  type        = string
  description = "Resource group to create in."
}

variable "suffix" {
  type        = string
  description = "Suffix for globally unique names."
}

variable "tags" {
  type        = map(string)
  description = "Tags applied to every resource."
}

variable "zone_redundant" {
  type        = bool
  description = "Spread replicas across availability zones."
}

variable "tables" {
  type = map(object({
    partition_key          = string
    continuous_backup_tier = string
  }))
  description = "Document containers by node id. A null tier means periodic backup."
}

variable "table_access" {
  type = map(object({
    table        = string
    principal_id = string
  }))
  description = "Which identities may read and write which tables."
}

variable "queues" {
  type = map(object({
    lock_seconds      = number
    max_receive_count = number
  }))
  description = "Queues by node id."
}
