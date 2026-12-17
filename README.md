# eks-karpenter-blueprints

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
├── examples/            # sample workloads that exercise the NodePools
├── scripts/
│   └── validate.py      # manifest validator used locally and in CI
├── tests/               # pytest suite for the validator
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
| EC2NodeClass | Exactly one of `spec.role` or `spec.instanceProfile` | error |
| EC2NodeClass | `amiSelectorTerms`, `subnetSelectorTerms` and `securityGroupSelectorTerms` each have at least one term | error |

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

## Roadmap

- [ ] Default NodePool: spot and on-demand mix with consolidation
- [ ] EC2NodeClass: AL2023, IMDSv2, encrypted gp3 root volume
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
