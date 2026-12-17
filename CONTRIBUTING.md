# Contributing to eks-karpenter-blueprints

Thanks for helping improve these blueprints. Karpenter manifests decide which instances a cluster
buys and when it removes them, so small mistakes cost money or cause outages. This guide explains
how to propose a change and what it needs before it is merged.

## Principles

- **Explain every choice.** A blueprint is only useful if people understand why it is shaped the
  way it is. Each one gets a section in the README covering what it is for, the trade-offs it
  makes and when not to use it.
- **Safe defaults.** Every NodePool sets `limits`. Disruption settings never evict more than a small
  share of nodes at once. Node classes require IMDSv2 and encrypt volumes.
- **Stable APIs only.** Manifests use `karpenter.sh/v1` and `karpenter.k8s.aws/v1`. No alpha
  features unless they are clearly marked and optional.
- **No account-specific values.** Use placeholders such as `${CLUSTER_NAME}` and
  `KarpenterNodeRole-${CLUSTER_NAME}` and document them.

## Development setup

```bash
git clone https://github.com/monikabelote20/eks-karpenter-blueprints.git
cd eks-karpenter-blueprints
python -m venv .venv && source .venv/bin/activate
pip install -e '.[dev]'
```

Before opening a pull request:

```bash
python3 scripts/validate.py --strict
pytest -q
ruff check . && ruff format --check .
```

## Adding a blueprint

1. Put NodePools in `blueprints/nodepools/` and EC2NodeClasses in `blueprints/nodeclasses/`, one
   object per file, named after the object (`general.yaml` for `NodePool/general`).
2. Start the file with a short comment: what the blueprint is for and anything a user must change.
3. Run the validator. If the blueprint needs a rule the validator doesn't know yet, add the check to
   `scripts/validate.py` with tests in `tests/test_validate.py` in the same pull request.
4. Add a README section and a line under `Unreleased` in `CHANGELOG.md`.

## Adding a validator check

- Errors are for things that break provisioning or security; warnings are for risky but legal
  settings.
- Messages say what is wrong and what to set, in lower case without a trailing full stop.
- Every check gets a passing and a failing test.

## Commit messages

- Imperative mood, capitalised, no trailing full stop: `Add GPU NodePool with taints`.
- Subject under about 72 characters; explain trade-offs in the body.

## Pull request checklist

- [ ] `python3 scripts/validate.py --strict` passes
- [ ] `pytest` and `ruff` pass
- [ ] README section and CHANGELOG entry added
- [ ] no account IDs, cluster names or ARNs from a real environment

## License

By contributing you agree that your contributions are licensed under the [MIT License](LICENSE).
