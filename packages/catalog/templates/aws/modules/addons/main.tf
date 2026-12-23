# Container images -------------------------------------------------------------------------------

resource "aws_ecr_repository" "this" {
  for_each = var.registries

  name                 = "${var.name}-${replace(each.key, "_", "-")}"
  image_tag_mutability = "IMMUTABLE"
  tags                 = { node = each.key }

  encryption_configuration {
    encryption_type = "KMS"
    kms_key         = var.kms_key_arn
  }

  image_scanning_configuration {
    scan_on_push = true
  }
}

resource "aws_ecr_lifecycle_policy" "this" {
  for_each = var.registries

  repository = aws_ecr_repository.this[each.key].name
  policy = jsonencode({
    rules = [{
      rulePriority = 1
      description  = "Keep the newest images"
      selection    = { tagStatus = "any", countType = "imageCountMoreThan", countNumber = each.value.keep_images }
      action       = { type = "expire" }
    }]
  })
}

# Event streams ----------------------------------------------------------------------------------

resource "aws_kinesis_stream" "this" {
  for_each = var.event_streams

  name             = "${var.name}-${replace(each.key, "_", "-")}"
  shard_count      = each.value.capacity_units
  retention_period = each.value.retention_hours
  encryption_type  = "KMS"
  kms_key_id       = var.kms_key_arn
  tags             = { node = each.key }

  stream_mode_details {
    stream_mode = "PROVISIONED"
  }
}

# User sign-in -----------------------------------------------------------------------------------

resource "aws_cognito_user_pool" "this" {
  for_each = var.user_directories

  name                     = "${var.name}-${replace(each.key, "_", "-")}"
  user_pool_tier           = "ESSENTIALS"
  deletion_protection      = var.protect ? "ACTIVE" : "INACTIVE"
  username_attributes      = ["email"]
  auto_verified_attributes = ["email"]
  mfa_configuration        = each.value.mfa == "required" ? "ON" : "OPTIONAL"
  tags                     = { node = each.key }

  software_token_mfa_configuration {
    enabled = true
  }

  admin_create_user_config {
    allow_admin_create_user_only = !each.value.self_sign_up
  }

  password_policy {
    minimum_length                   = each.value.min_password_length
    require_lowercase                = true
    require_numbers                  = true
    require_symbols                  = true
    require_uppercase                = true
    temporary_password_validity_days = 3
  }

  account_recovery_setting {
    recovery_mechanism {
      name     = "verified_email"
      priority = 1
    }
  }
}

# For a browser or phone app: no client secret, and an unknown address looks like a wrong password.
resource "aws_cognito_user_pool_client" "app" {
  for_each = var.user_directories

  name                          = "app"
  user_pool_id                  = aws_cognito_user_pool.this[each.key].id
  generate_secret               = false
  prevent_user_existence_errors = "ENABLED"
  enable_token_revocation       = true
  explicit_auth_flows           = ["ALLOW_USER_SRP_AUTH", "ALLOW_REFRESH_TOKEN_AUTH"]
}

# Access: one policy for each connection ---------------------------------------------------------

