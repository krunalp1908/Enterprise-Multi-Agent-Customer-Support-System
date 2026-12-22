# CI/CD Deployment Guide

This guide covers the repository's GitHub Actions pipeline, Amazon ECR, and the EC2 self-hosted deployment runner. It includes the setup and troubleshooting steps used while bringing up this deployment.

## Deployment flow

The [workflow](../.github/workflows/workflows.yaml) runs on pull requests and pushes to `main` or `master`:

1. GitHub-hosted runner checks out the code, installs the locked Python dependencies, runs `unittest`, and builds the Docker image.
2. For a push or manual run on `main` or `master`, GitHub assumes an AWS role using OIDC and pushes the image to ECR.
3. A self-hosted runner on EC2 pulls the exact image tag, starts the container with `/etc/enterprise-multi-agent/.env`, checks `http://127.0.0.1:8000/health`, and restores the previous image if the new container fails to start or become healthy.

Pull requests run tests and the image build, but do not publish or deploy. The EC2 runner is only used by the deployment job.

## AWS and ECR values for this repository

The configured ECR registry and repository are:

```text
867344470067.dkr.ecr.us-east-1.amazonaws.com/enterprise-multi-agent
```

The ECR **repository ARN** used in IAM policies is:

```text
arn:aws:ecr:us-east-1:867344470067:repository/enterprise-multi-agent
```

The registry URL and repository ARN are different values. The workflow gets the registry URL from the ECR login action.

## GitHub Actions variables and secret

In GitHub, open **Settings → Secrets and variables → Actions** and create:

| Type | Name | Value |
|---|---|---|
| Repository variable | `AWS_REGION` | `us-east-1` |
| Repository variable | `ECR_REPOSITORY` | `enterprise-multi-agent` |
| Repository secret | `AWS_ROLE_ARN` | ARN of the GitHub OIDC role allowed to push to this ECR repository |

The application's `DATABASE_URL`, Pinecone key, chat key, and reviewer key are **not** read from GitHub Actions secrets by this workflow. They belong in the EC2 runtime environment file described below. Do not put AWS access keys in GitHub; this workflow uses OIDC.

## IAM roles

Use two separate roles:

- **GitHub OIDC role:** assumed by the GitHub-hosted build job to push images.
- **EC2 instance role:** attached to the EC2 instance; used by the runner to pull images and by the application to invoke Bedrock.

### GitHub OIDC role

1. In **IAM → Identity providers**, add an OpenID Connect provider with provider URL `https://token.actions.githubusercontent.com` and audience `sts.amazonaws.com` if one does not already exist in the AWS account.
2. Create an IAM role with a web-identity trust relationship for that provider.
3. Restrict the trust relationship to this repository and only the deployment branches. This repository uses GitHub's ID-based default subject format: the owner ID follows the owner name, and the repository ID follows the repository name. This example allows pushes/manual runs on `main` and `master`:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Principal": {
        "Federated": "arn:aws:iam::867344470067:oidc-provider/token.actions.githubusercontent.com"
      },
      "Action": "sts:AssumeRoleWithWebIdentity",
      "Condition": {
        "StringEquals": {
          "token.actions.githubusercontent.com:aud": "sts.amazonaws.com"
        },
        "StringLike": {
          "token.actions.githubusercontent.com:sub": [
            "repo:krunalp1908@157247364/Enterprise-Multi-Agent-Customer-Support-System@1503046628:ref:refs/heads/main",
            "repo:krunalp1908@157247364/Enterprise-Multi-Agent-Customer-Support-System@1503046628:ref:refs/heads/master"
          ]
        }
      }
    }
  ]
}
```

The broader subject pattern `repo:krunalp1908@157247364/Enterprise-Multi-Agent-Customer-Support-System@1503046628:*` matches every ref/context in the repository. Avoid that wildcard when branch-scoped trust is sufficient. If the repository is transferred or recreated, update the owner and repository IDs in the trust policy.

4. Attach a policy that grants ECR push permissions only to the repository. `GetAuthorizationToken` must use `"Resource": "*"`, while the upload actions can be scoped to the repository ARN:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "AuthenticateToECR",
      "Effect": "Allow",
      "Action": "ecr:GetAuthorizationToken",
      "Resource": "*"
    },
    {
      "Sid": "PushSupportImage",
      "Effect": "Allow",
      "Action": [
        "ecr:BatchCheckLayerAvailability",
        "ecr:CompleteLayerUpload",
        "ecr:InitiateLayerUpload",
        "ecr:PutImage",
        "ecr:UploadLayerPart"
      ],
      "Resource": "arn:aws:ecr:us-east-1:867344470067:repository/enterprise-multi-agent"
    }
  ]
}
```

