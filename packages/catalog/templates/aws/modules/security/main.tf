data "aws_caller_identity" "current" {}
data "aws_region" "current" {}
data "aws_partition" "current" {}

locals {
  account = data.aws_caller_identity.current.account_id
  root    = "arn:${data.aws_partition.current.partition}:iam::${local.account}:root"
}

data "aws_iam_policy_document" "platform_key" {
  #checkov:skip=CKV_AWS_109:In a key policy "*" means this key only.
  #checkov:skip=CKV_AWS_111:In a key policy "*" means this key only.
  #checkov:skip=CKV_AWS_356:In a key policy "*" means this key only.
  statement {
    sid       = "AccountAdministration"
    actions   = ["kms:*"]
    resources = ["*"]
    principals {
      type        = "AWS"
      identifiers = [local.root]
    }
  }

  statement {
    sid       = "AwsServices"
    actions   = ["kms:Decrypt", "kms:ReEncrypt*", "kms:GenerateDataKey*", "kms:DescribeKey"]
    resources = ["*"]
    principals {
      type        = "Service"
      identifiers = ["cloudwatch.amazonaws.com", "cloudtrail.amazonaws.com", "sns.amazonaws.com", "events.amazonaws.com"]
    }
    # Only on behalf of this account's own resources, so other accounts cannot borrow the key.
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [local.account]
    }
  }

  # CloudWatch Logs is scoped by the encryption context it sends.
  statement {
    sid       = "CloudWatchLogs"
    actions   = ["kms:Encrypt", "kms:Decrypt", "kms:ReEncrypt*", "kms:GenerateDataKey*", "kms:DescribeKey"]
    resources = ["*"]
    principals {
      type        = "Service"
      identifiers = ["logs.${data.aws_region.current.region}.amazonaws.com"]
    }
    condition {
      test     = "ArnLike"
      variable = "kms:EncryptionContext:aws:logs:arn"
      values   = ["arn:${data.aws_partition.current.partition}:logs:${data.aws_region.current.region}:${local.account}:*"]
    }
  }

  # Auto Scaling needs the key to launch instances with encrypted disks.
  dynamic "statement" {
    for_each = var.autoscaling ? [1] : []
    content {
      sid       = "AutoScalingVolumes"
      actions   = ["kms:Encrypt", "kms:Decrypt", "kms:ReEncrypt*", "kms:GenerateDataKey*", "kms:DescribeKey", "kms:CreateGrant"]
      resources = ["*"]
      principals {
        type        = "AWS"
        identifiers = ["arn:${data.aws_partition.current.partition}:iam::${local.account}:role/aws-service-role/autoscaling.amazonaws.com/AWSServiceRoleForAutoScaling"]
      }
    }
  }
}

# Customer-managed key used for encryption at rest across the environment.
resource "aws_kms_key" "platform" {
  description             = "${var.name} platform key"
  enable_key_rotation     = true
  deletion_window_in_days = 30
  policy                  = data.aws_iam_policy_document.platform_key.json
}

resource "aws_kms_alias" "platform" {
  name          = "alias/${var.name}-platform"
  target_key_id = aws_kms_key.platform.key_id
}

resource "aws_kms_key" "this" {
  for_each = var.kms_keys

  description             = "${var.name} ${each.key}"
  enable_key_rotation     = true
  deletion_window_in_days = each.value.deletion_window_days
  policy                  = data.aws_iam_policy_document.platform_key.json
}

# Secret containers only. Values are written outside Terraform so they never reach state.
resource "aws_secretsmanager_secret" "this" {
  #checkov:skip=CKV2_AWS_57:Values are written outside Terraform; rotation needs the application's own rotator.
  for_each = var.secrets

  name_prefix             = "${var.name}-${each.key}-"
  kms_key_id              = aws_kms_key.platform.arn
  recovery_window_in_days = each.value.recovery_window_days
}

data "aws_iam_policy_document" "assume" {
  for_each = var.workload_roles

  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = [each.value.service]
    }
  }
}

resource "aws_iam_role" "this" {
  for_each = var.workload_roles

  name_prefix        = substr("${var.name}-${each.key}-", 0, 38)
  assume_role_policy = data.aws_iam_policy_document.assume[each.key].json
}

# One policy per workload, listing exactly the resources its edges point at.
data "aws_iam_policy_document" "workload" {
  for_each = { for k, v in var.workload_roles : k => v if length(v.statements) > 0 }

  dynamic "statement" {
    for_each = each.value.statements
    content {
      actions   = statement.value.actions
      resources = statement.value.resources
    }
  }

  dynamic "statement" {
    for_each = each.value.needs_kms ? [1] : []
    content {
      actions   = ["kms:Decrypt", "kms:GenerateDataKey"]
      resources = [aws_kms_key.platform.arn]
    }
  }
}

