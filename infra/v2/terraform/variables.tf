# ---------------------------------------------------------------------------
# Account / location
# ---------------------------------------------------------------------------
variable "tenancy_ocid" {
  type        = string
  description = "Your tenancy's OCID (Profile menu -> Tenancy -> OCID). Also in ~/.oci/config."
}

variable "region" {
  type        = string
  description = "OCI region identifier, e.g. af-johannesburg-1, uk-london-1. Must be your home region for Always Free resources."
}

variable "oci_config_profile" {
  type        = string
  description = "Profile name in ~/.oci/config to authenticate with."
  default     = "DEFAULT"
}

variable "availability_domain_index" {
  type        = number
  description = "Which availability domain (0-based) to place the VM in. If you get 'Out of host capacity', try another index (regions have 1 or 3 ADs)."
  default     = 0
}

# ---------------------------------------------------------------------------
# Naming / compartment
# ---------------------------------------------------------------------------
variable "project_name" {
  type        = string
  description = "Prefix for every resource name."
  default     = "gik"
}

variable "compartment_ocid" {
  type        = string
  description = "Existing compartment to deploy into. Leave empty to create a new '<project_name>' compartment under the tenancy root."
  default     = ""
}

# ---------------------------------------------------------------------------
# Network
# ---------------------------------------------------------------------------
variable "vcn_cidr" {
  type        = string
  description = "Address range of the virtual cloud network."
  default     = "10.0.0.0/16"
}

variable "public_subnet_cidr" {
  type        = string
  description = "Address range of the public subnet the VM lives in."
  default     = "10.0.1.0/24"
}

variable "reserved_public_ip" {
  type        = bool
  description = "true: a reserved IP owned by the account; it survives reboots and the VM being deleted/rebuilt, so DNS never needs updating (Always Free includes 2). false: ephemeral IP, released if the VM is deleted."
  default     = true
}

variable "allowed_ssh_cidrs" {
  type        = list(string)
  description = "CIDRs allowed to reach SSH (22). Use your own IP as [\"x.x.x.x/32\"]. GitHub Actions deploys over SSH too, so if you lock this down, the deploy workflow needs another route (see README)."
  default     = ["0.0.0.0/0"]
}

# ---------------------------------------------------------------------------
# Compute
# ---------------------------------------------------------------------------
variable "instance_shape" {
  type        = string
  description = "VM shape. Always Free: VM.Standard.A1.Flex (Ampere ARM, up to 4 OCPU / 24 GB in total) or VM.Standard.E2.1.Micro (AMD x86, 1 OCPU / 1 GB, fallback when A1 has no capacity). Paid: VM.Standard.E5.Flex (AMD x86)."
  default     = "VM.Standard.A1.Flex"
}

variable "instance_ocpus" {
  type        = number
  description = "OCPUs for a Flex shape. One OCPU = one physical core (2 vCPUs on x86, 1 on ARM). Always Free total across all A1 VMs: 4."
  default     = 1
}

variable "instance_memory_gb" {
  type        = number
  description = "Memory in GB for a Flex shape. Always Free total across all A1 VMs: 24."
  default     = 6
}

variable "boot_volume_size_gb" {
  type        = number
  description = "Boot disk size: OS only, app data lives on the data volume. Minimum 50. Always Free includes 200 GB of block storage in total (boot + data)."
  default     = 50
}

variable "data_volume_size_gb" {
  type        = number
  description = "Data volume for Postgres, uploads (media), Docker and local backups. Survives the VM being rebuilt. Can be grown later without downtime."
  default     = 50
}

# ---------------------------------------------------------------------------
# Backups (Object Storage)
# ---------------------------------------------------------------------------
variable "backup_bucket_name" {
  type        = string
  description = "Object Storage bucket for offsite copies of database dumps and uploads."
  default     = "gik-backups"
}

variable "db_backup_retention_days" {
  type        = number
  description = "Days to keep each database dump in the bucket. Uploads (media/) are kept until deleted."
  default     = 30
}

variable "fault_domain" {
  type        = string
  description = "Fault domain (FAULT-DOMAIN-1/2/3) to place the VM in. Empty lets Oracle choose; naming one can help when capacity is short."
  default     = ""
}

variable "ubuntu_version" {
  type        = string
  description = "Canonical Ubuntu release to boot. The Ansible roles target Ubuntu."
  default     = "24.04"
}

variable "ssh_public_key_path" {
  type        = string
  description = "Public key installed for the image's default 'ubuntu' user. Ansible connects with its private half."
  default     = "~/.ssh/id_ed25519.pub"
}