5. Save the role ARN in the GitHub secret `AWS_ROLE_ARN`. Do not use `AdministratorAccess` for this role.

### EC2 instance role

Create a role trusted by the **EC2** service and attach it to the instance as its IAM instance profile. It needs:

- ECR authentication and pull-only access to the repository.
- `bedrock:InvokeModel` for the Nova Lite chat model and Titan embedding model.
- Optionally, the AWS-managed `AmazonSSMManagedInstanceCore` policy if using Systems Manager Session Manager to administer the instance.

Example inline policy:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "AuthenticateToECR",
      "Effect": "Allow",
      "Action": "ecr:GetAuthorizationToken",
      "Resource": "*"
    },
    {
      "Sid": "PullSupportImage",
      "Effect": "Allow",
      "Action": [
        "ecr:BatchCheckLayerAvailability",
        "ecr:GetDownloadUrlForLayer",
        "ecr:BatchGetImage"
      ],
      "Resource": "arn:aws:ecr:us-east-1:867344470067:repository/enterprise-multi-agent"
    },
    {
      "Sid": "InvokeSupportModels",
      "Effect": "Allow",
      "Action": "bedrock:InvokeModel",
      "Resource": [
        "arn:aws:bedrock:us-east-1::foundation-model/amazon.nova-lite-v1:0",
        "arn:aws:bedrock:us-east-1::foundation-model/amazon.titan-embed-text-v2:0"
      ]
    }
  ]
}
```

The model ARNs must match the app's configured model IDs and AWS region. Confirm model availability for the AWS account in Bedrock. When using this role, leave `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, and `AWS_SESSION_TOKEN` unset in the EC2 app environment.

## EC2 instance configuration

Recommended starting point for a demo or light workload:

| Setting | Recommendation |
|---|---|
| Region | `us-east-1`, matching ECR and the configured Bedrock region |
| Name tag | `enterprise-multi-agent-ec2-runner` |
| AMI | Amazon Linux 2023, 64-bit x86_64 |
| Instance type | `t3.large` (2 vCPU, 8 GiB RAM) |
| Root disk | 50 GiB encrypted gp3 EBS volume |
| IAM instance profile | EC2 role described above |
| Metadata | Require IMDSv2; use response hop limit 2 if the app container must reach the instance profile |

The workflow deploys Docker containers and old image layers can accumulate. Monitor free disk space and remove unused images deliberately. The application does not need a local database volume; PostgreSQL is external.

For a simple setup, place the instance in a subnet with outbound internet connectivity. A private subnet needs NAT or suitable VPC endpoints for AWS services, plus outbound access to GitHub, Hugging Face, Pinecone, and the PostgreSQL host. ECR image layers are downloaded from S3, so restricted egress also needs HTTPS access to S3 or an S3 gateway endpoint.

### Launch the EC2 instance

In **EC2 → Instances → Launch instance**:

1. Set the name tag to `enterprise-multi-agent-ec2-runner`.
2. Choose Amazon Linux 2023 **x86_64**. Do not choose an ARM/Graviton AMI; the workflow requires the `x64` runner label.
3. Select `t3.large` for a demo or light workload.
4. Select an existing key pair if you plan to SSH. You can omit the key pair if you will use Session Manager and have configured its role and network prerequisites.
5. Choose a subnet with outbound internet access and assign a public IP only if needed for your access design. Select the EC2 instance role under **Advanced details → IAM instance profile**.
6. Configure the 50 GiB encrypted gp3 root volume and security group described above.
7. Under metadata options, require IMDSv2. Set the response hop limit to 2 if the Dockerized app must obtain AWS credentials from the instance profile.
8. Launch and wait for both EC2 status checks to pass.

