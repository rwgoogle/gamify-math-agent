variable "project_id" {
  description = "Google Cloud project ID where Starlight Clue Club resources are provisioned."
  type        = string
}

variable "region" {
  description = "Primary Google Cloud region for Vertex AI Agent Engine, Cloud SQL, and Artifact Registry."
  type        = string
  default     = "us-central1"
}

variable "vertex_model_location" {
  description = "Vertex AI endpoint location for Gemini 3 models (use 'global' for Gemini 3.x)."
  type        = string
  default     = "global"
}

variable "environment" {
  description = "Deployment environment label (dev, staging, or prod)."
  type        = string
  default     = "dev"

  validation {
    condition     = contains(["dev", "staging", "prod"], var.environment)
    error_message = "environment must be one of: dev, staging, prod."
  }
}

variable "app_name" {
  description = "Short resource-name prefix for the agent."
  type        = string
  default     = "starlight-math"
}

variable "model_lite" {
  description = "Gemini model ID for the LITE tier (compaction, readability critique)."
  type        = string
  default     = "gemini-3.5-flash-lite"
}

variable "model_fast" {
  description = "Gemini model ID for the FAST tier (coordinator, narrative polishing)."
  type        = string
  default     = "gemini-3.8-flash"
}

variable "model_reasoning" {
  description = "Gemini model ID for the REASONING tier (puzzle planning, tutoring, deduction)."
  type        = string
  default     = "gemini-3.1-pro-preview"
}

variable "enable_cloud_sql" {
  description = "Provision a Cloud SQL PostgreSQL instance for persistent DatabaseSessionService state."
  type        = bool
  default     = true
}

variable "cloud_sql_tier" {
  description = "Machine tier for the Cloud SQL PostgreSQL instance."
  type        = string
  default     = "db-f1-micro"
}

variable "private_network" {
  description = "Optional VPC network self-link for Cloud SQL private IP (uses Cloud SQL Auth Proxy over encrypted TLS with no authorized public networks when null)."
  type        = string
  default     = null
}

variable "enable_dlp_template" {
  description = "Provision a Cloud Sensitive Data Protection (DLP) de-identification template."
  type        = bool
  default     = true
}

variable "enable_model_armor" {
  description = "Provision a Google Cloud Model Armor template for prompt/response screening."
  type        = bool
  default     = true
}

variable "deploy_reasoning_engine" {
  description = "Provision the Vertex AI Agent Engine (Reasoning Engine) resource directly via Terraform."
  type        = bool
  default     = false
}

variable "agent_source_archive_path" {
  description = "Optional local path to a packaged agent .tar.gz archive when deploy_reasoning_engine is true."
  type        = string
  default     = ""
}

variable "deletion_protection" {
  description = "Enable deletion protection on stateful resources (recommended true for prod)."
  type        = bool
  default     = false
}

variable "labels" {
  description = "Additional labels applied to provisioned Google Cloud resources."
  type        = map(string)
  default     = {}
}
