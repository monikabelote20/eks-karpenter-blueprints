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
