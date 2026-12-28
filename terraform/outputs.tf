output "runtime_service_account_email" {
  description = "Email of the least-privilege runtime service account."
  value       = google_service_account.agent_runtime.email
}

output "artifacts_bucket_name" {
  description = "GCS bucket for agent artifacts and evaluation outputs."
  value       = google_storage_bucket.agent_artifacts.name
}

output "artifact_registry_repository" {
  description = "Artifact Registry repository URI for container images."
  value       = "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.agent_images.repository_id}"
}

output "gemini_api_key_secret_id" {
  description = "Secret Manager secret ID for optional Gemini API key injection."
  value       = google_secret_manager_secret.gemini_api_key.secret_id
}

output "database_url_secret_id" {
  description = "Secret Manager secret ID holding the async PostgreSQL DATABASE_URL."
  value       = google_secret_manager_secret.database_url.secret_id
}

output "cloud_sql_connection_name" {
  description = "Cloud SQL instance connection name (null when enable_cloud_sql is false)."
  value       = var.enable_cloud_sql ? google_sql_database_instance.sessions[0].connection_name : null
}

output "dlp_deidentify_template_name" {
  description = "Full resource name of the Cloud DLP de-identification template."
  value       = var.enable_dlp_template ? google_data_loss_prevention_deidentify_template.pii_redaction[0].id : null
}

output "model_armor_template_id" {
  description = "Model Armor template ID for prompt and response screening."
  value       = var.enable_model_armor ? google_model_armor_template.youth_safety[0].template_id : null
}

output "reasoning_engine_name" {
  description = "Vertex AI Agent Engine resource name (null when deployed via CLI instead)."
  value       = var.deploy_reasoning_engine ? google_vertex_ai_reasoning_engine.starlight_agent[0].name : null
}
