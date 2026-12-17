terraform {
  required_version = ">= 1.5.0"

  required_providers {
    oci = {
      source = "oracle/oci"
      # 10.x is a fresh major release; stay on 9.x until it has settled.
      version = ">= 9.16.0, < 10.0.0"
    }
    local = {
      source  = "hashicorp/local"
      version = "~> 2.5"
    }
  }

  # State is local for now (terraform/terraform.tfstate, gitignored).
  # Back it up, or move it to an OCI Object Storage bucket once more than one
  # person runs Terraform. See infra/v2/README.md, "Remote state".
}

# Authenticates with the API key in ~/.oci/config (created by `oci setup config`
# or by pasting the snippet the OCI console shows when you add an API key).
provider "oci" {
  config_file_profile = var.oci_config_profile
  region              = var.region
}
