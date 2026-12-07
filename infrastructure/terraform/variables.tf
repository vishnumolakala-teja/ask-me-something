variable "region" {
  type    = string
  default = "us-east-1"
}

variable "subnet_id" {
  description = "Existing private subnet with approved HTTPS egress for SSM and artifacts."
  type        = string
}

variable "arm64_ami_id" {
  description = "Reviewed ARM64 AMI with a running current SSM agent."
  type        = string
}

variable "https_egress_cidr" {
  description = "Network CIDR that can reach required HTTPS services."
  type        = string
}
