# ---------------------------------------------------------------------------
# Google Cloud Secret Manager (Zero Hardcoded Credentials)
# ---------------------------------------------------------------------------
# Note: Only the secret container is created for `gemini_api_key`. Populate a
# version out-of-band via `gcloud secrets versions add` (only needed when NOT
# using Vertex AI ADC).
resource "google_secret_manager_secret" "gemini_api_key" {
  project   = var.project_id
  secret_id = "${local.name_prefix}-gemini-api-key"
  labels    = local.common_labels

  replication {
    auto {}
  }

  depends_on = [google_project_service.apis]
}

resource "google_secret_manager_secret" "database_url" {
  project   = var.project_id
  secret_id = "${local.name_prefix}-database-url"
  labels    = local.common_labels

  replication {
    auto {}
  }

  depends_on = [google_project_service.apis]
}

resource "random_password" "db_password" {
  count = var.enable_cloud_sql ? 1 : 0

  length  = 32
  special = false
}

resource "google_secret_manager_secret_version" "database_url_initial" {
  count = var.enable_cloud_sql ? 1 : 0

  secret = google_secret_manager_secret.database_url.id
  secret_data = format(
    "postgresql+asyncpg://%s:%s@/%s?host=/cloudsql/%s",
    google_sql_user.agent_db_user[0].name,
    random_password.db_password[0].result,
    google_sql_database.agent_sessions[0].name,
    google_sql_database_instance.sessions[0].connection_name,
  )
}
