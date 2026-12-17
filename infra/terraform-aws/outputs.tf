output "public_ip" {
  description = "Point the domain's A records (@ and www) here while AWS is the live server."
  value       = aws_eip.app.public_ip
}

output "ssh_command" {
  value = "ssh ubuntu@${aws_eip.app.public_ip}"
}

output "ami_name" {
  value = data.aws_ami.ubuntu.name
}

output "monthly_cost_estimate" {
  value = "${var.instance_type} + 1 public IPv4 + ${var.root_volume_gb} GB gp3: roughly $11/month (t4g.micro, eu-central-1), paid from free-plan credits"
}
