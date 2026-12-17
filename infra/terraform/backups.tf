# ---------------------------------------------------------------------------
# Offsite backups: a private Object Storage bucket the VM can write to.
# ---------------------------------------------------------------------------
data "oci_objectstorage_namespace" "ns" {
  compartment_id = var.tenancy_ocid
}

resource "oci_objectstorage_bucket" "backups" {
  compartment_id = local.compartment_id
  namespace      = data.oci_objectstorage_namespace.ns.namespace
  name           = var.backup_bucket_name
  access_type    = "NoPublicAccess"
  storage_tier   = "Standard"
}

# Delete database dumps after N days. Uploads under media/ are kept.
resource "oci_objectstorage_object_lifecycle_policy" "backups" {
  namespace = data.oci_objectstorage_namespace.ns.namespace
  bucket    = oci_objectstorage_bucket.backups.name

  rules {
    name        = "expire-db-dumps"
    action      = "DELETE"
    is_enabled  = true
    time_amount = var.db_backup_retention_days
    time_unit   = "DAYS"
    target      = "objects"

    object_name_filter {
      inclusion_prefixes = ["db/"]
    }
  }

  # Object Storage needs permission to delete objects for lifecycle rules.
  depends_on = [oci_identity_policy.objectstorage_lifecycle]
}

# ---------------------------------------------------------------------------
# Permissions. OCI denies everything by default; policies grant access.
#
# "Instance principal": the VM itself is the identity, so no API key is
# stored on the server. The dynamic group says "this VM", the policy says
# what it may do.
# ---------------------------------------------------------------------------
resource "oci_identity_dynamic_group" "app" {
  compartment_id = var.tenancy_ocid # dynamic groups always live at the root
  name           = "${local.name}-app-servers"
  description    = "The GIK app VM, so it can write backups"
  matching_rule  = "instance.id = '${oci_core_instance.app.id}'"
}

resource "oci_identity_policy" "app_backups" {
  compartment_id = local.compartment_id
  name           = "${local.name}-app-backups"
  description    = "Let the GIK app VM write to the backup bucket"
  statements = [
    "Allow dynamic-group ${oci_identity_dynamic_group.app.name} to read buckets in compartment id ${local.compartment_id} where target.bucket.name = '${var.backup_bucket_name}'",
    "Allow dynamic-group ${oci_identity_dynamic_group.app.name} to manage objects in compartment id ${local.compartment_id} where target.bucket.name = '${var.backup_bucket_name}'",
  ]
}

resource "oci_identity_policy" "objectstorage_lifecycle" {
  compartment_id = local.compartment_id
  name           = "${local.name}-objectstorage-lifecycle"
  description    = "Let Object Storage apply lifecycle rules (expire old dumps)"
  statements = [
    "Allow service objectstorage-${var.region} to manage object-family in compartment id ${local.compartment_id}",
  ]
}
