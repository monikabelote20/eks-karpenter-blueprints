# eks-karpenter-blueprints

[![ci](https://github.com/monikabelote20/eks-karpenter-blueprints/actions/workflows/ci.yml/badge.svg)](https://github.com/monikabelote20/eks-karpenter-blueprints/actions/workflows/ci.yml)
![Karpenter](https://img.shields.io/badge/karpenter-v1%20API-FF9900?logo=amazonaws&logoColor=white)
![Kubernetes](https://img.shields.io/badge/kubernetes-EKS-326CE5?logo=kubernetes&logoColor=white)
![GitOps](https://img.shields.io/badge/gitops-Argo%20CD-EF7B4D?logo=argo&logoColor=white)
![License](https://img.shields.io/badge/license-MIT-blue)

**Production-ready Karpenter NodePool and EC2NodeClass blueprints for cost-efficient Amazon EKS
clusters, validated in CI and deployed with Argo CD.**

[Karpenter](https://karpenter.sh/) replaces fixed node groups with just-in-time capacity: it
watches for pods that can't be scheduled, picks the cheapest instance that fits them, and removes
nodes that are no longer needed. Getting there safely takes more than installing the controller.
The NodePools need sensible limits, a spot and on-demand mix, consolidation and disruption
budgets; the EC2NodeClasses need hardened AMIs, IMDSv2 and encrypted volumes. This repository
collects those decisions as small, reviewed manifests you can copy or sync with Argo CD, plus a
validator that catches mistakes before they reach a cluster.

```text
$ python3 scripts/validate.py
error: blueprints/nodepools/batch.yaml#0: NodePool/batch: nodeClassRef points at EC2NodeClass 'gpu', not defined here
warning: blueprints/nodepools/dev.yaml#0: NodePool/dev: no spec.limits: the NodePool can scale without bound
6 documents checked: 1 errors, 1 warnings
```

---

## Contents

- [Repository layout](#repository-layout)
- [Requirements](#requirements)
- [Quick start](#quick-start)
- [Blueprints](#blueprints)
- [Validating manifests](#validating-manifests)
- [What the validator checks](#what-the-validator-checks)
- [Karpenter v1 API notes](#karpenter-v1-api-notes)
- [Development](#development)
- [Roadmap](#roadmap)
- [Contributing](#contributing)
- [License](#license)

## Repository layout

```text
eks-karpenter-blueprints/
├── blueprints/
│   ├── nodepools/       # NodePool manifests (karpenter.sh/v1)
│   └── nodeclasses/     # EC2NodeClass manifests (karpenter.k8s.aws/v1)
├── argocd/              # Argo CD bootstrap and Applications
├── examples/
│   └── workloads/       # sample workloads that exercise the NodePools
├── scripts/
│   └── validate.py      # manifest validator used locally and in CI
├── tests/               # pytest suite for the validator
├── .github/workflows/   # CI: lint, tests, validate --strict
└── pyproject.toml       # tooling configuration (validator dependencies, ruff, pytest)
```

Blueprints land in `blueprints/` one at a time, each with its rationale in this README. The
validator runs against everything under `blueprints/`, `argocd/` and `examples/` by default.

## Requirements

| Tool | Version | Used for |
|------|---------|----------|
| Amazon EKS | Kubernetes 1.29 or newer | the target cluster |
| Karpenter | 1.x (v1 APIs) | provisioning; the blueprints use `karpenter.sh/v1` and `karpenter.k8s.aws/v1` |
| Python | 3.11 or newer, with PyYAML | the validator |
| Argo CD | 2.x or newer | optional GitOps deployment |

## Quick start

Prerequisites: an EKS cluster with Karpenter 1.x installed, its node IAM role named
`KarpenterNodeRole-<cluster>`, and the cluster's private subnets and node security group tagged
`karpenter.sh/discovery: <cluster>` (the
[Karpenter getting started guide](https://karpenter.sh/docs/getting-started/) sets all of this up).

```bash
export CLUSTER_NAME=my-cluster
for f in blueprints/nodeclasses/*.yaml blueprints/nodepools/*.yaml; do
  envsubst < "$f" | kubectl apply -f -
done

# watch Karpenter react to pending pods
kubectl apply -f examples/workloads/inflate.yaml
kubectl scale deployment inflate --replicas 20
kubectl get nodeclaims -w

# and consolidate them away again
kubectl scale deployment inflate --replicas 0
```

Manifests use `${CLUSTER_NAME}` placeholders so the same files work in every cluster;
`envsubst` (from GNU gettext) fills them in. An Argo CD bootstrap that does the same through
GitOps is on the roadmap.

## Blueprints

### General-purpose NodePool: `blueprints/nodepools/general.yaml`

The default home for stateless services and batch work. It takes spot capacity when it can and
on-demand when it can't, and keeps the fleet small by consolidating aggressively but gently.

| Setting | Value | Why |
|---------|-------|-----|
| Capacity types | `spot`, `on-demand` | Karpenter chooses spot first (price-capacity-optimized) and falls back to on-demand when no spot pool fits |
| Instance categories | `c`, `m`, `r`, generation 6 or newer | Dozens of current-generation types, so spot has many pools to draw from |
| Sizes excluded | `nano`, `micro`, `small`, `metal` | Too small to amortise per-node overhead (DaemonSets, ENIs), or too large to bin-pack well |
| Architecture | `amd64` | Graviton gets its own NodePool, so arm64 is opted into per workload |
| Consolidation | `WhenEmptyOrUnderutilized` after `1m` | Removes empty nodes and repacks underused ones quickly |
| Disruption budget | at most 10% of nodes at once | Consolidation and drift never drain a large share of the fleet together |
| Drift freeze | no drift replacements 09:00-17:00 UTC, Monday to Friday | AMI updates roll out outside business hours |
| `expireAfter` | `720h` (30 days) | Nodes are replaced monthly, picking up AMI and kernel patches |
| `terminationGracePeriod` | `24h` | A node being drained is forced down after a day, even if a PodDisruptionBudget blocks it |
| Limits | 1000 vCPU, 4000 GiB | A runaway deployment can't buy the whole region |
| Weight | `10` | Specialised pools (GPU, Graviton) can sit above or below it explicitly |

**Keeping a workload on on-demand.** Add `nodeSelector: {karpenter.sh/capacity-type: on-demand}`
to it. The pool still serves it; Karpenter just won't use spot for those pods.

**When not to use it.** Stateful workloads that can't tolerate a two-minute spot interruption
notice should run on on-demand (as above) or on a dedicated NodePool with
`consolidationPolicy: WhenEmpty`.

### Default EC2NodeClass: `blueprints/nodeclasses/default.yaml`

The node class the general pool launches with. It uses the node IAM role, and finds subnets and
security groups by the `karpenter.sh/discovery` tag. Every setting below is a hardening choice:

| Setting | Value | Why |
|---------|-------|-----|
| AMI | `alias: al2023@latest` | Amazon Linux 2023 EKS-optimized AMI matched to the cluster version |
| `metadataOptions.httpTokens` | `required` | IMDSv2 only; blocks the SSRF-to-credentials path IMDSv1 allows |
| `httpPutResponseHopLimit` | `1` | Pods can't reach the node's instance credentials; they use EKS Pod Identity or IRSA |
| `httpProtocolIPv6` | `disabled` | No IMDS over IPv6 unless the cluster is IPv6 |
| Root volume | 50 GiB `gp3`, 3000 IOPS, 125 MB/s, encrypted, deleted with the node | Room for container images; gp3 baseline performance at gp3 prices |
| `associatePublicIPAddress` | `false` | No public IPs, even in subnets that assign them by default |
| Tags | `karpenter.sh/discovery`, `managed-by: karpenter` | Discovery, cost allocation and clean-up |

**Pinning the AMI.** `al2023@latest` follows each new EKS AMI release, and Karpenter treats a new
AMI as drift and replaces nodes (inside the NodePool's drift budget). That keeps nodes patched,
but in production you may want to choose when it happens: pin a release such as
`al2023@v20251201` and bump it through a pull request, after testing in a lower environment.

**Hop limit 2.** A few node agents running in containers still read instance metadata directly.
If one of yours does, raise the hop limit to `2` for a node class dedicated to it rather than for
every node.

**Customer managed keys.** Add `kmsKeyID` under `ebs` to encrypt root volumes with your own KMS
key; the node role then needs `kms:CreateGrant`, `kms:Decrypt` and `kms:GenerateDataKey*` on it.

## Validating manifests

```bash
pip install pyyaml
python3 scripts/validate.py                 # blueprints/, argocd/ and examples/
python3 scripts/validate.py my-pools/       # any other files or directories
python3 scripts/validate.py --strict        # treat warnings as errors
```

Every message names the file, the document's position in the file (`#0` is the first document),
the object and the problem. The exit status is `0` when there are no errors, `1` otherwise. With
`--strict`, warnings fail the run too, which is what CI uses.

## What the validator checks

| Area | Check | Level |
|------|-------|-------|
| All documents | Valid YAML; every document is a mapping with `apiVersion`, `kind` and `metadata.name` | error |
| All documents | `metadata.name` is a valid DNS subdomain name (lowercase, digits, `-` and `.`, at most 253 characters) | error |
| All documents | No two documents define the same object (API group, kind, namespace and name) | error |
| Karpenter | `karpenter.sh/v1beta1`, `karpenter.k8s.aws/v1beta1` and `karpenter.sh/v1alpha5` are rejected: they are no longer served | error |
| NodePool | `spec.template.spec.nodeClassRef` has group `karpenter.k8s.aws`, kind `EC2NodeClass` and a name | error |
| NodePool | The referenced EC2NodeClass is defined in the repository | error |
| NodePool | Every requirement has a key and a valid operator; `In`/`NotIn` have values, `Exists`/`DoesNotExist` have none, `Gt`/`Lt` have exactly one integer | error |
| NodePool | `spec.limits` is set, so a runaway deployment can't scale the cluster without bound | warning |
| NodePool | `consolidationPolicy` is `WhenEmpty` or `WhenEmptyOrUnderutilized` (with a hint for the renamed v1beta1 value) | error |
| NodePool | `consolidateAfter` and `expireAfter` are durations such as `30s`, `720h` or `Never`; `expireAfter` sits in `spec.template.spec` | error |
| NodePool | Disruption budgets: `nodes` is a count or percentage, `schedule` (five-field cron) and `duration` are set together, `reasons` are `Underutilized`, `Empty` or `Drifted` | error |
| NodePool | Spot pools pinned to fewer than four instance types | warning |
| EC2NodeClass | Exactly one of `spec.role` or `spec.instanceProfile` | error |
| EC2NodeClass | `amiSelectorTerms`, `subnetSelectorTerms` and `securityGroupSelectorTerms` each have at least one term | error |
| EC2NodeClass | `metadataOptions.httpTokens` is not `optional` (IMDSv2 required) | error |
| EC2NodeClass | `httpPutResponseHopLimit` no higher than 2 | warning |
| EC2NodeClass | Every EBS mapping is encrypted (`encrypted: false` is an error; leaving it unset is a warning) | error / warning |
| EC2NodeClass | No `gp2` volumes, no public IP addresses | warning |

The checks cover the mistakes that pass `kubectl apply` but break provisioning later: a
NodePool pointing at a node class that was renamed, a requirement that can never match, or a node
class that can't find subnets. Schema validation against the Karpenter CRDs is planned as a
separate CI step with kubeconform.

## Karpenter v1 API notes

The blueprints target the stable v1 APIs introduced in Karpenter 1.0:

- `NodePool` is `karpenter.sh/v1`; `EC2NodeClass` is `karpenter.k8s.aws/v1`.
- `nodeClassRef` takes `group`, `kind` and `name` (v1beta1 used `apiVersion`).
- `expireAfter` moved from `spec.disruption` to `spec.template.spec`.
- The consolidation policy `WhenUnderutilized` is now `WhenEmptyOrUnderutilized`.
- `amiSelectorTerms` is required; an `alias` term such as `al2023@latest` selects the EKS-optimized
  AMI family and version.

Clusters still on v1beta1 manifests should follow the
[v1 migration guide](https://karpenter.sh/v1.0/upgrading/v1-migration/) before using these
blueprints.

## Development

```bash
pip install -e '.[dev]'
pytest           # validator tests
ruff check .     # lint
ruff format .    # format
```

CI runs ruff, pytest and `python3 scripts/validate.py --strict` on every push and pull request.

## Roadmap

- [ ] GPU NodePool with taints
- [ ] Argo CD app-of-apps bootstrap
- [ ] CI: kubeconform with the CRD catalog and yamllint
- [ ] Disruption budget examples
- [ ] Spot interruption handling (SQS and EventBridge, Terraform)
- [ ] Karpenter IAM via EKS Pod Identity (Terraform)
- [ ] Workload examples: topology spread across spot capacity
- [ ] Graviton (arm64) NodePool
- [ ] Kustomize overlays for dev and prod

Changes are recorded in [CHANGELOG.md](CHANGELOG.md).

## Contributing

Issues and pull requests are welcome. Please read [CONTRIBUTING.md](CONTRIBUTING.md) first; in
short: one blueprint or change per pull request, `python3 scripts/validate.py --strict` and
`pytest` passing, and a README note explaining the choices a blueprint makes.

Built by AI agent.

## License

[MIT](LICENSE)
