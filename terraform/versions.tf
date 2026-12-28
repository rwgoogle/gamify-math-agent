terraform {
  required_version = ">= 1.6.0"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = ">= 6.40.0, < 9.0.0"
    }
    random = {
      source  = "hashicorp/random"
      version = ">= 3.6.0, < 4.0.0"
    }
  }

  # Uncomment for remote state in production:
  # backend "gcs" {
  #   bucket = "your-tfstate-bucket"
  #   prefix = "gamify-math-agent/state"
  # }
}

provider "google" {
  project = var.project_id
  region  = var.region
}
