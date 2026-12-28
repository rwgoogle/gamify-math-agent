# ---------------------------------------------------------------------------
# Dedicated Least-Privilege Runtime Service Account
# ---------------------------------------------------------------------------
resource "google_service_account" "agent_runtime" {
  project      = var.project_id
  account_id   = "${local.name_prefix}-sa"
  display_name = "Starlight Clue Club Agent Runtime (${var.environment})"
  description  = "Least-privilege identity for the Vertex AI Agent Engine runtime."

  depends_on = [google_project_service.apis]
}

locals {
  runtime_roles = toset([
    "roles/aiplatform.user",
    "roles/cloudsql.client",
    "roles/cloudtrace.agent",
    "roles/dlp.user",
    "roles/logging.logWriter",
    "roles/modelarmor.user",
    "roles/monitoring.metricWriter",
    "roles/telemetry.writer",
  ])
}

resource "google_project_iam_member" "agent_runtime_roles" {
  for_each = local.runtime_roles

  project = var.project_id
  role    = each.value
  member  = "serviceAccount:${google_service_account.agent_runtime.email}"
}

# Scope GCS access strictly to the agent's own artifacts bucket.
resource "google_storage_bucket_iam_member" "agent_artifacts_rw" {
  bucket = google_storage_bucket.agent_artifacts.name
  role   = "roles/storage.objectUser"
  member = "serviceAccount:${google_service_account.agent_runtime.email}"
}

# Scope Secret Manager access strictly to this agent's individual secrets
# (never grant project-wide roles/secretmanager.secretAccessor).
resource "google_secret_manager_secret_iam_member" "gemini_api_key_accessor" {
  project   = var.project_id
  secret_id = google_secret_manager_secret.gemini_api_key.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.agent_runtime.email}"
}

resource "google_secret_manager_secret_iam_member" "database_url_accessor" {
  project   = var.project_id
  secret_id = google_secret_manager_secret.database_url.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.agent_runtime.email}"
}
