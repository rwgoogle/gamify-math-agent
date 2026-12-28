# Deployment & Infrastructure Guide

This guide covers provisioning Google Cloud infrastructure with **Terraform**, managing secrets with **Secret Manager**, and deploying **Starlight Clue Club** with either the **Google Agents CLI (`google-agents-cli`)** or the **ADK CLI (`adk`)**.

---

## 1. Prerequisites

- A Google Cloud project with billing enabled
- `gcloud` CLI authenticated (`gcloud auth login && gcloud auth application-default login`)
- `terraform` >= 1.6.0 (tested with 1.17.3)
- `uv` and Python 3.11+
- Optional: `google-agents-cli` (`uv tool install google-agents-cli`)

---

## 2. Provision Infrastructure with Terraform

The `terraform/` directory provisions:

- **Google Cloud APIs:** Vertex AI, Artifact Registry, Cloud Trace, Telemetry API, Cloud Logging, Cloud Monitoring, Secret Manager, Cloud SQL Admin, Cloud Storage, Cloud DLP, Model Armor, and IAM.
- **Least-privilege runtime service account** (`terraform/iam.tf`): scoped strictly to this agent's GCS bucket and individual Secret Manager secrets (no project-wide `secretAccessor`).
- **Secret Manager** (`terraform/secrets.tf`): `*-gemini-api-key` container (populated out-of-band if needed) and `*-database-url` (populated from a generated `random_password` for Cloud SQL).
- **Cloud Storage bucket:** versioned, uniform bucket-level access, public access prevention enforced, 90-day lifecycle.
- **Artifact Registry:** Docker repository for containerized builds.
- **Cloud SQL PostgreSQL 16** (optional via `enable_cloud_sql`): encrypted TLS (`ENCRYPTED_ONLY`), IAM auth flag, automated backups, and optional VPC private IP via `private_network`.
- **Cloud DLP de-identification template** (`google_data_loss_prevention_deidentify_template`): replaces detected PII and API keys with info-type tokens.
- **Model Armor template** (`google_model_armor_template`): prompt-injection/jailbreak, malicious URI, and `LOW_AND_ABOVE` RAI filters for youth safety.
- **Vertex AI Agent Engine** (`google_vertex_ai_reasoning_engine`, optional via `deploy_reasoning_engine = true`).
- **Cloud Logging metric:** counts `tool_outcome` events with `actual_status` of `error` or `exception`, labeled by `tool_name`.

Run Terraform:

```bash
cp terraform/terraform.tfvars.example terraform/terraform.tfvars
# Edit terraform/terraform.tfvars with your project_id (gitignored).

terraform -chdir=terraform init
terraform -chdir=terraform fmt -check -recursive
terraform -chdir=terraform validate
terraform -chdir=terraform plan
terraform -chdir=terraform apply
```

### Populating Secrets (Out-of-Band)

When running on Vertex AI, the agent authenticates with Application Default Credentials (ADC) via its runtime service account—no Gemini API key is required. If you ever need to store an API key in Secret Manager:

```bash
printf '%s' "YOUR_KEY" | gcloud secrets versions add starlight-math-dev-gemini-api-key \
  --project="YOUR_GCP_PROJECT_ID" \
  --data-file=-
```

---

## 3. Deploy with Google Agents CLI (`agents-cli`)

`google-agents-cli` manages the full build, test, evaluation, infrastructure, and deployment lifecycle:

```bash
# Install and authenticate
uv tool install google-agents-cli
agents-cli login

# Optional: inspect or scaffold/enhance project config and CI/CD
agents-cli info
agents-cli scaffold enhance .
agents-cli infra single-project
agents-cli infra cicd

# Local playground, single-prompt smoke test, and evaluation
agents-cli playground
agents-cli run "Start a Grade 7 mystery! I love K-pop."
agents-cli eval run

# Deploy to Agent Runtime with Secret Manager injection (no hardcoded secrets)
agents-cli deploy \
  --deployment-target agent_runtime \
  --project "YOUR_GCP_PROJECT_ID" \
  --region "us-central1" \
  --framework google-adk \
  --env-vars "GOOGLE_GENAI_USE_VERTEXAI=true,GOOGLE_CLOUD_LOCATION=global,SECRET_BACKEND=secret_manager,OTEL_EXPORTER=gcp,ENABLE_CLOUD_DLP=true,ENABLE_MODEL_ARMOR=true,MODEL_ARMOR_TEMPLATE_ID=starlight-math-dev-youth-safety" \
  --secrets "DATABASE_URL=starlight-math-dev-database-url:latest"

# Check deployment status or list deployments
agents-cli deploy --status
agents-cli deploy --list
```

> **Note on Gemini 3 model location:** Set `GOOGLE_CLOUD_LOCATION=global` for Gemini 3.x model calls on Vertex AI, while keeping `AGENT_ENGINE_LOCATION` (and `--region`) set to a regional endpoint such as `us-central1`.

---

## 4. Deploy with the ADK CLI (`adk deploy agent_engine`)

```bash
uv run adk deploy agent_engine \
  --project "YOUR_GCP_PROJECT_ID" \
  --region "us-central1" \
  --display_name "starlight-math-dev" \
  --description "Starlight Clue Club — Grades 6-8 math mystery agent" \
  --service_account "starlight-math-dev-sa@YOUR_GCP_PROJECT_ID.iam.gserviceaccount.com" \
  --agent_engine_config_file "deployment/agent_engine_config.json" \
  --otel_to_cloud \
  --update_if_exists \
  math_mystery_agent
```

To use managed Vertex AI Agent Engine Sessions and Memory Bank in production, set:

```dotenv
SESSION_BACKEND=vertex_ai
MEMORY_BACKEND=vertex_ai
AGENT_ENGINE_ID=<your-deployed-reasoning-engine-id>
AGENT_ENGINE_LOCATION=us-central1
ENABLE_CONTEXT_CACHING=true
```

---

## 5. Container Build (Optional)

```bash
docker build -t us-central1-docker.pkg.dev/YOUR_GCP_PROJECT_ID/starlight-math-dev-images/agent:latest .
```

The `Dockerfile` runs as a non-root user (`uid 10001`), installs dependencies via `uv sync --no-dev --extra gcp`, and exposes `adk api_server` on port `8080`.

---

## 6. Automated CI/CD (GitHub Actions)

- **`.github/workflows/ci.yml`** runs automatically on every push/PR to `main`:
  1. `scripts/check_repo_hygiene.py` (secret, forbidden-file, and stray-`print()` scan)
  2. `ruff check` and `ruff format --check`
  3. `mypy` strict untyped-def check
  4. `pytest -m "not live"` with coverage
  5. `starlight-eval --min-pass-rate 1.0` (uploads JSON report artifact)
  6. `terraform fmt -check`, `terraform init -backend=false`, and `terraform validate`
- **`.github/workflows/deploy.yml`** runs on `workflow_dispatch` using **Workload Identity Federation (WIF)** (zero static JSON service-account keys). Configure repository variables (`GCP_PROJECT_ID`, `GCP_REGION`, `AGENT_RUNTIME_SA`) and secrets (`GCP_WIF_PROVIDER`, `GCP_DEPLOY_SA`), then choose `adk` or `agents-cli` as the deployment tool.
