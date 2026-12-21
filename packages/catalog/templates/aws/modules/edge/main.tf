data "aws_cloudfront_origin_request_policy" "all_viewer" {
  name = "Managed-AllViewer"
}

data "aws_cloudfront_origin_request_policy" "except_host" {
  name = "Managed-AllViewerExceptHostHeader"
}

data "aws_cloudfront_response_headers_policy" "security" {
  name = "Managed-SecurityHeadersPolicy"
}

# Application load balancers ----------------------------------------------------------------------

resource "aws_lb" "this" {
  # Public only when the design draws internet, DNS, WAF or CDN traffic to this node.
  #checkov:skip=CKV2_AWS_76:The web ACLs below carry AWSManagedRulesKnownBadInputsRuleSet.
  #checkov:skip=CKV2_AWS_28:A WAF is attached when the design has a WAF node; a review rule reports its absence.
  #checkov:skip=CKV2_AWS_20:The HTTP listener below redirects to HTTPS.
  for_each = var.load_balancers

  name               = substr(replace("${var.name}-${each.key}", "_", "-"), 0, 32)
  load_balancer_type = "application"
  #trivy:ignore:AWS-0053 Public only when the design draws internet traffic to this node.
  internal        = each.value.internal
  subnets         = each.value.subnet_ids
  security_groups = [each.value.security_group_id]

  drop_invalid_header_fields = true
  enable_deletion_protection = true

  access_logs {
    bucket  = var.log_bucket_id
    prefix  = "alb-${each.key}"
    enabled = true
  }

  tags = { node = each.key }
}

resource "aws_lb_target_group" "this" {
  #checkov:skip=CKV_AWS_378:The protocol follows the design edge into the target.
  for_each = var.load_balancers

  name_prefix = "tg-"
  vpc_id      = var.vpc_id
  port        = each.value.target_port
  protocol    = each.value.target_protocol
  target_type = each.value.target_type

  health_check {
    path     = each.value.health_check_path
    protocol = each.value.target_protocol
    matcher  = "200-399"
  }

  tags = { node = each.key }

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_lb_listener" "https" {
  for_each = var.load_balancers

  load_balancer_arn = aws_lb.this[each.key].arn
  port              = 443
  protocol          = "HTTPS"
  ssl_policy        = "ELBSecurityPolicy-TLS13-1-2-2021-06"
  certificate_arn   = var.certificate_arn

  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.this[each.key].arn
  }
}

resource "aws_lb_listener" "redirect" {
  for_each = var.load_balancers

  load_balancer_arn = aws_lb.this[each.key].arn
  port              = 80
  protocol          = "HTTP"

  default_action {
    type = "redirect"

    redirect {
      port        = "443"
      protocol    = "HTTPS"
      status_code = "HTTP_301"
    }
  }
}

# Web application firewall ------------------------------------------------------------------------

resource "aws_wafv2_web_acl" "regional" {
  for_each = { for k, v in var.wafs : k => v if !v.global }

  name  = "${var.name}-${each.key}"
  scope = "REGIONAL"

  default_action {
    allow {}
  }

  rule {
    name     = "AWSManagedRulesCommonRuleSet"
    priority = 10

    override_action {
      none {}
    }

    statement {
      managed_rule_group_statement {
        name        = "AWSManagedRulesCommonRuleSet"
        vendor_name = "AWS"
      }
    }

    visibility_config {
      cloudwatch_metrics_enabled = true
      metric_name                = "AWSManagedRulesCommonRuleSet"
      sampled_requests_enabled   = true
    }
  }

  rule {
    name     = "AWSManagedRulesKnownBadInputsRuleSet"
    priority = 20

    override_action {
      none {}
    }

    statement {
      managed_rule_group_statement {
        name        = "AWSManagedRulesKnownBadInputsRuleSet"
        vendor_name = "AWS"
      }
    }

    visibility_config {
      cloudwatch_metrics_enabled = true
      metric_name                = "AWSManagedRulesKnownBadInputsRuleSet"
      sampled_requests_enabled   = true
    }
  }

  rule {
    name     = "rate-limit"
    priority = 30

    action {
      block {}
    }

    statement {
      rate_based_statement {
        limit              = each.value.rate_limit
        aggregate_key_type = "IP"
      }
    }

    visibility_config {
      cloudwatch_metrics_enabled = true
      metric_name                = "rate-limit"
      sampled_requests_enabled   = true
    }
  }

  visibility_config {
    cloudwatch_metrics_enabled = true
    metric_name                = "${var.name}-${each.key}"
    sampled_requests_enabled   = true
  }

  tags = { node = each.key }
}

