# Optional AWS demonstration

The Terraform module is a private single-host demo. It accepts an existing subnet and reviewed ARM64 AMI with Session Manager, creates no public IP or ingress rules, and provisions an encrypted root disk. The instance profile only supports managed sessions. Scope operator IAM to this tagged instance and the approved Session Manager document. The role's channel actions use wildcard resources because the channel service lacks configurable resource ARNs for these actions.

## Estimated us-east-1 cost

Estimate in USD for 730 hours. Check your account pricing before planning changes.

| Resource | Estimate | 730-hour month |
| --- | ---: | ---: |
| Linux on-demand t4g.large | $0.0672/hour | $49.06 |
| 40 GiB gp3, baseline performance | $0.08/GiB-month | $3.20 |
| SSM access, IAM and security group | $0 incremental | $0 |
| Base subtotal | $0.0716/hour equivalent | $52.26 |
| Optional EBS snapshots, 20 GiB billed example | $0.05/GiB-month | $1.00 |

Existing egress infrastructure, VPC endpoints, transfer, snapshots and optional log storage are billed separately where applicable. Standard CPU credits can throttle sustained model inference. ECS with RDS improves failure isolation but adds baseline spend and does not improve CPU inference by itself. The demo reuses private networking and avoids deploying a NAT gateway, load balancer, RDS instance and public IPv4 address.

Sources include the [EC2 on-demand pricing page](https://aws.amazon.com/ec2/pricing/on-demand/), [gp3 prices](https://aws.amazon.com/ebs/general-purpose/), [Systems Manager prices](https://aws.amazon.com/systems-manager/pricing/) and [snapshot pricing examples](https://aws.amazon.com/ebs/pricing/).

## Deployment and recovery

Run `terraform init -backend=false`, `terraform fmt -check` and `terraform validate` locally. Planning requires AWS credentials and the three site-specific inputs. Obtain explicit approval before creating resources. Use an encrypted and access-controlled state backend for shared operation.

Ensure the existing subnet can reach Systems Manager and approved artifact sources over HTTPS. Connect via Session Manager, stage the signed or reviewed project and client artifacts, configure secrets on the host, and run the full profile with Ollama on the instance. For Linux, configure Ollama for the private Compose network or a host-gateway address with firewall rules that restrict access to the backend. Forward port 8501 through Session Manager. Keep the API, database and model endpoint private. Use the PostgreSQL backup runbook and test recovery on a separate instance before relying on the backup.

Before teardown, export and verify backups, inventory retained snapshots and artifacts, review a destroy plan and obtain approval. Root storage is deleted with the instance. Retained snapshots and shared egress can continue billing after the instance is gone. This module needs an existing private network and supplies host infrastructure. Application provisioning, encrypted off-host backups and operational failover are site-specific.
