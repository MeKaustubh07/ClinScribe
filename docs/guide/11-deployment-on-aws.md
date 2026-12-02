# Chapter 11 — Deployment: containers, infrastructure as code and AWS

## The problem this part solves

Software that runs only on its author's laptop proves little. This part makes ClinScribe run the same way anywhere, puts it on AWS in a form that can be created and destroyed with one command, keeps it secure by default, and makes sure it cannot quietly run up a bill.

## Concepts from first principles

### Containers and Docker

A **container image** is a package holding a program and everything it needs: the language runtime, libraries and system files. A **container** is a running instance of an image, isolated from other processes. **Docker** is the common tool for building and running them. A `Dockerfile` is the recipe for an image. Because the image carries its dependencies, "works on my machine" becomes "works wherever the image runs".

**Docker Compose** starts several containers together from one file. It is how the whole system runs locally: the API, the review screen, Postgres with pgvector, and the tracing backend.

### The AWS building blocks used

| Service | What it is |
|---|---|
| **IAM** (Identity and Access Management) | Who may do what. A **role** is a set of permissions that a service or job assumes temporarily. A **policy** lists allowed actions on named resources |
| **VPC** (Virtual Private Cloud) | A private network. **Subnets** divide it. **Security groups** are firewalls saying which traffic may reach a resource |
| **ECR** (Elastic Container Registry) | Stores container images |
| **ECS on Fargate** | Runs containers without you managing servers. A **task** is one or more containers run together; a **service** keeps a set number of tasks running |
| **ALB** (Application Load Balancer) | The public entry point. Terminates HTTPS and forwards requests to tasks |
| **RDS** (Relational Database Service) | Managed PostgreSQL: backups, patching, and the pgvector extension |
| **Secrets Manager** | Stores passwords and hands them to the service at start-up |
| **CloudWatch** | Logs, metrics and alarms |
| **Bedrock** | Model access (chapter 5) and Guardrails (chapter 6) |
| **Budgets** | Spending alerts and automatic actions |

### Infrastructure as code

Creating cloud resources by clicking in a web console cannot be reviewed, repeated or undone reliably. **Infrastructure as code (IaC)** describes the resources in files kept in version control. A tool compares the description with what exists and makes the changes.

- **CloudFormation** is AWS's native IaC service, driven by long YAML or JSON templates.
- **AWS CDK** (Cloud Development Kit) lets you write the description in a programming language (Python here). It **synthesises** a CloudFormation template, which CloudFormation deploys. A **construct** is a reusable building block. A **stack** is a unit deployed together.
- **Terraform** is the main alternative: its own language, and it works across cloud providers.

Useful commands: `cdk synth` (produce the template), `cdk diff` (show what would change), `cdk deploy`, `cdk destroy`.

**Drift** is when the real resources no longer match the code because someone changed them by hand.

### Least privilege

Every role gets only the permissions it needs, on only the resources it needs. The application's role may invoke two named models and apply one named guardrail. It cannot list S3 buckets or create users. If the application is compromised, this limits what the attacker gains.

## How ClinScribe implements it

### One finding that changed the plan

AWS App Runner, the simplest way to run a container on AWS, **is closed to new customers** (checked 2 December 2026). AWS points to ECS on Fargate with a load balancer instead. So the deployment uses ECS Fargate.

### Architecture

```
Internet ──HTTPS──> ALB ──> ECS Fargate task
                              ├─ api      (FastAPI + LangGraph workflow)
                              ├─ ui       (Streamlit review screen)
                              └─ phoenix  (tracing)
                                   │
                                   ├──> RDS PostgreSQL 17 + pgvector  (private; reachable only from the task)
                                   └──> Amazon Bedrock (models, rerank, Guardrails)
```

One task with three containers keeps cost and moving parts low. A modular monolith does not need three separately scaled services.

### CDK stacks

| Stack | Contents |
|---|---|
| `NetworkStack` | VPC, subnets, security groups. No NAT gateway (a fixed monthly cost avoided by placing the task in a public subnet with a locked-down security group) |
| `DataStack` | RDS instance, database secret, automated backups |
| `GuardrailStack` | The Bedrock guardrail definition and a published version |
| `AppStack` | ECR repositories, ECS cluster, task definition, service, ALB, log groups, the task role |
| `OpsStack` | Budget and alerts, CloudWatch alarms, the GitHub OIDC role for CI |

The guardrail is defined in code, so its configuration is versioned and reviewed like everything else.

### Security defaults

- The database has no public address. Its security group accepts connections only from the task's security group.
- Two database roles: an owner for migrations, and an application role without update or delete rights on the audit table (chapter 7).
- The task role allows `bedrock:InvokeModel` on the two configured inference profiles, the embedding model and the rerank model, `bedrock:ApplyGuardrail` on the one guardrail, and reading one secret.
- HTTPS at the load balancer. A login in front of the review screen.
- Bedrock model-invocation logging is left off by default (the application already traces its own calls).

