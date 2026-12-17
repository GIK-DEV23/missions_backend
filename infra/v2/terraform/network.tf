# ---------------------------------------------------------------------------
# VCN (virtual cloud network) -> internet gateway -> route table -> public
# subnet. The security list is the cloud-level firewall for the subnet.
# ---------------------------------------------------------------------------
resource "oci_core_vcn" "main" {
  compartment_id = local.compartment_id
  display_name   = "${local.name}-vcn"
  cidr_blocks    = [var.vcn_cidr]
  dns_label      = replace(local.name, "-", "")
}

resource "oci_core_internet_gateway" "main" {
  compartment_id = local.compartment_id
  vcn_id         = oci_core_vcn.main.id
  display_name   = "${local.name}-igw"
  enabled        = true
}

resource "oci_core_route_table" "public" {
  compartment_id = local.compartment_id
  vcn_id         = oci_core_vcn.main.id
  display_name   = "${local.name}-public-rt"

  route_rules {
    destination       = "0.0.0.0/0"
    destination_type  = "CIDR_BLOCK"
    network_entity_id = oci_core_internet_gateway.main.id
  }
}

resource "oci_core_security_list" "public" {
  compartment_id = local.compartment_id
  vcn_id         = oci_core_vcn.main.id
  display_name   = "${local.name}-public-sl"

  egress_security_rules {
    description = "All outbound traffic"
    destination = "0.0.0.0/0"
    protocol    = "all"
  }

  dynamic "ingress_security_rules" {
    for_each = var.allowed_ssh_cidrs
    content {
      description = "SSH"
      protocol    = "6" # TCP
      source      = ingress_security_rules.value
      tcp_options {
        min = 22
        max = 22
      }
    }
  }

  dynamic "ingress_security_rules" {
    for_each = [80, 443]
    content {
      description = "Web ${ingress_security_rules.value}"
      protocol    = "6"
      source      = "0.0.0.0/0"
      tcp_options {
        min = ingress_security_rules.value
        max = ingress_security_rules.value
      }
    }
  }

  # The two ICMP rules OCI puts in its default security list: path-MTU
  # discovery from anywhere, and unreachable messages from inside the VCN.
  ingress_security_rules {
    description = "ICMP fragmentation needed (path MTU discovery)"
    protocol    = "1"
    source      = "0.0.0.0/0"
    icmp_options {
      type = 3
      code = 4
    }
  }

  ingress_security_rules {
    description = "ICMP destination unreachable from inside the VCN"
    protocol    = "1"
    source      = var.vcn_cidr
    icmp_options {
      type = 3
    }
  }

  # Postgres (5435) and Redis (6381) are published by docker-compose.yaml but
  # deliberately NOT opened here.
}

resource "oci_core_subnet" "public" {
  compartment_id    = local.compartment_id
  vcn_id            = oci_core_vcn.main.id
  display_name      = "${local.name}-public-subnet"
  cidr_block        = var.public_subnet_cidr
  dns_label         = "public"
  route_table_id    = oci_core_route_table.public.id
  security_list_ids = [oci_core_security_list.public.id]
}
