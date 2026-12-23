# Three identities: the VM, GitHub's release job and GitHub's Terraform job. GitHub signs in with
# short-lived OpenID Connect tokens, accepted only from this repository's main branch and only
# from the two workflows that need Google Cloud. Each account trusts one workflow file: a job in
# any other workflow, including one whose third-party action was tampered with, gets no token.

resource "google_service_account" "vm" {
  account_id   = "cloudforge-vm"
  display_name = "CloudForge VM"
}

resource "google_service_account" "deployer" {
  account_id   = "cloudforge-deployer"
  display_name = "CloudForge releases from GitHub"
}

resource "google_service_account" "terraform" {
  account_id   = "cloudforge-terraform"
  display_name = "CloudForge Terraform from GitHub"
}

# The VM: pull images, read its two secrets, send logs and metrics.
resource "google_artifact_registry_repository_iam_member" "vm_pull" {
  repository = google_artifact_registry_repository.images.name
  location   = var.region
  role       = "roles/artifactregistry.reader"
  member     = google_service_account.vm.member
}

resource "google_secret_manager_secret_iam_member" "vm_secret" {
  secret_id = google_secret_manager_secret.app_env.id
  role      = "roles/secretmanager.secretAccessor"
  member    = google_service_account.vm.member
}

resource "google_project_iam_member" "vm" {
  for_each = toset(["roles/logging.logWriter", "roles/monitoring.metricWriter"])
  project  = var.project_id
  role     = each.value
  member   = google_service_account.vm.member
}

# Releases: push images, reach the VM over IAP as itself, and act as the VM's account there.
resource "google_artifact_registry_repository_iam_member" "deployer_push" {
  repository = google_artifact_registry_repository.images.name
  location   = var.region
  role       = "roles/artifactregistry.writer"
  member     = google_service_account.deployer.member
}

resource "google_project_iam_member" "deployer" {
  for_each = toset([
    "roles/compute.viewer",
    "roles/compute.osAdminLogin",
    "roles/iap.tunnelResourceAccessor",
  ])
  project = var.project_id
  role    = each.value
  member  = google_service_account.deployer.member
}

resource "google_service_account_iam_member" "deployer_acts_as_vm" {
  service_account_id = google_service_account.vm.name
  role               = "roles/iam.serviceAccountUser"
  member             = google_service_account.deployer.member
}

# Terraform from GitHub manages everything in this folder, so it needs broad rights. It runs
# only on main, in the `production` environment, where the owner can require approval.
resource "google_project_iam_member" "terraform" {
  for_each = toset([
    "roles/artifactregistry.admin",
    "roles/cloudsql.admin",
    "roles/compute.admin",
    "roles/dns.admin",
    "roles/iam.serviceAccountAdmin",
    "roles/iam.serviceAccountUser",
    "roles/iam.workloadIdentityPoolAdmin",
    "roles/logging.configWriter",
    "roles/monitoring.editor",
    "roles/resourcemanager.projectIamAdmin",
    "roles/secretmanager.admin",
    "roles/servicenetworking.networksAdmin",
    "roles/serviceusage.serviceUsageAdmin",
  ])
  project = var.project_id
  role    = each.value
  member  = google_service_account.terraform.member
}

resource "google_iam_workload_identity_pool" "github" {
  workload_identity_pool_id = "github"
  display_name              = "GitHub Actions"
  depends_on                = [google_project_service.enabled]
}

resource "google_iam_workload_identity_pool_provider" "github" {
  workload_identity_pool_id          = google_iam_workload_identity_pool.github.workload_identity_pool_id
  workload_identity_pool_provider_id = "cloudforge"
  display_name                       = "CloudForge repository"
  attribute_mapping = {
    "google.subject"          = "assertion.sub"
    "attribute.repository_id" = "assertion.repository_id"
    "attribute.ref"           = "assertion.ref"
    # The workflow file the job runs in, such as gcp-deploy.yml, without the repository name,
    # so a rename does not lock GitHub out.
    "attribute.workflow" = "assertion.job_workflow_ref.extract('.github/workflows/{workflow}@')"
  }
  attribute_condition = join(" && ", [
    "assertion.repository_id == '${var.github_repository_id}'",
    "assertion.ref == 'refs/heads/main'",
    "assertion.job_workflow_ref.matches('/[.]github/workflows/gcp-(deploy|terraform)[.]yml@refs/heads/main$')",
  ])
  oidc {
    issuer_uri = "https://token.actions.githubusercontent.com"
  }
}

# Releases may only act as the deployer, and Terraform runs only as the Terraform account.
resource "google_service_account_iam_member" "github_signs_in" {
  for_each = {
    deployer  = { account = google_service_account.deployer.name, workflow = "gcp-deploy.yml" }
    terraform = { account = google_service_account.terraform.name, workflow = "gcp-terraform.yml" }
  }
  service_account_id = each.value.account
  role               = "roles/iam.workloadIdentityUser"
  member             = "principalSet://iam.googleapis.com/${google_iam_workload_identity_pool.github.name}/attribute.workflow/${each.value.workflow}"
}
