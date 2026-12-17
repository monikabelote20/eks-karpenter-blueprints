# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project
aims to follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html) once it is released.

## [Unreleased]

### Added

- Hardened the default EC2NodeClass: IMDSv2 only with a hop limit of 1, an encrypted 50 GiB gp3 root
  volume, no public IP addresses, and a `managed-by` tag.
- Validator checks for IMDSv1, high IMDS hop limits, unencrypted or gp2 EBS volumes and public IP
  addresses on EC2NodeClasses.
- General-purpose NodePool (`blueprints/nodepools/general.yaml`): spot and on-demand mix across c, m
  and r families from generation 6, consolidation after one minute, a 10% disruption budget, a
  business-hours drift freeze, 30-day node expiry and 1000 vCPU / 4000 GiB limits.
- Default EC2NodeClass with the AL2023 AMI alias and tag-based subnet and security group discovery.
- `inflate` example workload for watching provisioning and consolidation.
- Validator checks for consolidation policy, `consolidateAfter` and `expireAfter` durations,
  disruption budgets, and spot pools with too few instance types.
- CI: ruff, pytest and `validate.py --strict`.
- Manifest validator (`scripts/validate.py`): YAML structure, object names, duplicates, removed
  Karpenter APIs, NodePool `nodeClassRef` and requirement rules, NodePool limits, and EC2NodeClass
  identity and selector terms; `--strict` turns warnings into errors.
- pytest suite for the validator.
- Repository layout, README, contributing guide and this changelog.

[Unreleased]: https://github.com/monikabelote20/eks-karpenter-blueprints/commits/main
