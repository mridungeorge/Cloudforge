variable "name" {
  type        = string
  description = "Prefix for resource names."
}

variable "region" {
  type        = string
  description = "Region of the buckets."
}

variable "suffix" {
  type        = string
  description = "Stable suffix for unique names."
}

variable "project_number" {
  type        = string
  description = "Number of the project, part of the load balancer's service account name."
}

variable "static_sites" {
  type = map(object({
    index_document = string
  }))
  description = "Static sites, by node."
}

variable "site_domains" {
  type        = map(string)
  description = "Host name of each static site."
}