For an existing instance, attach the role through **Actions → Security → Modify IAM role**. Attaching an instance profile does not require recreating the instance.

After connecting, verify the OS, architecture, instance profile, and installed tools:

```bash
cat /etc/os-release
uname -m
aws sts get-caller-identity
docker --version
```

`uname -m` should report `x86_64`, and the AWS identity should be the expected EC2 role.

### Security group

Security groups are stateful. Keep inbound access minimal:

| Use | Inbound rule |
|---|---|
| SSH administration, if needed | TCP 22 from your current public IP `/32` only |
| Temporary direct demo | TCP 8000 from your trusted IP `/32` only |
| Production behind an ALB | TCP 8000 from the ALB's security group only; allow TCP 443 on the ALB security group from intended users |
| Session Manager administration | No inbound SSH rule required |

Do not open SSH or app port 8000 to `0.0.0.0/0`. This demo uses shared browser API keys and is not a production identity system. Use TLS and proper customer authentication before exposing it publicly. Default outbound access is easiest initially; if restricting egress, allow HTTPS to GitHub, ECR, Bedrock, Hugging Face, Pinecone, and S3, plus the database port.

### SSH and Session Manager

For Windows PowerShell, use the full path to the PEM file:

```powershell
$key = Join-Path $env:USERPROFILE "Downloads\Atlas.pem"
ssh -i $key ec2-user@<instance-public-dns>
```

Amazon Linux uses `ec2-user`; Ubuntu uses `ubuntu`. If Windows OpenSSH reports that the private key permissions are too open, restrict the file ACL from PowerShell:

```powershell
$key = Join-Path $env:USERPROFILE "Downloads\Atlas.pem"
icacls $key /inheritance:r
icacls $key /grant:r "$($env:USERNAME):(R)"
```

Git Bash `chmod 400` can fail on Windows ACL-managed files; use `icacls` instead. If SSH reaches the host but reports `Permission denied (publickey...)`, verify the EC2 **Key pair name** and AMI username. A matching filename alone does not prove the PEM is the corresponding private key. If the instance shows key pair `Atlas` and username `ec2-user` but rejects the offered key, the local PEM may not be the original private key or the instance's authorized keys may have changed. AWS cannot re-download the original private key. Use Session Manager or EC2 Instance Connect if configured, or replace a new/empty instance with one launched using the correct key. Messages about missing local SSH config or `.pub` sidecar files are usually not the cause.

## EC2 runtime environment

Create the file at the exact path used by the workflow:

```bash
sudo install -d -o ec2-user -g ec2-user -m 700 /etc/enterprise-multi-agent
sudo -u ec2-user nano /etc/enterprise-multi-agent/.env
sudo chmod 600 /etc/enterprise-multi-agent/.env
```

The file uses Docker env-file syntax: one `NAME=value` per line, no `export`, and no spaces around `=`. Include the actual values for at least:

```dotenv
AWS_REGION=us-east-1
DATABASE_URL=postgresql://<user>:<url-encoded-password>@<host>:5432/<database>
PINECONE_API_KEY=<your-pinecone-key>
PINECONE_INDEX=enterprise-multi-agent
PINECONE_CLOUD=aws
PINECONE_REGION=us-east-1
CHAT_API_KEY=<long-random-chat-key>
REVIEWER_API_KEY=<different-long-random-reviewer-key>
ENABLE_NEMO=true
```

Do not leave the placeholder values in place. URL-encode special characters in the PostgreSQL username or password. The app requires SSL for PostgreSQL connections. The database must accept connections from EC2 and be reachable on its configured port.

