import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import validate  # noqa: E402

NODECLASS = """\
apiVersion: karpenter.k8s.aws/v1
kind: EC2NodeClass
metadata:
  name: default
spec:
  role: KarpenterNodeRole-demo
  amiSelectorTerms:
    - alias: al2023@latest
  subnetSelectorTerms:
    - tags:
        karpenter.sh/discovery: demo
  securityGroupSelectorTerms:
    - tags:
        karpenter.sh/discovery: demo
"""

NODEPOOL = """\
apiVersion: karpenter.sh/v1
kind: NodePool
metadata:
  name: general
spec:
  template:
    spec:
      nodeClassRef:
        group: karpenter.k8s.aws
        kind: EC2NodeClass
        name: default
      requirements:
        - key: karpenter.sh/capacity-type
          operator: In
          values: ["spot", "on-demand"]
        - key: karpenter.k8s.aws/instance-generation
          operator: Gt
          values: ["4"]
  limits:
    cpu: "100"
"""


def run(tmp_path: Path, *docs: str, strict: bool = False):
    (tmp_path / "manifests.yaml").write_text("---\n".join(docs))
    report = validate.Report()
    loaded = validate.load([tmp_path], report)
    validate.validate(loaded, report)
    code = validate.main([str(tmp_path)] + (["--strict"] if strict else []))
    return report, code


def test_valid_nodepool_and_nodeclass(tmp_path):
    report, code = run(tmp_path, NODECLASS, NODEPOOL)
    assert report.errors == [] and report.warnings == []
    assert code == 0


def test_nodeclassref_must_exist(tmp_path):
    report, code = run(tmp_path, NODEPOOL)
    assert code == 1
    assert any("EC2NodeClass 'default', not defined here" in e for e in report.errors)


def test_nodeclassref_group_and_kind(tmp_path):
    bad = NODEPOOL.replace("group: karpenter.k8s.aws", "group: karpenter.sh")
    report, _ = run(tmp_path, NODECLASS, bad)
    assert any("group karpenter.k8s.aws and kind EC2NodeClass" in e for e in report.errors)


@pytest.mark.parametrize(
    ("fragment", "message"),
    [
        ('operator: Gt\n          values: ["4"]', None),
        ('operator: Gt\n          values: ["four"]', "Gt needs exactly one integer value"),
        ('operator: Gt\n          values: ["4", "5"]', "Gt needs exactly one integer value"),
        ('operator: Exists\n          values: ["4"]', "Exists takes no values"),
        ('operator: Like\n          values: ["4"]', "unknown operator 'Like'"),
    ],
)
def test_requirement_operators(tmp_path, fragment, message):
    pool = NODEPOOL.replace('operator: Gt\n          values: ["4"]', fragment)
    report, _ = run(tmp_path, NODECLASS, pool)
    if message is None:
        assert report.errors == []
    else:
        assert any(message in e for e in report.errors), report.errors


def test_in_needs_values(tmp_path):
    pool = NODEPOOL.replace('values: ["spot", "on-demand"]', "values: []")
    report, _ = run(tmp_path, NODECLASS, pool)
    assert any("In needs at least one value" in e for e in report.errors)


def test_missing_limits_is_a_warning(tmp_path):
    pool = NODEPOOL.replace('  limits:\n    cpu: "100"\n', "")
    report, code = run(tmp_path, NODECLASS, pool)
    assert report.errors == []
    assert any("no spec.limits" in w for w in report.warnings)
    assert code == 0
    _, strict_code = run(tmp_path, NODECLASS, pool, strict=True)
    assert strict_code == 1


def test_nodeclass_needs_exactly_one_identity(tmp_path):
    both = NODECLASS.replace(
        "  role: KarpenterNodeRole-demo\n",
        "  role: KarpenterNodeRole-demo\n  instanceProfile: KarpenterNodeInstanceProfile\n",
    )
    report, _ = run(tmp_path, both)
    assert any("exactly one of spec.role or spec.instanceProfile" in e for e in report.errors)


def test_nodeclass_needs_selector_terms(tmp_path):
    bare = NODECLASS.split("  subnetSelectorTerms:")[0]
    report, _ = run(tmp_path, bare)
    assert any("spec.subnetSelectorTerms needs at least one term" in e for e in report.errors)
    assert any("spec.securityGroupSelectorTerms" in e for e in report.errors)


def test_deprecated_api_versions(tmp_path):
    old = NODEPOOL.replace("karpenter.sh/v1", "karpenter.sh/v1beta1", 1)
    report, _ = run(tmp_path, NODECLASS, old)
    assert any("no longer served; use the v1 API" in e for e in report.errors)


def test_structure_and_duplicates(tmp_path):
    nameless = "apiVersion: v1\nkind: ConfigMap\nmetadata: {}\n"
    bad_name = "apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: Bad_Name\n"
    report, _ = run(tmp_path, NODECLASS, NODECLASS, nameless, bad_name)
    assert any("duplicate of" in e for e in report.errors)
    assert any("missing metadata.name" in e for e in report.errors)
    assert any("not a valid DNS subdomain name" in e for e in report.errors)


def test_invalid_yaml_is_reported(tmp_path):
    (tmp_path / "broken.yaml").write_text("kind: [unclosed\n")
    assert validate.main([str(tmp_path)]) == 1


