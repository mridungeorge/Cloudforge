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

variable "topics" {
  type        = map(object({}))
  description = "Topics by node id."
  default     = {}
}

variable "subscriptions" {
  type = map(object({
    topic = string
    queue = string
  }))
  description = "Which queues receive which topics."
  default     = {}
}

variable "sql_databases" {
  type = map(object({
    engine                = string
    sku_name              = string
    storage_gb            = number
    multi_zone            = bool
    backup_retention_days = number
    subnet_id             = string
  }))
  description = "Relational databases by node id."
  default     = {}
}

variable "vnet_id" {
  type        = string
  description = "Virtual network the private DNS zones are linked to."
  default     = null
}

variable "tenant_id" {
  type        = string
  description = "Entra tenant of the deployment."
}

variable "deployer_object_id" {
  type        = string
  description = "Object id of whoever runs Terraform, so it can write database passwords."
}
