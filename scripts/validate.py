#!/usr/bin/env python3
"""Validate the Kubernetes manifests in this repository.

Checks every YAML document under the given paths (default: blueprints/, argocd/
and examples/ where they exist) for:

- basic structure: apiVersion, kind and a valid metadata.name;
- duplicate objects (same apiVersion group, kind, namespace and name);
- Karpenter v1 rules for NodePools and EC2NodeClasses, including that every
  NodePool's nodeClassRef points at an EC2NodeClass defined in the repository.

Errors fail the run (exit status 1). Warnings are printed but only fail the run
with --strict.

Usage: python3 scripts/validate.py [--strict] [PATH ...]
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

import yaml

DEFAULT_PATHS = ("blueprints", "argocd", "examples")
NAME_RE = re.compile(r"^[a-z0-9]([-a-z0-9.]*[a-z0-9])?$")
OPERATORS = {"In", "NotIn", "Exists", "DoesNotExist", "Gt", "Lt"}
DEPRECATED_APIS = {"karpenter.sh/v1beta1", "karpenter.k8s.aws/v1beta1", "karpenter.sh/v1alpha5"}

# Patterns from the Karpenter v1 CRD schemas.
DURATION_RE = re.compile(r"^(([0-9]+(s|m|h))+|Never)$")
BUDGET_NODES_RE = re.compile(r"^((100|[0-9]{1,2})%|[0-9]+)$")
BUDGET_DURATION_RE = re.compile(r"^((([0-9]+(h|m))|([0-9]+h[0-9]+m))(0s)?)$")
CONSOLIDATION_POLICIES = {"WhenEmpty", "WhenEmptyOrUnderutilized"}
DISRUPTION_REASONS = {"Underutilized", "Empty", "Drifted"}


@dataclass
class Doc:
    """One YAML document and where it came from."""

    path: Path
    index: int
    body: dict

    @property
    def kind(self) -> str:
        return self.body.get("kind", "")

    @property
    def name(self) -> str:
        return (self.body.get("metadata") or {}).get("name", "")

    @property
    def ref(self) -> str:
        return f"{self.kind}/{self.name}"

    @property
    def where(self) -> str:
        return f"{self.path}#{self.index}"


@dataclass
class Report:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def error(self, doc: Doc, msg: str) -> None:
        self.errors.append(f"{doc.where}: {doc.ref}: {msg}")

    def warn(self, doc: Doc, msg: str) -> None:
        self.warnings.append(f"{doc.where}: {doc.ref}: {msg}")


def load(paths: list[Path], report: Report) -> list[Doc]:
    """Read every *.yaml / *.yml file below paths, in sorted order."""
    files: list[Path] = []
    for path in paths:
        if path.is_dir():
            files.extend(sorted(p for p in path.rglob("*") if p.suffix in (".yaml", ".yml")))
        elif path.is_file():
            files.append(path)
    docs = []
    for file in files:
        try:
            bodies = list(yaml.safe_load_all(file.read_text()))
        except yaml.YAMLError as exc:
            report.errors.append(f"{file}: invalid YAML: {exc}")
            continue
        for i, body in enumerate(bodies):
            if body is None:
                continue
            if not isinstance(body, dict):
                report.errors.append(f"{file}#{i}: document is not a mapping")
                continue
            docs.append(Doc(file, i, body))
    return docs


def check_structure(doc: Doc, report: Report) -> None:
    for key in ("apiVersion", "kind"):
        if not doc.body.get(key):
            report.error(doc, f"missing {key}")
    if not doc.name:
        report.error(doc, "missing metadata.name")
    elif len(doc.name) > 253 or not NAME_RE.match(doc.name):
        report.error(doc, f"metadata.name {doc.name!r} is not a valid DNS subdomain name")
    if doc.body.get("apiVersion") in DEPRECATED_APIS:
        report.error(doc, f"{doc.body['apiVersion']} is no longer served; use the v1 API")


def check_requirements(doc: Doc, requirements, report: Report) -> None:
    if requirements is None:
        return
    if not isinstance(requirements, list):
        report.error(doc, "requirements must be a list")
        return
    for i, req in enumerate(requirements):
        where = f"requirements[{i}]"
        if not isinstance(req, dict) or not req.get("key"):
            report.error(doc, f"{where} needs a key")
            continue
        op = req.get("operator")
        values = req.get("values") or []
        if op not in OPERATORS:
            report.error(doc, f"{where} ({req['key']}): unknown operator {op!r}")
        elif op in ("In", "NotIn") and not values:
            report.error(doc, f"{where} ({req['key']}): {op} needs at least one value")
        elif op in ("Exists", "DoesNotExist") and values:
            report.error(doc, f"{where} ({req['key']}): {op} takes no values")
        elif op in ("Gt", "Lt") and (len(values) != 1 or not str(values[0]).lstrip("-").isdigit()):
            report.error(doc, f"{where} ({req['key']}): {op} needs exactly one integer value")


def check_disruption(doc: Doc, spec: dict, template: dict, report: Report) -> None:
    disruption = spec.get("disruption") or {}
    policy = disruption.get("consolidationPolicy")
    if policy is not None and policy not in CONSOLIDATION_POLICIES:
        hint = " (renamed WhenEmptyOrUnderutilized in v1)" if policy == "WhenUnderutilized" else ""
        report.error(doc, f"unknown consolidationPolicy {policy!r}{hint}")
    after = disruption.get("consolidateAfter")
    if after is not None and not DURATION_RE.match(str(after)):
        report.error(doc, f"consolidateAfter {after!r} must be a duration like 30s, 5m or Never")
    if "expireAfter" in disruption:
        report.error(doc, "expireAfter belongs in spec.template.spec in the v1 API")
    expire = template.get("expireAfter")
    if expire is not None and not DURATION_RE.match(str(expire)):
        report.error(doc, f"expireAfter {expire!r} must be a duration like 720h or Never")

    budgets = disruption.get("budgets")
    if budgets is None:
        return
    if not isinstance(budgets, list):
        report.error(doc, "disruption.budgets must be a list")
        return
    for i, budget in enumerate(budgets):
        where = f"budgets[{i}]"
        nodes = str((budget or {}).get("nodes", ""))
        if not BUDGET_NODES_RE.match(nodes):
            report.error(doc, f"{where}: nodes {nodes!r} must be a count or a percentage")
        schedule, duration = budget.get("schedule"), budget.get("duration")
        if bool(schedule) != bool(duration):
            report.error(doc, f"{where}: schedule and duration must be set together")
        if duration and not BUDGET_DURATION_RE.match(str(duration)):
            report.error(doc, f"{where}: duration {duration!r} must be hours and minutes, like 8h")
        if schedule and len(str(schedule).split()) != 5 and not str(schedule).startswith("@"):
            report.error(
                doc, f"{where}: schedule {schedule!r} must be a five-field cron expression"
            )
        unknown = set(budget.get("reasons") or []) - DISRUPTION_REASONS
        if unknown:
            report.error(doc, f"{where}: unknown reasons {sorted(unknown)}")


def requirement(template: dict, key: str) -> dict | None:
    for req in template.get("requirements") or []:
        if isinstance(req, dict) and req.get("key") == key:
            return req
    return None


def check_spot_diversity(doc: Doc, template: dict, report: Report) -> None:
    """Spot needs many instance types to find capacity and avoid interruptions."""
    capacity = requirement(template, "karpenter.sh/capacity-type")
    if not capacity or "spot" not in (capacity.get("values") or []):
        return
    types = requirement(template, "node.kubernetes.io/instance-type")
    if types and types.get("operator") == "In" and len(types.get("values") or []) < 4:
        report.warn(
            doc, "spot with fewer than 4 instance types: widen the selection to cut interruptions"
        )


def check_nodepool(doc: Doc, report: Report, nodeclasses: set[str]) -> None:
    spec = doc.body.get("spec") or {}
    template = (spec.get("template") or {}).get("spec") or {}
    ref = template.get("nodeClassRef") or {}
    if not ref:
        report.error(doc, "spec.template.spec.nodeClassRef is required")
    else:
        if ref.get("group") != "karpenter.k8s.aws" or ref.get("kind") != "EC2NodeClass":
            report.error(
                doc, "nodeClassRef must have group karpenter.k8s.aws and kind EC2NodeClass"
            )
        if not ref.get("name"):
            report.error(doc, "nodeClassRef.name is required")
        elif ref["name"] not in nodeclasses:
            report.error(
                doc, f"nodeClassRef points at EC2NodeClass {ref['name']!r}, not defined here"
            )
    check_requirements(doc, template.get("requirements"), report)
    check_disruption(doc, spec, template, report)
    check_spot_diversity(doc, template, report)
    if not spec.get("limits"):
        report.warn(doc, "no spec.limits: the NodePool can scale without bound")


def check_nodeclass(doc: Doc, report: Report) -> None:
    spec = doc.body.get("spec") or {}
    if bool(spec.get("role")) == bool(spec.get("instanceProfile")):
        report.error(doc, "set exactly one of spec.role or spec.instanceProfile")
    for key in ("amiSelectorTerms", "subnetSelectorTerms", "securityGroupSelectorTerms"):
        terms = spec.get(key)
        if not isinstance(terms, list) or not terms:
            report.error(doc, f"spec.{key} needs at least one term")
    check_hardening(doc, spec, report)


def check_hardening(doc: Doc, spec: dict, report: Report) -> None:
    """IMDSv2, encrypted volumes and no public IPs.

    Karpenter's own defaults are already safe (IMDSv2 with a hop limit of 1 and an
    encrypted root volume), so these checks only fire on explicit settings that
    weaken them, or on volumes that leave encryption to the account default.
    """
    metadata = spec.get("metadataOptions") or {}
    if metadata.get("httpTokens") == "optional":
        report.error(
            doc, "metadataOptions.httpTokens is optional: require IMDSv2 (httpTokens: required)"
        )
    hop_limit = metadata.get("httpPutResponseHopLimit")
    if isinstance(hop_limit, int) and hop_limit > 2:
        report.warn(
            doc,
            f"httpPutResponseHopLimit {hop_limit} lets containers reach IMDS; "
            "use 1, or 2 if an agent needs it",
        )
    if spec.get("associatePublicIPAddress") is True:
        report.warn(doc, "associatePublicIPAddress is true: nodes get public IPs")

    for i, mapping in enumerate(spec.get("blockDeviceMappings") or []):
        ebs = (mapping or {}).get("ebs") or {}
        device = (mapping or {}).get("deviceName", f"blockDeviceMappings[{i}]")
        encrypted = ebs.get("encrypted")
        if encrypted is False:
            report.error(doc, f"{device}: EBS volume is not encrypted")
        elif encrypted is None:
            report.warn(
                doc, f"{device}: set encrypted: true rather than relying on the account default"
            )
        if ebs.get("volumeType") == "gp2":
            report.warn(
                doc,
                f"{device}: gp2 volume; gp3 is about 20% cheaper with better baseline performance",
            )


def validate(docs: list[Doc], report: Report) -> None:
    seen: dict[tuple, str] = {}
    for doc in docs:
        check_structure(doc, report)
        group = str(doc.body.get("apiVersion", "")).split("/")[0]
        ns = (doc.body.get("metadata") or {}).get("namespace", "")
        key = (group, doc.kind, ns, doc.name)
        if key in seen:
            report.error(doc, f"duplicate of {seen[key]}")
        else:
            seen[key] = doc.where

    nodeclasses = {d.name for d in docs if d.kind == "EC2NodeClass"}
    for doc in docs:
        api = doc.body.get("apiVersion")
        if doc.kind == "NodePool" and api == "karpenter.sh/v1":
            check_nodepool(doc, report, nodeclasses)
        elif doc.kind == "EC2NodeClass" and api == "karpenter.k8s.aws/v1":
            check_nodeclass(doc, report)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("paths", nargs="*", type=Path)
    parser.add_argument("--strict", action="store_true", help="treat warnings as errors")
    args = parser.parse_args(argv)
    paths = args.paths or [Path(p) for p in DEFAULT_PATHS if Path(p).exists()]

    report = Report()
    docs = load(paths, report)
    validate(docs, report)

    for line in report.errors:
        print(f"error: {line}")
    for line in report.warnings:
        print(f"warning: {line}")
    failed = bool(report.errors) or (args.strict and bool(report.warnings))
    print(
        f"{len(docs)} documents checked: {len(report.errors)} errors, "
        f"{len(report.warnings)} warnings"
    )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
