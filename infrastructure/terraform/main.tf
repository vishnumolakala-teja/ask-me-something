terraform {
  required_version = ">= 1.8"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }
}

provider "aws" {
  region = var.region
  default_tags {
    tags = { Project = "rag-knowledge-platform", Environment = "demo" }
  }
}

data "aws_subnet" "private" {
  id = var.subnet_id
}

resource "aws_security_group" "demo" {
  name_prefix = "rag-demo-"
  description = "Private RAG demonstration host with zero inbound rules"
  vpc_id      = data.aws_subnet.private.vpc_id
}

resource "aws_vpc_security_group_egress_rule" "https" {
  security_group_id = aws_security_group.demo.id
  cidr_ipv4         = var.https_egress_cidr
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
}

resource "aws_iam_role" "ssm" {
  name_prefix = "rag-demo-ssm-"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect = "Allow", Action = "sts:AssumeRole", Principal = { Service = "ec2.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role_policy" "session" {
  name = "session-manager"
  role = aws_iam_role.ssm.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect = "Allow"
      Action = [
        "ssm:UpdateInstanceInformation",
        "ssmmessages:CreateControlChannel", "ssmmessages:CreateDataChannel",
        "ssmmessages:OpenControlChannel", "ssmmessages:OpenDataChannel"
      ]
      Resource = "*"
    }]
  })
}

resource "aws_iam_instance_profile" "demo" {
  name_prefix = "rag-demo-"
  role        = aws_iam_role.ssm.name
}

resource "aws_instance" "demo" {
  ami                         = var.arm64_ami_id
  instance_type               = "t4g.large"
  subnet_id                   = data.aws_subnet.private.id
  associate_public_ip_address = false
  vpc_security_group_ids      = [aws_security_group.demo.id]
  iam_instance_profile        = aws_iam_instance_profile.demo.name

  metadata_options {
    http_endpoint = "enabled"
    http_tokens   = "required"
  }
  credit_specification {
    cpu_credits = "standard"
  }
  root_block_device {
    encrypted             = true
    volume_type           = "gp3"
    volume_size           = 40
    delete_on_termination = true
  }
  tags = { Name = "rag-knowledge-platform-demo" }
}

output "instance_id" {
  value = aws_instance.demo.id
}
