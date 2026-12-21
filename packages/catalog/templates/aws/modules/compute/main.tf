data "aws_partition" "current" {}
data "aws_region" "current" {}

data "aws_ssm_parameter" "ami" {
  name = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64"
}

# Virtual machine groups --------------------------------------------------------------------------

resource "aws_launch_template" "this" {
  for_each = var.vm_groups

  name_prefix   = "${var.name}-${each.key}-"
  image_id      = data.aws_ssm_parameter.ami.value
  instance_type = each.value.instance_type

  update_default_version = true
  ebs_optimized          = true

  iam_instance_profile {
    name = each.value.instance_profile_name
  }

  network_interfaces {
    associate_public_ip_address = false
    security_groups             = [each.value.security_group_id]
  }

  metadata_options {
    http_endpoint               = "enabled"
    http_tokens                 = "required"
    http_put_response_hop_limit = 1
  }

  monitoring {
    enabled = true
  }

  block_device_mappings {
    device_name = "/dev/xvda"

    ebs {
      volume_size = each.value.os_disk_gb
      volume_type = "gp3"
      encrypted   = true
      kms_key_id  = var.kms_key_arn
    }
  }

  tag_specifications {
    resource_type = "instance"
    tags          = { Name = "${var.name}-${each.key}", role = each.key, environment = var.environment }
  }
}

resource "aws_autoscaling_group" "this" {
  for_each = var.vm_groups

  name_prefix         = "${var.name}-${each.key}-"
  min_size            = each.value.min_instances
  max_size            = each.value.max_instances
  vpc_zone_identifier = each.value.subnet_ids
  target_group_arns   = each.value.target_group_arns
  health_check_type   = length(each.value.target_group_arns) > 0 ? "ELB" : "EC2"

  health_check_grace_period = 300

  launch_template {
    id      = aws_launch_template.this[each.key].id
    version = aws_launch_template.this[each.key].latest_version
  }

  instance_refresh {
    strategy = "Rolling"
  }

  dynamic "tag" {
    for_each = merge(var.tags, { role = each.key, environment = var.environment })
    content {
      key                 = tag.key
      value               = tag.value
      propagate_at_launch = true
    }
  }
}

resource "aws_autoscaling_policy" "cpu" {
  for_each = var.vm_groups

  name                   = "${each.key}-cpu"
  autoscaling_group_name = aws_autoscaling_group.this[each.key].name
  policy_type            = "TargetTrackingScaling"

  target_tracking_configuration {
    target_value = 60

    predefined_metric_specification {
      predefined_metric_type = "ASGAverageCPUUtilization"
    }
  }
}

# Single virtual machines ---------------------------------------------------------------------------

resource "aws_instance" "this" {
  for_each = var.vms

  ami                         = data.aws_ssm_parameter.ami.value
  instance_type               = each.value.instance_type
  subnet_id                   = each.value.subnet_ids[0]
  vpc_security_group_ids      = [each.value.security_group_id]
  iam_instance_profile        = each.value.instance_profile_name
  associate_public_ip_address = false
  ebs_optimized               = true
  monitoring                  = true

  metadata_options {
    http_endpoint               = "enabled"
    http_tokens                 = "required"
    http_put_response_hop_limit = 1
  }

  root_block_device {
    volume_size = each.value.os_disk_gb
    volume_type = "gp3"
    encrypted   = true
    kms_key_id  = var.kms_key_arn
  }

  tags = { Name = "${var.name}-${each.key}", role = each.key, environment = var.environment }

  lifecycle {
    ignore_changes = [ami]
  }
}

resource "aws_lb_target_group_attachment" "single" {
  for_each = {
    for pair in flatten([
      for node, vm in var.vms : [for i, arn in vm.target_group_arns : { node = node, index = i, arn = arn }]
    ]) : "${pair.node}.${pair.index}" => pair
  }

  target_group_arn = each.value.arn
  target_id        = aws_instance.this[each.value.node].id
}

# Containers on Fargate ---------------------------------------------------------------------------

resource "aws_ecs_cluster" "this" {
  count = length(var.container_services) > 0 ? 1 : 0

  name = var.name

  setting {
    name  = "containerInsights"
    value = "enabled"
  }
}

resource "aws_cloudwatch_log_group" "service" {
  for_each = var.container_services

  name_prefix       = "/${var.name}/${each.key}-"
  retention_in_days = var.log_retention_days
  kms_key_id        = var.kms_key_arn
}

data "aws_iam_policy_document" "ecs_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["ecs-tasks.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "execution" {
  count = length(var.container_services) > 0 ? 1 : 0

  name_prefix        = substr("${var.name}-exec-", 0, 38)
  assume_role_policy = data.aws_iam_policy_document.ecs_assume.json
}

resource "aws_iam_role_policy_attachment" "execution" {
  count = length(var.container_services) > 0 ? 1 : 0

  role       = aws_iam_role.execution[0].name
  policy_arn = "arn:${data.aws_partition.current.partition}:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy"
}

