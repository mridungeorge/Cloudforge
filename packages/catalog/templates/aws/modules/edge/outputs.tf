output "target_group_arns" {
  description = "Target group ARNs by load balancer node id."
  value       = { for k, v in aws_lb_target_group.this : k => v.arn }
}

output "load_balancer_arn_suffixes" {
  description = "Load balancer ARN suffixes, for alarms."
  value       = { for k, v in aws_lb.this : k => v.arn_suffix }
}

output "load_balancer_dns_names" {
  description = "Load balancer DNS names by node id."
  value       = { for k, v in aws_lb.this : k => v.dns_name }
}

output "api_endpoints" {
  description = "HTTP API endpoints by node id."
  value       = { for k, v in aws_apigatewayv2_api.this : k => v.api_endpoint }
}

output "cdn_domain_names" {
  description = "CloudFront domain names by node id."
  value       = { for k, v in aws_cloudfront_distribution.this : k => v.domain_name }
}

output "site_bucket_ids" {
  description = "Site bucket names by node id."
  value       = { for k, v in aws_s3_bucket.site : k => v.id }
}
