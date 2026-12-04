# One Firestore database per table node.
resource "google_firestore_database" "this" {
  for_each = var.tables

  name                              = "${var.name}-${replace(each.key, "_", "-")}"
  location_id                       = var.region
  type                              = "FIRESTORE_NATIVE"
  point_in_time_recovery_enablement = each.value.point_in_time_recovery ? "POINT_IN_TIME_RECOVERY_ENABLED" : "POINT_IN_TIME_RECOVERY_DISABLED"
  delete_protection_state           = var.protect ? "DELETE_PROTECTION_ENABLED" : "DELETE_PROTECTION_DISABLED"
  deletion_policy                   = var.protect ? "ABANDON" : "DELETE"
  # stateful
}

resource "google_firestore_backup_schedule" "this" {
  for_each = { for k, v in var.tables : k => v if v.backup_retention_days != null }

  database  = google_firestore_database.this[each.key].name
  retention = "${each.value.backup_retention_days * 86400}s"

  daily_recurrence {}
}

# Access is limited to the one database each edge points at.
resource "google_project_iam_member" "table" {
  for_each = var.table_access

  project = var.project_id
  role    = "roles/datastore.user"
  member  = var.members[each.value.workload]

  condition {
    title      = "only-${each.value.table}"
    expression = "resource.name == \"${google_firestore_database.this[each.value.table].id}\""
  }
}

# A queue is a topic with one subscription, plus a dead-letter topic that keeps failures.
resource "google_pubsub_topic" "queue" {
  #checkov:skip=CKV_GCP_83:Encrypted with Google-managed keys.
  for_each = { for k, v in var.queues : k => v if v.source_topic == null }

  name = "${var.name}-${each.key}"

  message_storage_policy {
    allowed_persistence_regions = [var.region]
  }
}

resource "google_pubsub_topic" "dead_letter" {
  #checkov:skip=CKV_GCP_83:Encrypted with Google-managed keys.
  for_each = var.queues

  name                       = "${var.name}-${each.key}-dead"
  message_retention_duration = "1209600s"

  message_storage_policy {
    allowed_persistence_regions = [var.region]
  }
}

resource "google_pubsub_subscription" "dead_letter" {
  for_each = var.queues

  name                       = "${var.name}-${each.key}-dead"
  topic                      = google_pubsub_topic.dead_letter[each.key].id
  message_retention_duration = "1209600s"

  expiration_policy {
    ttl = ""
  }
}

resource "google_pubsub_subscription" "queue" {
  for_each = var.queues

  name                 = "${var.name}-${each.key}"
  topic                = each.value.source_topic == null ? google_pubsub_topic.queue[each.key].id : google_pubsub_topic.fan_out[each.value.source_topic].id
  ack_deadline_seconds = each.value.ack_deadline_seconds

  expiration_policy {
    ttl = ""
  }

  retry_policy {
    minimum_backoff = "10s"
    maximum_backoff = "600s"
  }

  dead_letter_policy {
    dead_letter_topic     = google_pubsub_topic.dead_letter[each.key].id
    max_delivery_attempts = each.value.max_delivery_attempts
  }

  # A queue with a consumer pushes to it with the invoker's identity.
  dynamic "push_config" {
    for_each = contains(keys(var.consumers), each.key) ? [var.consumers[each.key]] : []

    content {
      push_endpoint = push_config.value.url

      oidc_token {
        service_account_email = push_config.value.invoker
      }
    }
  }
}

# Pub/Sub's own service agent moves failed messages to the dead-letter topic.
resource "google_pubsub_topic_iam_member" "dead_letter" {
  for_each = var.queues

  topic  = google_pubsub_topic.dead_letter[each.key].id
  role   = "roles/pubsub.publisher"
  member = local.pubsub_agent
}

resource "google_pubsub_subscription_iam_member" "dead_letter" {
  for_each = var.queues

  subscription = google_pubsub_subscription.queue[each.key].id
  role         = "roles/pubsub.subscriber"
  member       = local.pubsub_agent
}

resource "google_pubsub_topic_iam_member" "publisher" {
  for_each = var.publishers

  topic  = google_pubsub_topic.queue[each.value.queue].id
  role   = "roles/pubsub.publisher"
  member = var.members[each.value.workload]
}

locals {
  pubsub_agent = "serviceAccount:service-${var.project_number}@gcp-sa-pubsub.iam.gserviceaccount.com"
}

# Topics that fan out to several queues.
resource "google_pubsub_topic" "fan_out" {
  #checkov:skip=CKV_GCP_83:Encrypted with Google-managed keys.
  for_each = var.topics

  name = "${var.name}-${each.key}"

  message_storage_policy {
    allowed_persistence_regions = [var.region]
  }
}

resource "google_pubsub_topic_iam_member" "fan_out_publisher" {
  for_each = var.topic_publishers

  topic  = google_pubsub_topic.fan_out[each.value.topic].id
  role   = "roles/pubsub.publisher"
  member = var.members[each.value.workload]
}

resource "google_storage_bucket" "this" {
  #checkov:skip=CKV_GCP_62:Access is recorded in the project's audit logs.
  #checkov:skip=CKV_GCP_78:Versioning follows the design and is on by default.
  for_each = var.buckets

  name                        = "${var.name}-${replace(each.key, "_", "-")}-${var.suffix}"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  force_destroy               = false

  versioning {
    enabled = each.value.versioning
  }

  lifecycle_rule {
    action {
      type = "Delete"
    }

    condition {
      days_since_noncurrent_time = each.value.noncurrent_expiry_days
    }
  }
  # stateful
}

resource "google_storage_bucket_iam_member" "this" {
  for_each = var.bucket_access

  bucket = google_storage_bucket.this[each.value.bucket].name
  role   = "roles/storage.objectUser"
  member = var.members[each.value.workload]
}
