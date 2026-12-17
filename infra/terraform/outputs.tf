output "public_ip" {
  description = "Public IP (ephemeral unless reserved_public_ip = true)."
  value       = local.public_ip
}

output "ssh_command" {
  description = "Log in as the image's admin user."
  value       = "ssh ubuntu@${local.public_ip}"
}

output "compartment_id" {
  description = "Compartment holding every resource (pick it in the console's compartment dropdown to see them)."
  value       = local.compartment_id
}

output "image_name" {
  description = "OS image the VM booted from."
  value       = data.oci_core_images.ubuntu.images[0].display_name
}

output "backup_bucket" {
  description = "Object Storage bucket holding offsite database dumps (db/) and uploads (media/)."
  value       = oci_objectstorage_bucket.backups.name
}