`BEDROCK_CHAT_MODEL` and `BEDROCK_EMBED_MODEL` default to `amazon.nova-lite-v1:0` and `amazon.titan-embed-text-v2:0`. `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, and `AWS_SESSION_TOKEN` should remain unset when using the EC2 role. Set `OTEL_EXPORTER_OTLP_ENDPOINT` only if a reachable collector is configured; `localhost` inside the container refers to the container itself.

The chat and reviewer keys in this file must match the values entered in the browser's settings dialog. They are not GitHub Actions secrets in the current workflow.

Check that `DATABASE_URL` exists without printing its value:

```bash
sudo grep -qE '^DATABASE_URL=postgres(ql)?://' /etc/enterprise-multi-agent/.env \
  && echo "DATABASE_URL is set" \
  || echo "DATABASE_URL is missing or malformed"
```

## Install and register the self-hosted runner

1. Install and start Docker and runner prerequisites on Amazon Linux. Check `aws --version`; if AWS CLI v2 is absent, install it with `sudo dnf install -y awscli-2`.

```bash
sudo dnf install -y docker curl git
sudo systemctl enable --now docker
sudo usermod -aG docker ec2-user
```

2. Log out and reconnect so the group membership takes effect. Verify with `id` and `docker info`. Docker-group membership is effectively root access; only trusted users and workflows should use this runner.
3. Verify the instance profile and ECR login:

```bash
aws sts get-caller-identity
aws ecr get-login-password --region us-east-1 \
  | docker login --username AWS --password-stdin 867344470067.dkr.ecr.us-east-1.amazonaws.com
```

The AWS identity output should be the EC2 role, not a developer's long-lived IAM user.

4. In GitHub, open **Settings → Actions → Runners → New self-hosted runner**, choose **Linux x64**, and follow the displayed download/configuration instructions. Use the generated short-lived registration token only in the instance terminal; never commit or share it. Set a runner name such as `enterprise-multi-agent-ec2-runner` and add the custom label `ec2`. The default labels `self-hosted`, `linux`, and `x64` are also required.
5. From the runner installation directory, install and start it as a service under `ec2-user`:

```bash
sudo ./svc.sh install ec2-user
sudo ./svc.sh start
sudo ./svc.sh status
```

The runner should appear as **Idle** in GitHub. If `docker` works in an SSH shell but the runner service gets a Docker socket permission error, restart it from the runner installation directory after changing `ec2-user`'s Docker group membership:

```bash
sudo ./svc.sh stop
sudo ./svc.sh start
```

## Deploy and verify

- Push to `main` or `master`, or manually run the workflow on one of those branches. A manual run on another branch does not publish or deploy.
- The ECR image tag contains the commit SHA, workflow run ID, and run attempt. This creates a unique tag for immutable ECR repositories and avoids overwriting tags on reruns.
- The workflow intentionally does not push `latest`. If the repository contains an old immutable `latest` tag from an earlier workflow, it can remain there; the current workflow does not use it.
- Deployment starts the new container on port 8000 and retries `/health` 30 times with a 3-second interval. If it fails, the workflow restores the previously running image.
- After a successful deployment, check the GitHub job and, from EC2, use `sudo docker ps` and `curl -i http://127.0.0.1:8000/health`.

## Troubleshooting

### ECR rejects `latest` or an existing tag as immutable

ECR tag immutability prevents overwriting an existing tag. The current workflow publishes only a unique commit/run/attempt tag and deploys that exact tag; it does not update `latest`. Commit and push the updated workflow before rerunning. A previous immutable `latest` tag need not be deleted.

### Deployment says the new container never became healthy

This means ECR login and pull may have succeeded, but the app didn't become ready before the workflow's health-check timeout. The workflow removes the failed container after attempting rollback, so its logs may not remain. Look at the exact `IMAGE_TAG` printed in the deployment job and run that image locally on EC2 using a loopback-only debug port:

