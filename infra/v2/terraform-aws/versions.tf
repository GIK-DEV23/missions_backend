terraform {
  required_version = ">= 1.5.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
    local = {
      source  = "hashicorp/local"
      version = "~> 2.5"
    }
  }
}

# Signs in with the named AWS CLI profile (`aws login --profile <name>`).
provider "aws" {
  profile = var.aws_profile
  region  = var.region

  # Every resource is tagged, to tell it apart from other projects in the
  # same account and to find it for cost reports or clean-up.
  default_tags {
    tags = {
      Project   = "gik"
      Purpose   = "fallback-until-oracle"
      ManagedBy = "terraform:missions_backend/infra/v2/terraform-aws"
    }
  }
}