def test_repository_manifests_are_valid():
    root = Path(__file__).resolve().parents[1]
    paths = [str(root / p) for p in validate.DEFAULT_PATHS if (root / p).exists()]
    assert validate.main(paths) == 0


def disruption_pool(block: str) -> str:
    return NODEPOOL.replace("  limits:", block + "  limits:")


@pytest.mark.parametrize(
    ("block", "message"),
    [
        (
            "  disruption:\n    consolidationPolicy: WhenEmptyOrUnderutilized\n"
            "    consolidateAfter: 1m\n    budgets:\n      - nodes: '10%'\n",
            None,
        ),
        (
            "  disruption:\n    consolidationPolicy: WhenUnderutilized\n",
            "renamed WhenEmptyOrUnderutilized in v1",
        ),
        ("  disruption:\n    consolidateAfter: 1 minute\n", "consolidateAfter '1 minute'"),
        ("  disruption:\n    consolidateAfter: Never\n", None),
        ("  disruption:\n    expireAfter: 720h\n", "expireAfter belongs in spec.template.spec"),
        ("  disruption:\n    budgets:\n      - nodes: '110%'\n", "nodes '110%'"),
        (
            "  disruption:\n    budgets:\n      - nodes: '0'\n        schedule: '0 9 * * *'\n",
            "schedule and duration must be set together",
        ),
        (
            "  disruption:\n    budgets:\n      - nodes: '0'\n        schedule: '0 9 * * mon-fri'\n"
            "        duration: 8h\n        reasons: [Drifted]\n",
            None,
        ),
        (
            "  disruption:\n    budgets:\n      - nodes: '0'\n        schedule: 'weekdays'\n"
            "        duration: 8h\n",
            "five-field cron expression",
        ),
        (
            "  disruption:\n    budgets:\n      - nodes: '1'\n        reasons: [Expired]\n",
            "unknown reasons ['Expired']",
        ),
    ],
)
def test_disruption_settings(tmp_path, block, message):
    report, _ = run(tmp_path, NODECLASS, disruption_pool(block))
    if message is None:
        assert report.errors == [], report.errors
    else:
        assert any(message in e for e in report.errors), report.errors


def test_expire_after_format_in_template(tmp_path):
    pool = NODEPOOL.replace(
        "      requirements:", "      expireAfter: 30 days\n      requirements:"
    )
    report, _ = run(tmp_path, NODECLASS, pool)
    assert any("expireAfter '30 days'" in e for e in report.errors)


def test_spot_with_few_instance_types_warns(tmp_path):
    narrow = NODEPOOL.replace(
        "        - key: karpenter.k8s.aws/instance-generation",
        "        - key: node.kubernetes.io/instance-type\n"
        "          operator: In\n"
        '          values: ["m6i.large", "m6a.large"]\n'
        "        - key: karpenter.k8s.aws/instance-generation",
    )
    report, _ = run(tmp_path, NODECLASS, narrow)
    assert any("fewer than 4 instance types" in w for w in report.warnings)
    on_demand = narrow.replace('values: ["spot", "on-demand"]', 'values: ["on-demand"]')
    report, _ = run(tmp_path, NODECLASS, on_demand)
    assert report.warnings == []


def test_repository_manifests_pass_strict():
    root = Path(__file__).resolve().parents[1]
    paths = [str(root / p) for p in validate.DEFAULT_PATHS if (root / p).exists()]
    assert validate.main(paths + ["--strict"]) == 0


HARDENED = (
    NODECLASS
    + """\
  associatePublicIPAddress: false
  metadataOptions:
    httpEndpoint: enabled
    httpPutResponseHopLimit: 1
    httpTokens: required
  blockDeviceMappings:
    - deviceName: /dev/xvda
      ebs:
        volumeSize: 50Gi
        volumeType: gp3
        encrypted: true
"""
)


def test_hardened_nodeclass_is_clean(tmp_path):
    report, _ = run(tmp_path, HARDENED)
    assert report.errors == [] and report.warnings == []


@pytest.mark.parametrize(
    ("old", "new", "kind", "message"),
    [
        ("httpTokens: required", "httpTokens: optional", "errors", "require IMDSv2"),
        (
            "httpPutResponseHopLimit: 1",
            "httpPutResponseHopLimit: 3",
            "warnings",
            "lets containers reach IMDS",
        ),
        ("httpPutResponseHopLimit: 1", "httpPutResponseHopLimit: 2", None, None),
        (
            "associatePublicIPAddress: false",
            "associatePublicIPAddress: true",
            "warnings",
            "nodes get public IPs",
        ),
        ("encrypted: true", "encrypted: false", "errors", "/dev/xvda: EBS volume is not encrypted"),
        ("        encrypted: true\n", "", "warnings", "rather than relying on the account default"),
        ("volumeType: gp3", "volumeType: gp2", "warnings", "gp2 volume"),
    ],
)
def test_hardening_checks(tmp_path, old, new, kind, message):
    report, _ = run(tmp_path, HARDENED.replace(old, new))
    if kind is None:
        assert report.errors == [] and report.warnings == []
    else:
        messages = getattr(report, kind)
        assert any(message in m for m in messages), messages


def test_defaults_are_not_flagged(tmp_path):
    report, _ = run(tmp_path, NODECLASS)
    assert report.errors == [] and report.warnings == []
