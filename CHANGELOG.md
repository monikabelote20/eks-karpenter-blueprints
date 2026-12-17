# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project
aims to follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html) once it is released.

## [Unreleased]

### Added

- Manifest validator (`scripts/validate.py`): YAML structure, object names, duplicates, removed
  Karpenter APIs, NodePool `nodeClassRef` and requirement rules, NodePool limits, and EC2NodeClass
  identity and selector terms; `--strict` turns warnings into errors.
- pytest suite for the validator.
- Repository layout, README, contributing guide and this changelog.

[Unreleased]: https://github.com/monikabelote20/eks-karpenter-blueprints/commits/main
