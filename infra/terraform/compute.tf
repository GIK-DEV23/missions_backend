# Newest Canonical Ubuntu image that runs on the chosen shape. Filtering by
# shape picks the aarch64 build for A1 (ARM) and the x86_64 one for E-series.
data "oci_core_images" "ubuntu" {
  # Platform images are public; looking them up from the tenancy lets `plan`
  # show the image before the compartment exists.
  compartment_id           = var.tenancy_ocid
  operating_system         = "Canonical Ubuntu"
  operating_system_version = var.ubuntu_version
  shape                    = var.instance_shape
  sort_by                  = "TIMECREATED"
  sort_order               = "DESC"
}

resource "oci_core_instance" "app" {
  compartment_id      = local.compartment_id
  availability_domain = data.oci_identity_availability_domains.ads.availability_domains[var.availability_domain_index].name
  display_name        = "${local.name}-app"
  shape               = var.instance_shape
  fault_domain        = var.fault_domain != "" ? var.fault_domain : null

  # Only "Flex" shapes take a CPU/memory size; fixed shapes such as the free
  # VM.Standard.E2.1.Micro come with theirs.
  dynamic "shape_config" {
    for_each = strcontains(var.instance_shape, "Flex") ? [1] : []
    content {
      ocpus         = var.instance_ocpus
      memory_in_gbs = var.instance_memory_gb
    }
  }

  source_details {
    source_type             = "image"
    source_id               = data.oci_core_images.ubuntu.images[0].id
    boot_volume_size_in_gbs = var.boot_volume_size_gb
  }

  create_vnic_details {
    subnet_id = oci_core_subnet.public.id
    # Ephemeral IP: kept across reboots and stop/start, changes only if the VM
    # is replaced. With reserved_public_ip = true a reserved IP (below) is
    # attached instead, which also survives replacement.
    assign_public_ip = !var.reserved_public_ip
    hostname_label   = "app"
  }

  metadata = {
    ssh_authorized_keys = trimspace(file(pathexpand(var.ssh_public_key_path)))
  }

  # Delete the boot disk with the VM on `terraform destroy`.
  preserve_boot_volume = false

  lifecycle {
    # Canonical publishes new images every few weeks. Without this, each new
    # image would make Terraform want to rebuild the server (wiping it).
    # OS updates are applied in place by Ansible instead.
    ignore_changes = [source_details[0].source_id]
  }
}

# ---------------------------------------------------------------------------
# Optional reserved public IP (reserved_public_ip = true), attached to the
# VM's primary private IP.
# ---------------------------------------------------------------------------
data "oci_core_vnic_attachments" "app" {
  count          = var.reserved_public_ip ? 1 : 0
  compartment_id = local.compartment_id
  instance_id    = oci_core_instance.app.id
}

data "oci_core_private_ips" "app" {
  count   = var.reserved_public_ip ? 1 : 0
  vnic_id = data.oci_core_vnic_attachments.app[0].vnic_attachments[0].vnic_id
}

resource "oci_core_public_ip" "app" {
  count          = var.reserved_public_ip ? 1 : 0
  compartment_id = local.compartment_id
  display_name   = "${local.name}-app-ip"
  lifetime       = "RESERVED"
  private_ip_id  = data.oci_core_private_ips.app[0].private_ips[0].id

  lifecycle {
    # The domain's DNS points here. `terraform destroy` fails instead of
    # releasing it; a rebuilt server gets this same IP attached.
    prevent_destroy = true
  }
}

locals {
  public_ip = var.reserved_public_ip ? oci_core_public_ip.app[0].ip_address : oci_core_instance.app.public_ip
}

# ---------------------------------------------------------------------------
# Data volume: Postgres, uploads, Docker and local backups live here, not on
# the boot disk, so rebuilding or replacing the VM never touches them.
# ---------------------------------------------------------------------------
resource "oci_core_volume" "data" {
  compartment_id      = local.compartment_id
  availability_domain = oci_core_instance.app.availability_domain
  display_name        = "${local.name}-data"
  size_in_gbs         = var.data_volume_size_gb

  lifecycle {
    # `terraform destroy` (or a change that would replace this volume) fails
    # instead of deleting production data. To really delete it, remove this
    # line first.
    prevent_destroy = true
  }
}

resource "oci_core_volume_attachment" "data" {
  attachment_type = "paravirtualized" # no iSCSI commands needed on the VM
  instance_id     = oci_core_instance.app.id
  volume_id       = oci_core_volume.data.id
  # Stable path on the VM; Ansible formats and mounts it.
  device = "/dev/oracleoci/oraclevdb"
}

# ---------------------------------------------------------------------------
# Hand the address to Ansible.
# ---------------------------------------------------------------------------
resource "local_file" "ansible_inventory" {
  filename        = "${path.module}/../ansible/inventory/hosts.ini"
  file_permission = "0644"
  content = templatefile("${path.module}/inventory.tftpl", {
    host            = local.public_ip
    ssh_private_key = trimsuffix(pathexpand(var.ssh_public_key_path), ".pub")
    data_device     = oci_core_volume_attachment.data.device
    backup_bucket   = oci_objectstorage_bucket.backups.name
    os_namespace    = data.oci_objectstorage_namespace.ns.namespace
  })
}