locals {
  # Bedrock serves a model through an inference profile that covers several regions.
  profiles = {
    for k, v in var.ai_models : k => join(":", [
      "arn", data.aws_partition.current.partition, "bedrock", data.aws_region.current.region,
      data.aws_caller_identity.current.account_id, "inference-profile/${v.profile_id}",
    ])
  }
  pull = [
    "ecr:BatchCheckLayerAvailability",
    "ecr:BatchGetImage",
    "ecr:GetDownloadUrlForLayer",
  ]
  write = ["kinesis:DescribeStreamSummary", "kinesis:PutRecord", "kinesis:PutRecords"]
  read = [
    "kinesis:DescribeStreamSummary",
    "kinesis:GetRecords",
    "kinesis:GetShardIterator",
    "kinesis:ListShards",
  ]
  query = [
    "redshift-data:BatchExecuteStatement",
    "redshift-data:ExecuteStatement",
    "redshift-serverless:GetCredentials",
  ]
  actions = {
    pull    = local.pull
    write   = local.write
    read    = local.read
    query   = local.query
    files   = ["elasticfilesystem:ClientMount", "elasticfilesystem:ClientWrite"]
    start   = ["states:StartExecution"]
    publish = ["events:PutEvents"]
    invoke  = ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"]
    search  = ["es:ESHttpDelete", "es:ESHttpGet", "es:ESHttpHead", "es:ESHttpPost", "es:ESHttpPut"]
  }
  arns = merge(
    { for k, v in aws_ecr_repository.this : k => v.arn },
    { for k, v in aws_kinesis_stream.this : k => v.arn },
    { for k, v in aws_opensearch_domain.this : k => "${v.arn}/*" },
    { for k, v in aws_redshiftserverless_workgroup.this : k => v.arn },
    { for k, v in aws_efs_file_system.this : k => v.arn },
    { for k, v in aws_sfn_state_machine.this : k => v.arn },
    { for k, v in aws_cloudwatch_event_bus.this : k => v.arn },
    local.profiles,
  )
}

resource "aws_iam_role_policy" "access" {
  for_each = var.grants

  name = "addon-${replace(each.key, ".", "-")}"
  role = reverse(split("/", var.role_arns[each.value.workload]))[0]
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = concat(
      [
        {
          Effect   = "Allow"
          Action   = local.actions[each.value.access]
          Resource = local.arns[each.value.target]
        },
        {
          Effect   = "Allow"
          Action   = each.value.access == "write" ? ["kms:Decrypt", "kms:GenerateDataKey"] : ["kms:Decrypt"]
          Resource = var.kms_key_arn
        },
      ],
      # Signing in to the registry has no resource to name.
      each.value.access == "pull" ? [{
        Effect   = "Allow"
        Action   = ["ecr:GetAuthorizationToken"]
        Resource = "*"
      }] : [],
      # The model itself, in the profile's regions, and only through that profile.
      each.value.access == "invoke" ? [{
        Effect    = "Allow"
        Action    = local.actions["invoke"]
        Resource  = "arn:${data.aws_partition.current.partition}:bedrock:*::foundation-model/${var.ai_models[each.value.target].model_id}"
        Condition = { StringEquals = { "bedrock:InferenceProfileArn" = local.profiles[each.value.target] } }
      }] : [],
      # A caller can read the results of its own statements only.
      each.value.access == "query" ? [{
        Effect    = "Allow"
        Action    = ["redshift-data:DescribeStatement", "redshift-data:GetStatementResult"]
        Resource  = "*"
        Condition = { StringEquals = { "redshift-data:statement-owner-iam-userid" = "$${aws:userid}" } }
      }] : [],
    )
  })
}

# Search: a domain inside the network, reached only by the workloads that call it -------------------

resource "aws_security_group" "search" {
  count = length(var.search_indexes) > 0 ? 1 : 0

  name_prefix = "${var.name}-search-"
  description = "Search domains"
  vpc_id      = var.vpc_id

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_vpc_security_group_ingress_rule" "search" {
  for_each = { for k, g in var.grants : k => g if g.access == "search" }

  security_group_id            = aws_security_group.search[0].id
  referenced_security_group_id = var.security_group_ids[each.value.workload]
  description                  = "HTTPS from ${each.value.workload}"
  ip_protocol                  = "tcp"
  from_port                    = 443
  to_port                      = 443
}

resource "aws_cloudwatch_log_group" "search" {
  for_each = var.search_indexes

  name              = "/${var.name}/search/${each.key}"
  retention_in_days = 365
  kms_key_id        = var.kms_key_arn
}

data "aws_iam_policy_document" "search_logs" {
  count = length(var.search_indexes) > 0 ? 1 : 0

  statement {
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = [for g in aws_cloudwatch_log_group.search : "${g.arn}:*"]

    principals {
      type        = "Service"
      identifiers = ["es.amazonaws.com"]
    }
  }
}

resource "aws_cloudwatch_log_resource_policy" "search" {
  count = length(var.search_indexes) > 0 ? 1 : 0

  policy_name     = "${var.name}-search"
  policy_document = data.aws_iam_policy_document.search_logs[0].json
}

