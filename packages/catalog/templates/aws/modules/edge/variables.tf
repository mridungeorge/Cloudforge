variable "name" {
  type        = string
  description = "Prefix for resource names."
}

variable "account_id" {
  type        = string
  description = "AWS account id, used to scope the site bucket policy."
}

variable "kms_key_arn" {
  type        = string
  description = "Key that encrypts edge log groups."
}

variable "log_retention_days" {
  type        = number
  description = "Days to keep edge logs."

  validation {
    condition     = var.log_retention_days >= 1 && var.log_retention_days <= 3653
    error_message = "Keep logs for 1 to 3653 days, the CloudWatch limit."
  }
}

variable "log_bucket_id" {
  type        = string
  description = "Bucket for access logs."
}

variable "log_bucket_domain_name" {
  type        = string
  description = "Domain name of the log bucket, for CDN logging."
}

variable "vpc_id" {
  type        = string
  description = "VPC for target groups, or null when there is no load balancer."
  default     = null
}

variable "certificate_arn" {
  type        = string
  description = "ACM certificate for HTTPS listeners, in the deployment region."
  default     = null
}

variable "cdn_certificate_arn" {
  type        = string
  description = "ACM certificate for CloudFront, in us-east-1."
  default     = null
}

variable "domain_name" {
  type        = string
  description = "Host name served by the CDN; must match its certificate."
  default     = null
}

variable "load_balancers" {
  type = map(object({
    internal          = bool
    subnet_ids        = list(string)
    security_group_id = string
    health_check_path = string
    target_port       = number
    target_protocol   = string
    target_type       = string
  }))
  description = "Application load balancers by node id."
  default     = {}
}

variable "wafs" {
  type = map(object({
    rate_limit = number
    global     = bool
  }))
  description = "Web ACLs by node id. global is true when the WAF protects a CDN."
  default     = {}
}

variable "waf_load_balancers" {
  type = map(object({
    waf           = string
    load_balancer = string
  }))
  description = "Which web ACL protects which load balancer."
  default     = {}
}

variable "apis" {
  type = map(object({
    throttle_rps   = number
    throttle_burst = number
    require_auth   = bool
  }))
  description = "HTTP APIs by node id."
  default     = {}
}

variable "api_functions" {
  type = map(object({
    api           = string
    route_key     = string
    invoke_arn    = string
    function_name = string
  }))
  description = "Functions behind each API, from the design's edges."
  default     = {}
}

variable "static_sites" {
  type        = map(object({}))
  description = "Static site buckets by node id."
  default     = {}
}

variable "cdns" {
  type = map(object({
    cache_seconds = number
    origin_type   = string
    origin        = string
    waf           = string
  }))
  description = "CloudFront distributions by node id."
  default     = {}
}

variable "dns_zones" {
  type = map(object({
    domain = string
  }))
  description = "Public hosted zones by node id."
  default     = {}
}

variable "dns_records" {
  type = map(object({
    zone        = string
    target      = string
    target_type = string
  }))
  description = "Alias records from a zone to a CDN or load balancer."
  default     = {}
}
