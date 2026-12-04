variable "name" {
  type        = string
  description = "Prefix for resource names."
}

variable "kms_key_arn" {
  type        = string
  description = "Key that encrypts the flow log group."
}

variable "log_retention_days" {
  type        = number
  description = "Days to keep flow logs."

  validation {
    condition     = var.log_retention_days >= 1 && var.log_retention_days <= 3653
    error_message = "Keep logs for 1 to 3653 days, the CloudWatch limit."
  }
}

variable "vpc_cidr" {
  type        = string
  description = "IPv4 range of the VPC."

  validation {
    condition     = can(cidrhost(var.vpc_cidr, 0))
    error_message = "vpc_cidr must be a valid CIDR block."
  }
}

variable "zones" {
  type        = number
  description = "Number of availability zones to use."

  validation {
    condition     = var.zones >= 1 && var.zones <= 3
    error_message = "Use between 1 and 3 zones."
  }
}

variable "subnet_tiers" {
  type = map(object({
    tier  = string
    index = number
  }))
  description = "Subnet tiers by node id. tier is public, private or data."
}

variable "nat" {
  type = object({
    per_zone = bool
  })
  description = "NAT egress for private subnets, or null for none."
  default     = null
}

variable "security_groups" {
  type = map(object({
    description  = string
    https_egress = bool
  }))
  description = "One security group per networked component, by node id."
  default     = {}
}

variable "sg_rules" {
  type = map(object({
    from     = string
    to       = string
    port     = number
    protocol = string
  }))
  description = "Allowed flows between components, taken from the design's edges."
  default     = {}
}

variable "cdn_ingress" {
  type = map(object({
    to   = string
    port = number
  }))
  description = "Ports reachable only from CloudFront."
  default     = {}
}

variable "public_ingress" {
  type = map(object({
    to   = string
    port = number
  }))
  description = "Ports open to the internet, only for public edges."
  default     = {}
}
