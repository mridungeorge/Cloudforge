resource "google_compute_network" "this" {
  name                    = "${var.name}-net"
  auto_create_subnetworks = false
}

resource "google_compute_subnetwork" "this" {
  for_each = var.subnets

  name                     = "${var.name}-${replace(each.key, "_", "-")}"
  network                  = google_compute_network.this.id
  region                   = var.region
  ip_cidr_range            = each.value.cidr
  private_ip_google_access = true

  log_config {
    aggregation_interval = "INTERVAL_5_SEC"
    flow_sampling        = 0.5
    metadata             = "INCLUDE_ALL_METADATA"
  }
}

# Outbound access for private workloads. Cloud NAT is regional and spans zones.
resource "google_compute_router" "this" {
  count = var.nat ? 1 : 0

  name    = "${var.name}-router"
  network = google_compute_network.this.id
  region  = var.region
}

resource "google_compute_router_nat" "this" {
  count = var.nat ? 1 : 0

  name                               = "${var.name}-nat"
  router                             = google_compute_router.this[0].name
  region                             = var.region
  nat_ip_allocate_option             = "AUTO_ONLY"
  source_subnetwork_ip_ranges_to_nat = "ALL_SUBNETWORKS_ALL_IP_RANGES"

  log_config {
    enable = true
    filter = "ERRORS_ONLY"
  }
}

# Inbound traffic is denied unless a rule here allows it. The only rules are the ones the
# design's edges call for.
resource "google_compute_firewall" "this" {
  for_each = var.firewall_rules

  name          = "${var.name}-${replace(replace(each.key, "_", "-"), ".", "-")}"
  network       = google_compute_network.this.id
  direction     = "INGRESS"
  source_ranges = each.value.source_ranges
  target_tags   = [each.value.target_tag]

  allow {
    protocol = "tcp"
    ports    = [tostring(each.value.port)]
  }
}

# A private range through which managed databases and caches get internal addresses.
resource "google_compute_global_address" "services" {
  count = var.private_services ? 1 : 0

  name          = "${var.name}-services"
  network       = google_compute_network.this.id
  purpose       = "VPC_PEERING"
  address_type  = "INTERNAL"
  prefix_length = 20
}

resource "google_service_networking_connection" "services" {
  count = var.private_services ? 1 : 0

  network                 = google_compute_network.this.id
  service                 = "servicenetworking.googleapis.com"
  reserved_peering_ranges = [google_compute_global_address.services[0].name]
}