resource "aws_opensearch_domain" "this" {
  #checkov:skip=CKV_AWS_318:Dedicated master nodes would triple the smallest domain; add them past ten nodes.
  #checkov:skip=CKV2_AWS_59:Dedicated master nodes would triple the smallest domain; add them past ten nodes.
  for_each = var.search_indexes

  domain_name    = trimsuffix(substr("${var.name}-${replace(each.key, "_", "-")}", 0, 28), "-")
  engine_version = "OpenSearch_2.19"
  tags           = { node = each.key }

  cluster_config {
    instance_type          = "${each.value.aws_type}.search"
    instance_count         = each.value.copies
    zone_awareness_enabled = each.value.copies > 1

    dynamic "zone_awareness_config" {
      for_each = each.value.copies > 1 ? [1] : []

      content {
        availability_zone_count = min(each.value.copies, length(var.subnet_ids))
      }
    }
  }

  ebs_options {
    ebs_enabled = true
    volume_type = "gp3"
    volume_size = each.value.storage_gb
  }

  vpc_options {
    subnet_ids         = slice(var.subnet_ids, 0, min(each.value.copies, length(var.subnet_ids)))
    security_group_ids = [aws_security_group.search[0].id]
  }

  encrypt_at_rest {
    enabled    = true
    kms_key_id = var.kms_key_arn
  }

  node_to_node_encryption {
    enabled = true
  }

  domain_endpoint_options {
    enforce_https       = true
    tls_security_policy = "Policy-Min-TLS-1-2-PFS-2023-10"
  }

  # Sign requests with the workload's role: there is no user name or password.
  advanced_security_options {
    enabled                        = true
    anonymous_auth_enabled         = false
    internal_user_database_enabled = false

    master_user_options {
      master_user_arn = var.role_arns[local.search_admin[each.key]]
    }
  }

  log_publishing_options {
    enabled                  = true
    log_type                 = "AUDIT_LOGS"
    cloudwatch_log_group_arn = aws_cloudwatch_log_group.search[each.key].arn
  }

  log_publishing_options {
    log_type                 = "ES_APPLICATION_LOGS"
    cloudwatch_log_group_arn = aws_cloudwatch_log_group.search[each.key].arn
  }

  auto_tune_options {
    desired_state = startswith(each.value.aws_type, "t3") ? "DISABLED" : "ENABLED"
  }

  depends_on = [aws_cloudwatch_log_resource_policy.search]
}

locals {
  # The first workload that calls a domain sets up its index and roles.
  search_admin = {
    for id in keys(var.search_indexes) :
    id => [for g in values(var.grants) : g.workload if g.target == id][0]
  }
}

# Data warehouse: queried over HTTPS through the Redshift Data API, so no port is opened -------------

resource "aws_security_group" "warehouse" {
  count = length(var.data_warehouses) > 0 ? 1 : 0

  name_prefix = "${var.name}-warehouse-"
  description = "Data warehouses: nothing connects directly"
  vpc_id      = var.vpc_id

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_redshiftserverless_namespace" "this" {
  for_each = var.data_warehouses

  namespace_name        = "${var.name}-${replace(each.key, "_", "-")}"
  db_name               = "warehouse"
  manage_admin_password = true
  kms_key_id            = var.kms_key_arn
  log_exports           = ["userlog", "connectionlog", "useractivitylog"]
  tags                  = { node = each.key }
}

resource "aws_redshiftserverless_workgroup" "this" {
  for_each = var.data_warehouses

  workgroup_name      = "${var.name}-${replace(each.key, "_", "-")}"
  namespace_name      = aws_redshiftserverless_namespace.this[each.key].namespace_name
  base_capacity       = each.value.aws_rpu
  max_capacity        = each.value.aws_rpu * 2
  publicly_accessible = false
  subnet_ids          = var.subnet_ids
  security_group_ids  = [aws_security_group.warehouse[0].id]
  tags                = { node = each.key }

  config_parameter {
    parameter_key   = "require_ssl"
    parameter_value = "true"
  }
}