```bash
IMAGE=867344470067.dkr.ecr.us-east-1.amazonaws.com/enterprise-multi-agent:<IMAGE_TAG_FROM_JOB>

sudo docker run -d --name enterprise-multi-agent-debug \
  --publish 127.0.0.1:8001:8000 \
  --env-file /etc/enterprise-multi-agent/.env \
  "$IMAGE"

sleep 10
sudo docker inspect --format='status={{.State.Status}} exit={{.State.ExitCode}} oom={{.State.OOMKilled}} error={{.State.Error}}' enterprise-multi-agent-debug
sudo docker logs --tail 200 enterprise-multi-agent-debug
curl -i --max-time 5 http://127.0.0.1:8001/health
```

The debug container uses port 8001 bound only to localhost so it won't conflict with the deployed app on port 8000 or expose a new public port. Capture the logs before removing it:

```bash
sudo docker rm -f enterprise-multi-agent-debug
```

Never paste `.env` contents into GitHub logs or chat. Redact credentials, passwords, API keys, and full connection strings before sharing error output.

### Startup fails with `DATABASE_URL is not set`

The workflow only checks that `/etc/enterprise-multi-agent/.env` is readable; it does not validate its contents. Add a non-empty `DATABASE_URL=postgresql://...` line to that file using the exact variable name and syntax above. Ensure EC2 can reach the PostgreSQL host and that the URL credentials are valid. The app's startup calls `db.init()` before serving health checks. After correcting the file, rerun the failed deployment job; no image rebuild is needed for an EC2-only environment change.

### Chat shows a generic internal error after the app is healthy

Check the app container logs around the request:

```bash
sudo docker logs --since 15m --tail 200 enterprise-multi-agent
```

A successful `/health` check proves the app initialized and PostgreSQL responds, but chat also uses NeMo Guardrails, Bedrock, and sometimes Pinecone. A plain “Hello” invokes the answer agent and Bedrock. Match the browser Chat API key with `CHAT_API_KEY` in the EC2 env file; confirm the instance role can invoke the configured Bedrock model and that `PINECONE_API_KEY` is configured. Do not infer success from HTTP 200 alone; read the application logs for a failed NeMo action or model invocation.

### Logs show FastEmbed/Hugging Face cache errors under `/nonexistent`

The container runs as a non-root `app` user. If its home resolves to `/nonexistent`, NeMo/FastEmbed cannot download/cache its local intent model and can fail on the first chat request. The Dockerfile sets `HOME=/home/app`, `XDG_CACHE_HOME`, and `HF_HOME` to a writable directory owned by `app`. Deploy an image built with that Dockerfile change. The EC2 host/container also needs outbound HTTPS access to download public Hugging Face model files. A warning about unauthenticated Hugging Face requests is not by itself an error; a token is not required for public models unless rate limits become a problem.

### Docker reports permission denied for `/var/run/docker.sock`

The shell user or runner service lacks Docker socket access. For immediate inspection, prefix Docker commands with `sudo`. For persistent access, add the runner user to the Docker group and reconnect:

```bash
sudo usermod -aG docker ec2-user
```

Restart the GitHub runner service after the group change so it acquires the updated group membership. Docker-group membership is highly privileged.

### SSH reports the PEM is missing or `Permission denied (publickey...)`

- `Identity file ... not accessible` means the path is wrong; use the full Windows path.
- Git Bash `chmod 400` can fail against Windows ACLs. Use the PowerShell `icacls` commands in the SSH section.
- If the server rejects the offered key, check the instance key-pair assignment and AMI username. Even if the displayed pair name is `Atlas`, the local PEM must be the matching original private key. Use Session Manager or EC2 Instance Connect if the key doesn't authenticate; AWS cannot retrieve the private key again.

## Security notes

- Never commit `.env`, PEM files, GitHub registration tokens, AWS credentials, or application API keys.
- Restrict the GitHub OIDC role trust to this repository and deployment branches. Keep fork pull requests off the EC2 self-hosted runner.
- Use the EC2 instance profile rather than long-lived AWS keys. Add only ECR pull, required Bedrock model invocation, and optional Systems Manager permissions.
- The browser's shared API keys are suitable only for trusted demos. Use HTTPS and proper identity/authorization before public exposure.
