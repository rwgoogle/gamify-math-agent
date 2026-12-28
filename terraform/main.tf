locals {
  name_prefix = "${var.app_name}-${var.environment}"
  common_labels = merge(
    {
      app         = var.app_name
      environment = var.environment
      managed_by  = "terraform"
      framework   = "google-adk"
    },
    var.labels,
  )

  required_apis = toset([
    "aiplatform.googleapis.com",
    "artifactregistry.googleapis.com",
    "cloudtrace.googleapis.com",
    "dlp.googleapis.com",
    "iam.googleapis.com",
    "logging.googleapis.com",
    "modelarmor.googleapis.com",
    "monitoring.googleapis.com",
    "secretmanager.googleapis.com",
    "sqladmin.googleapis.com",
    "storage.googleapis.com",
    "telemetry.googleapis.com",
  ])
}

# ---------------------------------------------------------------------------
# Required Google Cloud APIs
# ---------------------------------------------------------------------------
resource "google_project_service" "apis" {
  for_each = local.required_apis

  project                    = var.project_id
  service                    = each.value
  disable_on_destroy         = false
  disable_dependent_services = false
}

# ---------------------------------------------------------------------------
# GCS Bucket for Agent Artifacts, Eval Results & Telemetry Exports
# ---------------------------------------------------------------------------
resource "google_storage_bucket" "agent_artifacts" {
  name                        = "${var.project_id}-${local.name_prefix}-artifacts"
  location                    = var.region
  project                     = var.project_id
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  force_destroy               = !var.deletion_protection
  labels                      = local.common_labels

  versioning {
    enabled = true
  }

  lifecycle_rule {
    condition {
      age = 90
    }
    action {
      type = "Delete"
    }
  }

  depends_on = [google_project_service.apis]
}

# ---------------------------------------------------------------------------
# Artifact Registry Repository for Containerized Agent Builds
# ---------------------------------------------------------------------------
resource "google_artifact_registry_repository" "agent_images" {
  project       = var.project_id
  location      = var.region
  repository_id = "${local.name_prefix}-images"
  description   = "Container images for the Starlight Clue Club ADK agent."
  format        = "DOCKER"
  labels        = local.common_labels

  depends_on = [google_project_service.apis]
}

# ---------------------------------------------------------------------------
# Cloud SQL PostgreSQL (Persistent Session State & Optional pgvector)
# ---------------------------------------------------------------------------
resource "google_sql_database_instance" "sessions" {
  count = var.enable_cloud_sql ? 1 : 0

  name                = "${local.name_prefix}-pg"
  project             = var.project_id
  region              = var.region
  database_version    = "POSTGRES_16"
  deletion_protection = var.deletion_protection

  settings {
    tier              = var.cloud_sql_tier
    availability_type = var.environment == "prod" ? "REGIONAL" : "ZONAL"
    disk_autoresize   = true
    user_labels       = local.common_labels

    backup_configuration {
      enabled                        = true
      point_in_time_recovery_enabled = var.environment == "prod"
    }

    ip_configuration {
      ipv4_enabled    = var.private_network == null
      private_network = var.private_network
      ssl_mode        = "ENCRYPTED_ONLY"
    }

    database_flags {
      name  = "cloudsql.iam_authentication"
      value = "on"
    }
  }

  depends_on = [google_project_service.apis]
}

resource "google_sql_database" "agent_sessions" {
  count = var.enable_cloud_sql ? 1 : 0

  name     = "starlight_sessions"
  project  = var.project_id
  instance = google_sql_database_instance.sessions[0].name
}

resource "google_sql_user" "agent_db_user" {
  count = var.enable_cloud_sql ? 1 : 0

  name     = "starlight_agent"
  project  = var.project_id
  instance = google_sql_database_instance.sessions[0].name
  password = random_password.db_password[0].result
}