# CloudFront web ACLs must live in us-east-1.
resource "aws_wafv2_web_acl" "global" {
  for_each = { for k, v in var.wafs : k => v if v.global }
  provider = aws.global

  name  = "${var.name}-${each.key}"
  scope = "CLOUDFRONT"

  default_action {
    allow {}
  }

  rule {
    name     = "AWSManagedRulesCommonRuleSet"
    priority = 10

    override_action {
      none {}
    }

    statement {
      managed_rule_group_statement {
        name        = "AWSManagedRulesCommonRuleSet"
        vendor_name = "AWS"
      }
    }

    visibility_config {
      cloudwatch_metrics_enabled = true
      metric_name                = "AWSManagedRulesCommonRuleSet"
      sampled_requests_enabled   = true
    }
  }

  rule {
    name     = "AWSManagedRulesKnownBadInputsRuleSet"
    priority = 20

    override_action {
      none {}
    }

    statement {
      managed_rule_group_statement {
        name        = "AWSManagedRulesKnownBadInputsRuleSet"
        vendor_name = "AWS"
      }
    }

    visibility_config {
      cloudwatch_metrics_enabled = true
      metric_name                = "AWSManagedRulesKnownBadInputsRuleSet"
      sampled_requests_enabled   = true
    }
  }

  rule {
    name     = "rate-limit"
    priority = 30

    action {
      block {}
    }

    statement {
      rate_based_statement {
        limit              = each.value.rate_limit
        aggregate_key_type = "IP"
      }
    }

    visibility_config {
      cloudwatch_metrics_enabled = true
      metric_name                = "rate-limit"
      sampled_requests_enabled   = true
    }
  }

  visibility_config {
    cloudwatch_metrics_enabled = true
    metric_name                = "${var.name}-${each.key}"
    sampled_requests_enabled   = true
  }

  tags = { node = each.key }
}

resource "aws_cloudwatch_log_group" "waf" {
  for_each = { for k, v in var.wafs : k => v if !v.global }

  # WAF requires this name prefix.
  name              = "aws-waf-logs-${var.name}-${each.key}"
  retention_in_days = var.log_retention_days
  kms_key_id        = var.kms_key_arn
}

resource "aws_wafv2_web_acl_logging_configuration" "regional" {
  for_each = { for k, v in var.wafs : k => v if !v.global }

  resource_arn            = aws_wafv2_web_acl.regional[each.key].arn
  log_destination_configs = [aws_cloudwatch_log_group.waf[each.key].arn]
}

resource "aws_cloudwatch_log_group" "waf_global" {
  for_each = { for k, v in var.wafs : k => v if v.global }
  provider = aws.global

  #checkov:skip=CKV_AWS_158:The platform key is regional; this us-east-1 group uses the service default.
  name              = "aws-waf-logs-${var.name}-${each.key}"
  retention_in_days = var.log_retention_days
}

resource "aws_wafv2_web_acl_logging_configuration" "global" {
  for_each = { for k, v in var.wafs : k => v if v.global }
  provider = aws.global

  resource_arn            = aws_wafv2_web_acl.global[each.key].arn
  log_destination_configs = [aws_cloudwatch_log_group.waf_global[each.key].arn]
}

resource "aws_wafv2_web_acl_association" "load_balancer" {
  for_each = var.waf_load_balancers

  web_acl_arn  = aws_wafv2_web_acl.regional[each.value.waf].arn
  resource_arn = aws_lb.this[each.value.load_balancer].arn
}

# API gateway (HTTP API) --------------------------------------------------------------------------

resource "aws_apigatewayv2_api" "this" {
  for_each = var.apis

  name          = "${var.name}-${each.key}"
  protocol_type = "HTTP"

  tags = { node = each.key }
}

resource "aws_cloudwatch_log_group" "api" {
  for_each = var.apis

  name_prefix       = "/${var.name}/${each.key}-"
  retention_in_days = var.log_retention_days
  kms_key_id        = var.kms_key_arn
}

resource "aws_apigatewayv2_stage" "this" {
  for_each = var.apis

  api_id      = aws_apigatewayv2_api.this[each.key].id
  name        = "$default"
  auto_deploy = true

  default_route_settings {
    throttling_rate_limit  = each.value.throttle_rps
    throttling_burst_limit = each.value.throttle_burst
  }

  access_log_settings {
    destination_arn = aws_cloudwatch_log_group.api[each.key].arn
    format = jsonencode({
      requestId = "$context.requestId"
      ip        = "$context.identity.sourceIp"
      method    = "$context.httpMethod"
      route     = "$context.routeKey"
      status    = "$context.status"
    })
  }
}

