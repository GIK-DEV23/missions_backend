variable "aws_profile" {
  type        = string
  description = "AWS CLI profile to use."
  default     = "syltech"
}

variable "region" {
  type        = string
  description = "AWS region. eu-central-1 (Frankfurt) has lower latency to Kenya than us-east-1 at almost the same price."
  default     = "eu-central-1"
}

variable "name" {
  type        = string
  description = "Prefix for resource names."
  default     = "gik-fallback"
}

variable "instance_type" {
  type        = string
  description = "t4g.micro: ARM, 2 vCPU (burst), 1 GB, ~$6/month. t4g.small doubles RAM to 2 GB for ~$12/month. Both are free-plan eligible."
  default     = "t4g.micro"
}

variable "root_volume_gb" {
  type        = number
  description = "Disk size (gp3, ~$0.08/GB-month). OS + Docker images + swap + data fit in 15 GB for a small deployment."
  default     = 15
}

variable "ssh_public_key_path" {
  type        = string
  description = "Public key for the AMI's `ubuntu` user; Ansible connects with its private half."
  default     = "~/.ssh/id_ed25519.pub"
}

variable "allowed_ssh_cidrs" {
  type        = list(string)
  description = "Who can reach SSH (22). Keys are still required; GitHub Actions deploys over SSH from changing IPs."
  default     = ["0.0.0.0/0"]
}