resource "aws_ecs_task_definition" "this" {
  for_each = var.container_services

  family                   = "${var.name}-${each.key}"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = each.value.cpu_units
  memory                   = each.value.memory_mib
  execution_role_arn       = aws_iam_role.execution[0].arn
  task_role_arn            = each.value.task_role_arn

  container_definitions = jsonencode([{
    name                   = each.key
    image                  = each.value.image
    essential              = true
    readonlyRootFilesystem = true
    user                   = "10001"
    portMappings           = [{ containerPort = each.value.port, protocol = "tcp" }]
    logConfiguration = {
      logDriver = "awslogs"
      options = {
        "awslogs-group"         = aws_cloudwatch_log_group.service[each.key].name
        "awslogs-region"        = data.aws_region.current.region
        "awslogs-stream-prefix" = each.key
      }
    }
  }])
}

resource "aws_ecs_service" "this" {
  for_each = var.container_services

  name            = each.key
  cluster         = aws_ecs_cluster.this[0].id
  task_definition = aws_ecs_task_definition.this[each.key].arn
  desired_count   = each.value.min_instances
  launch_type     = "FARGATE"

  network_configuration {
    subnets          = each.value.subnet_ids
    security_groups  = [each.value.security_group_id]
    assign_public_ip = false
  }

  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }

  dynamic "load_balancer" {
    for_each = each.value.target_group_arns
    content {
      target_group_arn = load_balancer.value
      container_name   = each.key
      container_port   = each.value.port
    }
  }

  lifecycle {
    ignore_changes = [desired_count]
  }
}

resource "aws_appautoscaling_target" "this" {
  for_each = var.container_services

  service_namespace  = "ecs"
  scalable_dimension = "ecs:service:DesiredCount"
  resource_id        = "service/${aws_ecs_cluster.this[0].name}/${aws_ecs_service.this[each.key].name}"
  min_capacity       = each.value.min_instances
  max_capacity       = each.value.max_instances
}

resource "aws_appautoscaling_policy" "cpu" {
  for_each = var.container_services

  name               = "${each.key}-cpu"
  policy_type        = "TargetTrackingScaling"
  service_namespace  = aws_appautoscaling_target.this[each.key].service_namespace
  scalable_dimension = aws_appautoscaling_target.this[each.key].scalable_dimension
  resource_id        = aws_appautoscaling_target.this[each.key].resource_id

  target_tracking_scaling_policy_configuration {
    target_value = 60

    predefined_metric_specification {
      predefined_metric_type = "ECSServiceAverageCPUUtilization"
    }
  }
}

# Kubernetes (cluster only) -----------------------------------------------------------------------

data "aws_iam_policy_document" "eks_assume" {
  statement {
    actions = ["sts:AssumeRole", "sts:TagSession"]
    principals {
      type        = "Service"
      identifiers = ["eks.amazonaws.com"]
    }
  }
}

data "aws_iam_policy_document" "node_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["ec2.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "cluster" {
  for_each = var.clusters

  name_prefix        = substr("${var.name}-eks-", 0, 38)
  assume_role_policy = data.aws_iam_policy_document.eks_assume.json
}

resource "aws_iam_role_policy_attachment" "cluster" {
  for_each = var.clusters

  role       = aws_iam_role.cluster[each.key].name
  policy_arn = "arn:${data.aws_partition.current.partition}:iam::aws:policy/AmazonEKSClusterPolicy"
}

resource "aws_iam_role" "node" {
  for_each = var.clusters

  name_prefix        = substr("${var.name}-node-", 0, 38)
  assume_role_policy = data.aws_iam_policy_document.node_assume.json
}

resource "aws_iam_role_policy_attachment" "node" {
  for_each = {
    for pair in setproduct(keys(var.clusters), ["AmazonEKSWorkerNodePolicy", "AmazonEKS_CNI_Policy", "AmazonEC2ContainerRegistryReadOnly"]) :
    "${pair[0]}.${pair[1]}" => { cluster = pair[0], policy = pair[1] }
  }

  role       = aws_iam_role.node[each.value.cluster].name
  policy_arn = "arn:${data.aws_partition.current.partition}:iam::aws:policy/${each.value.policy}"
}

resource "aws_eks_cluster" "this" {
  #checkov:skip=CKV_AWS_339:Versions are limited by the catalog's list for the kubernetes kind.
  for_each = var.clusters

  name     = "${var.name}-${each.key}"
  version  = each.value.version
  role_arn = aws_iam_role.cluster[each.key].arn

  enabled_cluster_log_types = ["api", "audit", "authenticator", "controllerManager", "scheduler"]

  access_config {
    authentication_mode = "API"
  }

  vpc_config {
    subnet_ids              = each.value.subnet_ids
    security_group_ids      = [each.value.security_group_id]
    endpoint_private_access = true
    endpoint_public_access  = false
  }

  encryption_config {
    resources = ["secrets"]

    provider {
      key_arn = var.kms_key_arn
    }
  }

  tags = { node = each.key }

  depends_on = [aws_iam_role_policy_attachment.cluster]
}