resource "aws_apigatewayv2_integration" "function" {
  for_each = var.api_functions

  api_id                 = aws_apigatewayv2_api.this[each.value.api].id
  integration_type       = "AWS_PROXY"
  integration_uri        = each.value.invoke_arn
  payload_format_version = "2.0"
}

resource "aws_apigatewayv2_route" "function" {
  #checkov:skip=CKV_AWS_309:Authorization follows the design's require_auth setting, which defaults to on.
  for_each = var.api_functions

  api_id             = aws_apigatewayv2_api.this[each.value.api].id
  route_key          = each.value.route_key
  target             = "integrations/${aws_apigatewayv2_integration.function[each.key].id}"
  authorization_type = var.apis[each.value.api].require_auth ? "AWS_IAM" : "NONE"
}

resource "aws_lambda_permission" "api" {
  for_each = var.api_functions

  statement_id  = "AllowHttpApi-${each.value.api}"
  action        = "lambda:InvokeFunction"
  function_name = each.value.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.this[each.value.api].execution_arn}/*/*"
}

# Static sites and CDN ----------------------------------------------------------------------------

resource "aws_s3_bucket" "site" {
  #checkov:skip=CKV_AWS_144:Site content is rebuilt from source; replication adds nothing.
  #checkov:skip=CKV2_AWS_62:No consumer for object events on a site bucket.
  #checkov:skip=CKV_AWS_145:CloudFront reads this public website content with SSE-S3.
  for_each = var.static_sites

  bucket_prefix = substr("${var.name}-${replace(each.key, "_", "-")}-", 0, 37)

  tags = { node = each.key }
}

resource "aws_s3_bucket_public_access_block" "site" {
  for_each = var.static_sites

  bucket                  = aws_s3_bucket.site[each.key].id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_versioning" "site" {
  for_each = var.static_sites

  bucket = aws_s3_bucket.site[each.key].id

  versioning_configuration {
    status = "Enabled"
  }
}

#trivy:ignore:AVD-AWS-0132 Public website content served through CloudFront.
resource "aws_s3_bucket_server_side_encryption_configuration" "site" {
  for_each = var.static_sites

  bucket = aws_s3_bucket.site[each.key].id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_logging" "site" {
  for_each = var.static_sites

  bucket        = aws_s3_bucket.site[each.key].id
  target_bucket = var.log_bucket_id
  target_prefix = "s3/${each.key}/"
}

resource "aws_s3_bucket_lifecycle_configuration" "site" {
  for_each = var.static_sites

  bucket = aws_s3_bucket.site[each.key].id

  rule {
    id     = "tidy"
    status = "Enabled"

    filter {}

    noncurrent_version_expiration {
      noncurrent_days = 30
    }

    abort_incomplete_multipart_upload {
      days_after_initiation = 7
    }
  }
}

resource "aws_cloudfront_origin_access_control" "s3" {
  count = length(var.cdns) > 0 ? 1 : 0

  name                              = "${var.name}-s3"
  origin_access_control_origin_type = "s3"
  signing_behavior                  = "always"
  signing_protocol                  = "sigv4"
}

resource "aws_cloudfront_cache_policy" "this" {
  for_each = var.cdns

  name    = "${var.name}-${each.key}"
  min_ttl = 0
  # A load balancer or API answers per user and the cache key holds no cookie or auth header,
  # so only a response whose own Cache-Control allows it is cached.
  default_ttl = each.value.origin_type == "site" ? each.value.cache_seconds : 0
  max_ttl     = 31536000

  parameters_in_cache_key_and_forwarded_to_origin {
    cookies_config {
      cookie_behavior = "none"
    }
    headers_config {
      header_behavior = "none"
    }
    query_strings_config {
      query_string_behavior = "all"
    }
  }
}

resource "aws_cloudfront_distribution" "this" {
  #checkov:skip=CKV_AWS_310:Origin failover needs a second origin, which this design does not have.
  #checkov:skip=CKV_AWS_374:No geographic restriction was requested.
  #checkov:skip=CKV2_AWS_47:The managed known-bad-inputs rules are attached through the web ACL.
  #checkov:skip=CKV_AWS_68:A WAF is attached when the design has a WAF node; a review rule reports its absence.
  for_each = var.cdns

  enabled             = true
  comment             = "${var.name} ${each.key}"
  aliases             = [var.domain_name]
  default_root_object = each.value.origin_type == "site" ? "index.html" : null
  web_acl_id          = each.value.waf == null ? null : aws_wafv2_web_acl.global[each.value.waf].arn

  origin {
    origin_id                = "primary"
    domain_name              = each.value.origin_type == "load_balancer" ? aws_lb.this[each.value.origin].dns_name : each.value.origin_type == "site" ? aws_s3_bucket.site[each.value.origin].bucket_regional_domain_name : replace(aws_apigatewayv2_api.this[each.value.origin].api_endpoint, "https://", "")
    origin_access_control_id = each.value.origin_type == "site" ? aws_cloudfront_origin_access_control.s3[0].id : null

    dynamic "custom_origin_config" {
      for_each = contains(["load_balancer", "api"], each.value.origin_type) ? [1] : []
      content {
        http_port              = 80
        https_port             = 443
        origin_protocol_policy = "https-only"
        origin_ssl_protocols   = ["TLSv1.2"]
      }
    }
  }

  default_cache_behavior {
    target_origin_id           = "primary"
    viewer_protocol_policy     = "redirect-to-https"
    allowed_methods            = contains(["load_balancer", "api"], each.value.origin_type) ? ["GET", "HEAD", "OPTIONS", "PUT", "POST", "PATCH", "DELETE"] : ["GET", "HEAD"]
    cached_methods             = ["GET", "HEAD"]
    compress                   = true
    cache_policy_id            = aws_cloudfront_cache_policy.this[each.key].id
    response_headers_policy_id = data.aws_cloudfront_response_headers_policy.security.id
    # Forwarding Host lets CloudFront match the load balancer certificate to the site name.
    origin_request_policy_id = each.value.origin_type == "load_balancer" ? data.aws_cloudfront_origin_request_policy.all_viewer.id : each.value.origin_type == "api" ? data.aws_cloudfront_origin_request_policy.except_host.id : null
  }

  logging_config {
    bucket = var.log_bucket_domain_name
    prefix = "cdn-${each.key}/"
  }

  restrictions {
    geo_restriction {
      restriction_type = "none"
    }
  }

  viewer_certificate {
    acm_certificate_arn      = var.cdn_certificate_arn
    ssl_support_method       = "sni-only"
    minimum_protocol_version = "TLSv1.2_2021"
  }

  tags = { node = each.key }
}

# Let CloudFront read private site buckets.
data "aws_iam_policy_document" "site" {
  for_each = var.static_sites

  statement {
    actions   = ["s3:GetObject"]
    resources = ["${aws_s3_bucket.site[each.key].arn}/*"]
    principals {
      type        = "Service"
      identifiers = ["cloudfront.amazonaws.com"]
    }
    condition {
      test     = "ArnLike"
      variable = "aws:SourceArn"
      values   = ["arn:aws:cloudfront::*:distribution/*"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [var.account_id]
    }
  }

  statement {
    effect    = "Deny"
    actions   = ["s3:*"]
    resources = [aws_s3_bucket.site[each.key].arn, "${aws_s3_bucket.site[each.key].arn}/*"]
    principals {
      type        = "*"
      identifiers = ["*"]
    }
    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }
}

resource "aws_s3_bucket_policy" "site" {
  for_each = var.static_sites

  bucket = aws_s3_bucket.site[each.key].id
  policy = data.aws_iam_policy_document.site[each.key].json
}

# DNS ---------------------------------------------------------------------------------------------

resource "aws_route53_zone" "this" {
  #checkov:skip=CKV2_AWS_38:DNSSEC needs a key in us-east-1 and a registrar step outside Terraform.
  #checkov:skip=CKV2_AWS_39:Query logging needs a us-east-1 log group and resource policy.
  for_each = var.dns_zones

  name = each.value.domain

  tags = { node = each.key }
}

resource "aws_route53_record" "alias" {
  #checkov:skip=CKV2_AWS_23:Alias records point at resources created in this module.
  for_each = var.dns_records

  zone_id = aws_route53_zone.this[each.value.zone].zone_id
  name    = var.dns_zones[each.value.zone].domain
  type    = "A"

  alias {
    name                   = each.value.target_type == "cdn" ? aws_cloudfront_distribution.this[each.value.target].domain_name : aws_lb.this[each.value.target].dns_name
    zone_id                = each.value.target_type == "cdn" ? aws_cloudfront_distribution.this[each.value.target].hosted_zone_id : aws_lb.this[each.value.target].zone_id
    evaluate_target_health = true
  }
}