resource "aws_iam_role_policy" "this" {
  for_each = data.aws_iam_policy_document.workload

  name_prefix = "workload-"
  role        = aws_iam_role.this[each.key].id
  policy      = each.value.json
}

# Session Manager access, so no instance needs port 22 or an SSH key.
resource "aws_iam_role_policy_attachment" "ssm" {
  for_each = { for k, v in var.workload_roles : k => v if v.service == "ec2.amazonaws.com" }

  role       = aws_iam_role.this[each.key].name
  policy_arn = "arn:${data.aws_partition.current.partition}:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

resource "aws_iam_instance_profile" "this" {
  for_each = { for k, v in var.workload_roles : k => v if v.service == "ec2.amazonaws.com" }

  name_prefix = substr("${var.name}-${each.key}-", 0, 38)
  role        = aws_iam_role.this[each.key].name
}

# Central log bucket: access logs, load balancer logs and the audit trail.
resource "aws_s3_bucket" "logs" {
  #checkov:skip=CKV_AWS_18:This is the access log destination; logging itself would recurse.
  #checkov:skip=CKV_AWS_144:Cross-region replication is a DR choice made per design, not a default.
  #checkov:skip=CKV2_AWS_62:No consumer for object events on a log bucket.
  #checkov:skip=CKV_AWS_145:Load balancer log delivery supports SSE-S3 only.
  bucket_prefix = substr("${var.name}-logs-", 0, 37)
}

resource "aws_s3_bucket_public_access_block" "logs" {
  bucket = aws_s3_bucket.logs.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "logs" {
  #checkov:skip=CKV2_AWS_65:CDN standard logging delivers objects with an ACL.
  bucket = aws_s3_bucket.logs.id

  rule {
    object_ownership = "BucketOwnerPreferred"
  }
}

resource "aws_s3_bucket_versioning" "logs" {
  bucket = aws_s3_bucket.logs.id

  versioning_configuration {
    status = "Enabled"
  }
}

#trivy:ignore:AVD-AWS-0132 Load balancer log delivery supports SSE-S3 only.
resource "aws_s3_bucket_server_side_encryption_configuration" "logs" {
  bucket = aws_s3_bucket.logs.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "logs" {
  bucket = aws_s3_bucket.logs.id

  rule {
    id     = "expire"
    status = "Enabled"

    filter {}

    expiration {
      days = var.log_retention_days
    }

    noncurrent_version_expiration {
      noncurrent_days = 30
    }

    abort_incomplete_multipart_upload {
      days_after_initiation = 7
    }
  }
}

data "aws_iam_policy_document" "logs" {
  statement {
    sid       = "DenyInsecureTransport"
    effect    = "Deny"
    actions   = ["s3:*"]
    resources = [aws_s3_bucket.logs.arn, "${aws_s3_bucket.logs.arn}/*"]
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

  statement {
    sid       = "LogDelivery"
    actions   = ["s3:PutObject"]
    resources = ["${aws_s3_bucket.logs.arn}/*"]
    principals {
      type = "Service"
      identifiers = [
        "logdelivery.elasticloadbalancing.amazonaws.com",
        "logging.s3.amazonaws.com",
        "cloudtrail.amazonaws.com",
      ]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [local.account]
    }
  }

  statement {
    sid       = "TrailAclCheck"
    actions   = ["s3:GetBucketAcl"]
    resources = [aws_s3_bucket.logs.arn]
    principals {
      type        = "Service"
      identifiers = ["cloudtrail.amazonaws.com"]
    }
  }
}

resource "aws_s3_bucket_policy" "logs" {
  bucket = aws_s3_bucket.logs.id
  policy = data.aws_iam_policy_document.logs.json
}

# Machines may write their own logs to the one group made for them.
data "aws_iam_policy_document" "machine_logs" {
  statement {
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents", "logs:DescribeLogStreams"]
    resources = ["arn:${data.aws_partition.current.partition}:logs:${data.aws_region.current.region}:${local.account}:log-group:/${var.name}/machines:*"]
  }
}

resource "aws_iam_role_policy" "machine_logs" {
  for_each = { for k, v in var.workload_roles : k => v if v.service == "ec2.amazonaws.com" }

  name_prefix = "machine-logs-"
  role        = aws_iam_role.this[each.key].id
  policy      = data.aws_iam_policy_document.machine_logs.json
}