# Pods must not reach the node role's credentials through the instance metadata service.
resource "aws_launch_template" "eks_node" {
  for_each = var.clusters

  name_prefix = "${var.name}-${each.key}-node-"

  metadata_options {
    http_endpoint               = "enabled"
    http_tokens                 = "required"
    http_put_response_hop_limit = 1
  }
}

resource "aws_eks_node_group" "this" {
  for_each = var.clusters

  cluster_name    = aws_eks_cluster.this[each.key].name
  node_group_name = "default"
  node_role_arn   = aws_iam_role.node[each.key].arn
  subnet_ids      = each.value.subnet_ids
  instance_types  = [each.value.instance_type]

  launch_template {
    id      = aws_launch_template.eks_node[each.key].id
    version = aws_launch_template.eks_node[each.key].latest_version
  }

  scaling_config {
    min_size     = each.value.min_nodes
    desired_size = each.value.min_nodes
    max_size     = each.value.max_nodes
  }

  lifecycle {
    ignore_changes = [scaling_config[0].desired_size]
  }

  depends_on = [aws_iam_role_policy_attachment.node]
}

# Functions ---------------------------------------------------------------------------------------

# Placeholder code so the infrastructure can be applied before the application is published.
data "archive_file" "placeholder" {
  for_each = var.functions

  type        = "zip"
  output_path = "${path.root}/.terraform/placeholder-${each.key}.zip"

  source {
    filename = each.value.runtime == "python" ? "handler.py" : "handler.js"
    content  = each.value.runtime == "python" ? "def handler(event, context):\n    return {\"statusCode\": 200}\n" : "exports.handler = async () => ({ statusCode: 200 });\n"
  }
}

resource "aws_cloudwatch_log_group" "function" {
  for_each = var.functions

  name              = "/aws/lambda/${var.name}-${each.key}"
  retention_in_days = var.log_retention_days
  kms_key_id        = var.kms_key_arn
}

resource "aws_sqs_queue" "function_failures" {
  for_each = var.functions

  name                      = "${var.name}-${each.key}-failures"
  message_retention_seconds = 1209600
  kms_master_key_id         = var.kms_key_arn
}

data "aws_iam_policy_document" "function_base" {
  for_each = var.functions

  statement {
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.function[each.key].arn}:*"]
  }

  statement {
    actions   = ["sqs:SendMessage"]
    resources = [aws_sqs_queue.function_failures[each.key].arn]
  }

  statement {
    actions   = ["kms:Decrypt", "kms:GenerateDataKey"]
    resources = [var.kms_key_arn]
  }

  statement {
    #checkov:skip=CKV_AWS_356:X-Ray write actions do not support resource-level permissions.
    actions   = ["xray:PutTraceSegments", "xray:PutTelemetryRecords"]
    resources = ["*"]
  }
}

resource "aws_iam_role_policy" "function_base" {
  for_each = var.functions

  name_prefix = "base-"
  role        = element(split("/", each.value.role_arn), 1)
  policy      = data.aws_iam_policy_document.function_base[each.key].json
}

#trivy:ignore:AVD-AWS-0066 Tracing is enabled below.
resource "aws_lambda_function" "this" {
  #checkov:skip=CKV_AWS_117:The design places this function outside the VPC.
  #checkov:skip=CKV_AWS_272:Code signing needs a signing profile owned by the delivery pipeline.
  for_each = var.functions

  function_name = "${var.name}-${each.key}"
  role          = each.value.role_arn
  runtime       = each.value.runtime == "python" ? "python3.13" : "nodejs24.x"
  handler       = "handler.handler"
  filename      = data.archive_file.placeholder[each.key].output_path
  memory_size   = each.value.memory_mb
  timeout       = each.value.timeout_seconds
  kms_key_arn   = var.kms_key_arn

  reserved_concurrent_executions = each.value.reserved_concurrency

  environment {
    variables = each.value.environment
  }

  tracing_config {
    mode = "Active"
  }

  dead_letter_config {
    target_arn = aws_sqs_queue.function_failures[each.key].arn
  }

  tags = { node = each.key }

  # The delivery pipeline owns the code after the first apply.
  lifecycle {
    ignore_changes = [filename]
  }

  depends_on = [aws_cloudwatch_log_group.function, aws_iam_role_policy.function_base]
}

resource "aws_lambda_event_source_mapping" "queue" {
  for_each = var.queue_triggers

  event_source_arn = each.value.queue_arn
  function_name    = aws_lambda_function.this[each.value.function].arn
  batch_size       = 10
}