# VPN to an office: one gateway for the network, one connection for each office ---------------------

resource "aws_vpn_gateway" "this" {
  count = length(var.vpns) > 0 ? 1 : 0

  vpc_id = var.vpc_id
  tags   = { Name = "${var.name}-vpn" }
}

resource "aws_customer_gateway" "this" {
  for_each = var.vpns

  bgp_asn    = 65000
  ip_address = each.value.peer_ip
  type       = "ipsec.1"
  tags       = { Name = "${var.name}-${each.key}", node = each.key }
}

resource "aws_vpn_connection" "this" {
  for_each = var.vpns

  vpn_gateway_id      = aws_vpn_gateway.this[0].id
  customer_gateway_id = aws_customer_gateway.this[each.key].id
  type                = "ipsec.1"
  static_routes_only  = true
  tags                = { Name = "${var.name}-${each.key}", node = each.key }
}

resource "aws_vpn_connection_route" "this" {
  for_each = var.vpns

  vpn_connection_id      = aws_vpn_connection.this[each.key].id
  destination_cidr_block = each.value.remote_cidr
}

resource "aws_vpn_gateway_route_propagation" "this" {
  for_each = var.route_table_ids

  vpn_gateway_id = aws_vpn_gateway.this[0].id
  route_table_id = each.value
}

resource "aws_vpc_security_group_ingress_rule" "office" {
  for_each = var.office_flows

  security_group_id = var.security_group_ids[each.value.target]
  cidr_ipv4         = var.vpns[each.value.vpn].remote_cidr
  description       = "From the office over ${each.value.vpn}"
  ip_protocol       = "tcp"
  from_port         = each.value.port
  to_port           = each.value.port
}

# Shared files --------------------------------------------------------------------------------------

resource "aws_security_group" "files" {
  count = length(var.file_shares) > 0 ? 1 : 0

  name_prefix = "${var.name}-files-"
  description = "Shared folders"
  vpc_id      = var.vpc_id

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_vpc_security_group_ingress_rule" "files" {
  for_each = { for k, g in var.grants : k => g if g.access == "files" }

  security_group_id            = aws_security_group.files[0].id
  referenced_security_group_id = var.security_group_ids[each.value.workload]
  description                  = "NFS from ${each.value.workload}"
  ip_protocol                  = "tcp"
  from_port                    = 2049
  to_port                      = 2049
}

resource "aws_efs_file_system" "this" {
  #checkov:skip=CKV2_AWS_18:Backed up every day by the backup policy below.
  for_each = var.file_shares

  encrypted       = true
  kms_key_id      = var.kms_key_arn
  throughput_mode = "elastic"
  tags            = { Name = "${var.name}-${each.key}", node = each.key }
}

resource "aws_efs_backup_policy" "this" {
  for_each = var.file_shares

  file_system_id = aws_efs_file_system.this[each.key].id

  backup_policy {
    status = "ENABLED"
  }
}

resource "aws_efs_mount_target" "this" {
  for_each = {
    for p in setproduct(keys(var.file_shares), range(length(var.subnet_ids))) :
    "${p[0]}.${p[1]}" => { share = p[0], subnet = p[1] }
  }

  file_system_id  = aws_efs_file_system.this[each.value.share].id
  subnet_id       = var.subnet_ids[each.value.subnet]
  security_groups = [aws_security_group.files[0].id]
}

# Only connected workloads, signed in with their role, over TLS.
resource "aws_efs_file_system_policy" "this" {
  for_each = { for id in keys(var.file_shares) : id => id if contains([for g in values(var.grants) : g.target], id) }

  file_system_id = aws_efs_file_system.this[each.key].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { AWS = [for g in values(var.grants) : var.role_arns[g.workload] if g.target == each.key] }
      Action    = ["elasticfilesystem:ClientMount", "elasticfilesystem:ClientWrite"]
      Resource  = aws_efs_file_system.this[each.key].arn
      Condition = { Bool = { "aws:SecureTransport" = "true" } }
    }]
  })
}

