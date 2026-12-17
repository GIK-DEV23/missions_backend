locals {
  compartment_id = var.compartment_ocid != "" ? var.compartment_ocid : oci_identity_compartment.project[0].id
  name           = var.project_name
}

# ---------------------------------------------------------------------------
# Compartment: a folder that groups this project's resources, so they are easy
# to find, bill and delete, and are kept apart from anything else in the
# tenancy.
# ---------------------------------------------------------------------------
resource "oci_identity_compartment" "project" {
  count = var.compartment_ocid == "" ? 1 : 0

  compartment_id = var.tenancy_ocid # parent: the tenancy root
  name           = local.name
  description    = "GIK missions platform"

  # false: `terraform destroy` forgets the compartment instead of deleting it.
  # Deleting a compartment is slow and it must be empty; do it by hand in the
  # console if you ever need to.
  enable_delete = false
}

data "oci_identity_availability_domains" "ads" {
  compartment_id = var.tenancy_ocid
}
