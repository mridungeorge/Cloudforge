data "aws_partition" "current" {}

resource "aws_s3_bucket" "this" {
  #checkov:skip=CKV_AWS_21:Versioning is set per bucket from the design (aws_s3_bucket_versioning).
  #checkov:skip=CKV_AWS_144:Cross-region replication is a DR choice made per design, not a default.
  #checkov:skip=CKV2_AWS_62:Event notifications are added only when the design connects a consumer.
  for_each = var.buckets

  bucket_prefix = substr("${var.name}-${replace(each.key, "_", "-")}-", 0, 37)

  tags = { node = each.key }
  # stateful
}

resource "aws_s3_bucket_public_access_block" "this" {
  for_each = var.buckets

  bucket                  = aws_s3_bucket.this[each.key].id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_versioning" "this" {
  for_each = var.buckets

  bucket = aws_s3_bucket.this[each.key].id

  versioning_configuration {
    status = each.value.versioning ? "Enabled" : "Suspended"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "this" {
  for_each = var.buckets

  bucket = aws_s3_bucket.this[each.key].id

  rule {
    bucket_key_enabled = true

    apply_server_side_encryption_by_default {
      sse_algorithm     = "aws:kms"
      kms_master_key_id = var.kms_key_arn
    }
  }
}

resource "aws_s3_bucket_logging" "this" {
  for_each = var.buckets

  bucket        = aws_s3_bucket.this[each.key].id
  target_bucket = var.log_bucket_id
  target_prefix = "s3/${each.key}/"
}

resource "aws_s3_bucket_lifecycle_configuration" "this" {
  for_each = var.buckets

  bucket = aws_s3_bucket.this[each.key].id

  rule {
    id     = "tidy"
    status = "Enabled"

    filter {}

    noncurrent_version_expiration {
      noncurrent_days = each.value.noncurrent_expiry_days
    }

    abort_incomplete_multipart_upload {
      days_after_initiation = 7
    }
  }
}

data "aws_iam_policy_document" "tls_only" {
  for_each = var.buckets

  statement {
    effect    = "Deny"
    actions   = ["s3:*"]
    resources = [aws_s3_bucket.this[each.key].arn, "${aws_s3_bucket.this[each.key].arn}/*"]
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

resource "aws_s3_bucket_policy" "this" {
  for_each = var.buckets

  bucket = aws_s3_bucket.this[each.key].id
  policy = data.aws_iam_policy_document.tls_only[each.key].json
}

resource "aws_db_subnet_group" "this" {
  for_each = var.sql_databases

  name_prefix = lower("${var.name}-${replace(each.key, "_", "-")}-")
  subnet_ids  = each.value.subnet_ids
}

resource "aws_db_parameter_group" "this" {
  for_each = var.sql_databases

  name_prefix = lower("${var.name}-${replace(each.key, "_", "-")}-")
  family      = each.value.parameter_family

  # Refuse unencrypted connections.
  parameter {
    name         = each.value.engine == "postgres" ? "rds.force_ssl" : "require_secure_transport"
    value        = "1"
    apply_method = "pending-reboot"
  }

  dynamic "parameter" {
    for_each = each.value.engine == "postgres" ? { log_statement = "ddl", log_min_duration_statement = "1000" } : {}
    content {
      name  = parameter.key
      value = parameter.value
    }
  }

  lifecycle {
    create_before_destroy = true
  }
}

data "aws_iam_policy_document" "monitoring_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["monitoring.rds.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "monitoring" {
  count = length(var.sql_databases) > 0 ? 1 : 0

  name_prefix        = substr("${var.name}-rdsmon-", 0, 38)
  assume_role_policy = data.aws_iam_policy_document.monitoring_assume.json
}

resource "aws_iam_role_policy_attachment" "monitoring" {
  count = length(var.sql_databases) > 0 ? 1 : 0

  role       = aws_iam_role.monitoring[0].name
  policy_arn = "arn:${data.aws_partition.current.partition}:iam::aws:policy/service-role/AmazonRDSEnhancedMonitoringRole"
}

resource "aws_db_instance" "this" {
  #checkov:skip=CKV_AWS_133:Backup retention comes from the design; the catalog sets its minimum.
  #checkov:skip=CKV_AWS_157:Multi-AZ follows the design; a review rule reports single-zone databases.
  #checkov:skip=CKV_AWS_354:Performance Insights uses the platform key set below.
  for_each = var.sql_databases

  identifier_prefix = lower("${var.name}-${replace(each.key, "_", "-")}-")
  engine            = each.value.engine
  engine_version    = each.value.engine_version
  instance_class    = each.value.instance_class
  allocated_storage = each.value.storage_gb
  storage_type      = "gp3"
  storage_encrypted = true
  kms_key_id        = var.kms_key_arn

  username = "dbadmin"
  # RDS creates and rotates the password in Secrets Manager; it never enters Terraform state.
  manage_master_user_password         = true
  master_user_secret_kms_key_id       = var.kms_key_arn
  iam_database_authentication_enabled = true

  db_subnet_group_name   = aws_db_subnet_group.this[each.key].name
  parameter_group_name   = aws_db_parameter_group.this[each.key].name
  vpc_security_group_ids = [each.value.security_group_id]
  publicly_accessible    = false
  multi_az               = each.value.multi_zone

  backup_retention_period    = each.value.backup_retention_days
  copy_tags_to_snapshot      = true
  delete_automated_backups   = false
  deletion_protection        = true
  skip_final_snapshot        = false
  final_snapshot_identifier  = lower("${var.name}-${replace(each.key, "_", "-")}-final")
  auto_minor_version_upgrade = true

  monitoring_interval             = 60
  monitoring_role_arn             = aws_iam_role.monitoring[0].arn
  performance_insights_enabled    = true
  performance_insights_kms_key_id = var.kms_key_arn
  enabled_cloudwatch_logs_exports = each.value.engine == "postgres" ? ["postgresql", "upgrade"] : ["error", "general", "slowquery", "audit"]

  tags = { node = each.key }
  # stateful
}

resource "aws_dynamodb_table" "this" {
  #checkov:skip=CKV_AWS_28:Point-in-time recovery follows the design and defaults to on.
  for_each = var.tables

  name         = "${var.name}-${each.key}"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = each.value.partition_key

  deletion_protection_enabled = true

  attribute {
    name = each.value.partition_key
    type = "S"
  }

  point_in_time_recovery {
    enabled = each.value.point_in_time_recovery
  }

  server_side_encryption {
    enabled     = true
    kms_key_arn = var.kms_key_arn
  }

  tags = { node = each.key }
  # stateful
}

resource "aws_elasticache_subnet_group" "this" {
  for_each = var.caches

  name       = lower("${var.name}-${replace(each.key, "_", "-")}")
  subnet_ids = each.value.subnet_ids
}

resource "random_password" "cache" {
  for_each = var.caches

  length  = 48
  special = false
}

resource "aws_secretsmanager_secret" "cache" {
  #checkov:skip=CKV2_AWS_57:Rotating a cache auth token needs an application-aware rotation function.
  for_each = var.caches

  name_prefix = "${var.name}-${each.key}-auth-"
  kms_key_id  = var.kms_key_arn
}

resource "aws_secretsmanager_secret_version" "cache" {
  for_each = var.caches

  secret_id     = aws_secretsmanager_secret.cache[each.key].id
  secret_string = random_password.cache[each.key].result
}

resource "aws_elasticache_replication_group" "this" {
  #checkov:skip=CKV2_AWS_50:Failover follows the design's multi_zone setting.
  for_each = var.caches

  replication_group_id = substr(lower("${var.name}-${replace(each.key, "_", "-")}"), 0, 40)
  description          = "${var.name} ${each.key}"
  engine               = "valkey"
  node_type            = each.value.node_type
  port                 = 6379

  num_cache_clusters         = each.value.multi_zone ? 2 : 1
  automatic_failover_enabled = each.value.multi_zone
  multi_az_enabled           = each.value.multi_zone

  subnet_group_name  = aws_elasticache_subnet_group.this[each.key].name
  security_group_ids = [each.value.security_group_id]

  at_rest_encryption_enabled = true
  kms_key_id                 = var.kms_key_arn
  transit_encryption_enabled = true
  auth_token                 = random_password.cache[each.key].result

  snapshot_retention_limit   = 7
  auto_minor_version_upgrade = true

  tags = { node = each.key }
}

resource "aws_sqs_queue" "dead_letter" {
  for_each = var.queues

  name                      = "${var.name}-${each.key}-dlq"
  message_retention_seconds = 1209600
  kms_master_key_id         = var.kms_key_arn

  tags = { node = each.key }
}

resource "aws_sqs_queue" "this" {
  for_each = var.queues

  name                       = "${var.name}-${each.key}"
  visibility_timeout_seconds = each.value.visibility_timeout_seconds
  kms_master_key_id          = var.kms_key_arn

  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.dead_letter[each.key].arn
    maxReceiveCount     = each.value.max_receive_count
  })

  tags = { node = each.key }
}

resource "aws_sns_topic" "this" {
  for_each = var.topics

  name              = "${var.name}-${each.key}"
  kms_master_key_id = var.kms_key_arn

  tags = { node = each.key }
}

resource "aws_sns_topic_subscription" "queue" {
  for_each = var.subscriptions

  topic_arn = aws_sns_topic.this[each.value.topic].arn
  protocol  = "sqs"
  endpoint  = aws_sqs_queue.this[each.value.queue].arn
}

data "aws_iam_policy_document" "queue_from_topic" {
  for_each = var.subscriptions

  statement {
    actions   = ["sqs:SendMessage"]
    resources = [aws_sqs_queue.this[each.value.queue].arn]
    principals {
      type        = "Service"
      identifiers = ["sns.amazonaws.com"]
    }
    condition {
      test     = "ArnEquals"
      variable = "aws:SourceArn"
      values   = [aws_sns_topic.this[each.value.topic].arn]
    }
  }
}

resource "aws_sqs_queue_policy" "from_topic" {
  for_each = var.subscriptions

  queue_url = aws_sqs_queue.this[each.value.queue].id
  policy    = data.aws_iam_policy_document.queue_from_topic[each.key].json
}

resource "aws_backup_vault" "this" {
  for_each = var.backup_policies

  name        = "${var.name}-${each.key}"
  kms_key_arn = var.kms_key_arn

  tags = { node = each.key }
}

resource "aws_backup_plan" "this" {
  for_each = var.backup_policies

  name = "${var.name}-${each.key}"

  rule {
    rule_name         = each.value.frequency
    target_vault_name = aws_backup_vault.this[each.key].name
    schedule          = each.value.frequency == "hourly" ? "cron(0 * * * ? *)" : "cron(0 14 * * ? *)"

    lifecycle {
      delete_after = each.value.retention_days
    }
  }
}

data "aws_iam_policy_document" "backup_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["backup.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "backup" {
  for_each = var.backup_policies

  name_prefix        = substr("${var.name}-backup-", 0, 38)
  assume_role_policy = data.aws_iam_policy_document.backup_assume.json
}

resource "aws_iam_role_policy_attachment" "backup" {
  for_each = var.backup_policies

  role       = aws_iam_role.backup[each.key].name
  policy_arn = "arn:${data.aws_partition.current.partition}:iam::aws:policy/service-role/AWSBackupServiceRolePolicyForBackup"
}

# Everything this module creates that the design says the policy protects.
resource "aws_backup_selection" "this" {
  for_each = var.backup_policies

  name         = each.key
  plan_id      = aws_backup_plan.this[each.key].id
  iam_role_arn = aws_iam_role.backup[each.key].arn

  resources = concat(
    [for k in each.value.targets : aws_db_instance.this[k].arn if contains(keys(var.sql_databases), k)],
    [for k in each.value.targets : aws_dynamodb_table.this[k].arn if contains(keys(var.tables), k)],
    [for k in each.value.targets : aws_s3_bucket.this[k].arn if contains(keys(var.buckets), k)],
    each.value.extra_arns,
  )
}