# Workflows ------------------------------------------------------------------------------------------

resource "aws_cloudwatch_log_group" "workflow" {
  for_each = var.workflows

  name              = "/aws/vendedlogs/states/${var.name}-${each.key}"
  retention_in_days = 365
  kms_key_id        = var.kms_key_arn
}

resource "aws_iam_role" "workflow" {
  for_each = var.workflows

  name = "${substr("${var.name}-${replace(each.key, "_", "-")}", 0, 50)}-workflow"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRole"
      Principal = { Service = "states.amazonaws.com" }
    }]
  })
}

# Log delivery and tracing have no resource to name.
resource "aws_iam_role_policy" "workflow" {
  for_each = var.workflows

  name = "logs-and-traces"
  role = aws_iam_role.workflow[each.key].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect = "Allow"
      Action = [
        "logs:CreateLogDelivery",
        "logs:DeleteLogDelivery",
        "logs:DescribeLogGroups",
        "logs:DescribeResourcePolicies",
        "logs:GetLogDelivery",
        "logs:ListLogDeliveries",
        "logs:PutResourcePolicy",
        "logs:UpdateLogDelivery",
        "xray:PutTelemetryRecords",
        "xray:PutTraceSegments",
      ]
      Resource = "*"
    }]
  })
}

resource "aws_sfn_state_machine" "this" {
  #checkov:skip=CKV_AWS_285:Every run is logged, without its data, which may hold personal details.
  for_each = var.workflows

  name     = "${var.name}-${replace(each.key, "_", "-")}"
  role_arn = aws_iam_role.workflow[each.key].arn
  tags     = { node = each.key }

  # Replace this one step with yours.
  definition = jsonencode({
    Comment = each.value.name
    StartAt = "Start"
    States  = { Start = { Type = "Pass", End = true } }
  })

  logging_configuration {
    log_destination        = "${aws_cloudwatch_log_group.workflow[each.key].arn}:*"
    include_execution_data = false
    level                  = "ALL"
  }

  tracing_configuration {
    enabled = true
  }

  depends_on = [aws_iam_role_policy.workflow]
}

# Event buses: every event goes to each connected queue ---------------------------------------------

resource "aws_cloudwatch_event_bus" "this" {
  for_each = var.event_buses

  name = "${var.name}-${replace(each.key, "_", "-")}"
  tags = { node = each.key }
}

data "aws_caller_identity" "current" {}

data "aws_partition" "current" {}

data "aws_region" "current" {}

resource "aws_cloudwatch_event_rule" "deliver" {
  for_each = var.deliveries

  name           = substr("${var.name}-${replace(each.key, ".", "-to-")}", 0, 64)
  description    = "Every event on ${each.value.bus}; narrow the pattern to choose"
  event_bus_name = aws_cloudwatch_event_bus.this[each.value.bus].name
  event_pattern  = jsonencode({ account = [data.aws_caller_identity.current.account_id] })
}

resource "aws_iam_role" "deliver" {
  for_each = var.deliveries

  name = "${substr("${var.name}-${replace(replace(each.key, ".", "-"), "_", "-")}", 0, 55)}-deliver"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRole"
      Principal = { Service = "events.amazonaws.com" }
      Condition = { StringEquals = { "aws:SourceAccount" = data.aws_caller_identity.current.account_id } }
    }]
  })
}

resource "aws_iam_role_policy" "deliver" {
  for_each = var.deliveries

  name = "send"
  role = aws_iam_role.deliver[each.key].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = ["sqs:SendMessage"], Resource = var.queue_arns[each.value.queue] },
      { Effect = "Allow", Action = ["kms:Decrypt", "kms:GenerateDataKey"], Resource = var.kms_key_arn },
    ]
  })
}

resource "aws_cloudwatch_event_target" "deliver" {
  for_each = var.deliveries

  event_bus_name = aws_cloudwatch_event_bus.this[each.value.bus].name
  rule           = aws_cloudwatch_event_rule.deliver[each.key].name
  arn            = var.queue_arns[each.value.queue]
  role_arn       = aws_iam_role.deliver[each.key].arn
}