# ---------------------------------------------------------------------------
# Cloud Sensitive Data Protection (DLP) De-identification Template
# ---------------------------------------------------------------------------
resource "google_data_loss_prevention_deidentify_template" "pii_redaction" {
  count = var.enable_dlp_template ? 1 : 0

  parent       = "projects/${var.project_id}"
  template_id  = "${local.name_prefix}-pii"
  display_name = "Starlight Clue Club PII Redaction (${var.environment})"
  description  = "Replaces detected student PII and API keys with info-type tokens before storage."

  deidentify_config {
    info_type_transformations {
      transformations {
        info_types { name = "EMAIL_ADDRESS" }
        info_types { name = "PHONE_NUMBER" }
        info_types { name = "US_SOCIAL_SECURITY_NUMBER" }
        info_types { name = "CREDIT_CARD_NUMBER" }
        info_types { name = "STREET_ADDRESS" }
        info_types { name = "DATE_OF_BIRTH" }
        info_types { name = "IP_ADDRESS" }
        info_types { name = "GCP_API_KEY" }

        primitive_transformation {
          replace_with_info_type_config = true
        }
      }
    }
  }

  depends_on = [google_project_service.apis]
}

# ---------------------------------------------------------------------------
# Google Cloud Model Armor Youth-Safety & Prompt-Injection Template
# ---------------------------------------------------------------------------
resource "google_model_armor_template" "youth_safety" {
  count = var.enable_model_armor ? 1 : 0

  project     = var.project_id
  location    = var.region
  template_id = "${local.name_prefix}-youth-safety"
  labels      = local.common_labels

  filter_config {
    pi_and_jailbreak_filter_settings {
      filter_enforcement = "ENABLED"
      confidence_level   = "LOW_AND_ABOVE"
    }

    malicious_uri_filter_settings {
      filter_enforcement = "ENABLED"
    }

    rai_settings {
      rai_filters {
        filter_type      = "HATE_SPEECH"
        confidence_level = "LOW_AND_ABOVE"
      }
      rai_filters {
        filter_type      = "HARASSMENT"
        confidence_level = "LOW_AND_ABOVE"
      }
      rai_filters {
        filter_type      = "SEXUALLY_EXPLICIT"
        confidence_level = "LOW_AND_ABOVE"
      }
      rai_filters {
        filter_type      = "DANGEROUS"
        confidence_level = "LOW_AND_ABOVE"
      }
    }
  }

  depends_on = [google_project_service.apis]
}

# ---------------------------------------------------------------------------
# Vertex AI Agent Engine (Reasoning Engine)
# Optional here because teams can also deploy with `agents-cli deploy` or
# `adk deploy agent_engine` (see docs/DEPLOYMENT.md).
# ---------------------------------------------------------------------------
resource "google_vertex_ai_reasoning_engine" "starlight_agent" {
  count = var.deploy_reasoning_engine ? 1 : 0

  project      = var.project_id
  region       = var.region
  display_name = "${local.name_prefix}-agent"
  description  = "Starlight Clue Club — stateful multi-agent ADK math mystery game (Grades 6-8)."

  spec {
    agent_framework = "google-adk"
    service_account = google_service_account.agent_runtime.email

    dynamic "source_code_spec" {
      for_each = var.agent_source_archive_path != "" ? [1] : []
      content {
        inline_source {
          source_archive = filebase64(var.agent_source_archive_path)
        }
        python_spec {
          entrypoint_module = "math_mystery_agent.agent"
          entrypoint_object = "app"
          version           = "3.12"
        }
      }
    }
  }

  depends_on = [
    google_project_service.apis,
    google_project_iam_member.agent_runtime_roles,
  ]
}

# ---------------------------------------------------------------------------
# Cloud Logging Metric for Failed Tool Outcomes (Intent vs. Outcome SLO)
# ---------------------------------------------------------------------------
resource "google_logging_metric" "tool_outcome_failures" {
  project     = var.project_id
  name        = "${local.name_prefix}-tool-outcome-failures"
  description = "Counts structured tool_outcome log events where actual_status is error or exception."
  filter      = "jsonPayload.service=\"gamify-math-agent\" AND jsonPayload.event=\"tool_outcome\" AND (jsonPayload.actual_status=\"error\" OR jsonPayload.actual_status=\"exception\")"

  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "INT64"
    unit        = "1"

    labels {
      key         = "tool_name"
      value_type  = "STRING"
      description = "Name of the ADK tool that returned an error or exception."
    }
  }

  label_extractors = {
    tool_name = "EXTRACT(jsonPayload.tool_name)"
  }

  depends_on = [google_project_service.apis]
}