### Cost

Checked list prices, US East (N. Virginia), 2 December 2026.

**Infrastructure, if left running all month:**

| Item | Calculation | Per month |
|---|---|---|
| Fargate task, ARM, 1 vCPU and 2 GB | (0.03238 + 2 × 0.00356) × 730 h | $28.8 |
| Load balancer | 0.0225 × 730 h, plus light usage | $17 |
| RDS db.t4g.micro with 20 GB | 0.016 × 730 + 20 × 0.115 | $14.0 |
| Public IPv4 addresses (3) | 3 × 0.005 × 730 | $11.0 |
| Logs, secrets, image storage | | $2 |
| **Total** | | **about $73** |

That is about $2.40 a day. The recommended approach is therefore to deploy for demonstrations and interviews and run `cdk destroy` afterwards, with a recorded walkthrough and the published evaluation report available at all times. (Decision D3 in the plan.)

**Model usage, per drafted section (estimated at about 30,000 input and 6,000 output tokens):**

| Item | Mid-tier model | Small model |
|---|---|---|
| Language model | $0.12 | $0.006 |
| Rerank (about 14 queries at $2 per 1,000) | $0.028 | $0.028 |
| Guardrails | $0.01 | $0.01 |
| **Per section** | **about $0.16** | **about $0.045** |

Embedding the entire corpus costs about one cent. A full evaluation run over 60 trials including judging costs roughly $10–15 with the mid-tier model. The plan budgets $100 of model spend for the whole project.

New AWS accounts currently receive $100 in credits at sign-up and up to $100 more. Whether credits apply to the third-party models billed through AWS Marketplace could not be confirmed, so the budget assumes they do not.

### The budget alarm

Defined in `OpsStack`, deployed first, before anything that costs money:

- A monthly cost budget of $40 with email alerts at 50%, 80% and 100% of actual spend and at 100% of forecast spend. Budgets with alerts are free.
- A **budget action** at 100% that attaches a deny policy for Bedrock invocation to the application and CI roles. The first two action-enabled budgets are free. Spending on models then stops by itself until a person lifts it.
- Application-level limits as well: maximum input length, a request rate limit, and a daily cap on drafts.

Budget data lags by several hours, so the application limits are the fast defence and the budget action is the backstop.

## Trade-offs and rejected alternatives

| Choice | Why | What was rejected |
|---|---|---|
| ECS Fargate | Standard, serverless containers; App Runner is closed | Kubernetes/EKS (excluded in the brief; a control plane alone costs about as much as this whole system); Lambda (long requests and a three-container layout fit poorly) |
| One task, three containers | Cheapest and simplest | Three services (independent scaling that nothing here needs) |
| RDS | Managed backups and patching; pgvector supported | Postgres in a container on the task (data lost when the task restarts); Aurora Serverless (higher floor cost) |
| No NAT gateway | Saves about $33 a month | Private subnets with NAT (the textbook layout; the threat model notes the difference) |
| CDK in Python | One language for the whole repository; matches the brief | Terraform (equally valid; multi-cloud is not needed here) |
| Deploy on demand | A few dollars per demo day | Always-on (about $73 a month) |

A single small virtual machine running Docker Compose would cost about $18 a month. It is the fallback if cost matters more than showing managed services.

## What can go wrong

- **Forgetting to destroy.** The budget alert is the safety net.
- **Leftovers after destroy.** Database snapshots, log groups and container images can remain and keep costing. Removal policies are set explicitly, and the runbook lists what to check.
- **First model call fails.** A new account needs a valid payment method, and the first use of a model needs Marketplace subscription permissions. Done once by hand, documented in the runbook.
- **Region mismatch.** Current models are reached through inference profiles; the rerank model is available only in certain regions. Everything is pinned to one region where all the pieces exist.
- **Quotas.** New accounts have low request-rate limits for some models. The evaluation runner limits its concurrency and retries on throttling.
- **Drift.** A change made in the console is overwritten or blocks the next deploy. All changes go through CDK.
- **Secrets in the repository.** A scanner runs in CI.

## Questions an interviewer is likely to ask

1. *Draw your AWS architecture. What is public and what is private?*
2. *What is infrastructure as code? What does `cdk synth` produce? CDK versus Terraform?*
3. *What can the application's IAM role do? What happens if the container is compromised?*
4. *What does it cost to run, and per request? What is the largest cost?*
5. *How do you stop a runaway bill?*
6. *Why Fargate and not Lambda or Kubernetes?*
7. *How would you take this to production for real?* (Private subnets, a web application firewall, single sign-on, multiple availability zones, alarms routed to an on-call person, separate accounts per environment.)
8. *How do you deploy a change?* (Merge, CI builds and pushes the image, `cdk deploy` updates the service, database migrations run as a one-off task first.)
