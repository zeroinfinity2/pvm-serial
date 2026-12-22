# Publishing pvm-serial

Only the repository owner publishes. `python -m build` makes the wheel and the source distribution on your own computer, for a check.

## Release

1. Set the version in `pyproject.toml`, describe it in `CHANGELOG.md`, and merge to `main`.
2. Tag that commit `v<version>`, such as `v0.2.0`, and push the tag.
3. In GitHub Actions, run **Publish tagged release to PyPI** from `main` with the tag. This builds, checks and tests the package, and keeps the files for review. It uploads nothing.
4. Run it again with **Upload to production PyPI** selected.

The tag must be on `main` and match the version in its `pyproject.toml`. If an upload stops partway, rerun the failed publish job. It compares the files already on PyPI with its own and sends only the missing ones.

## One-time setup

- In the GitHub repository, create the environment `pypi` and restrict it to the `main` branch.
- On PyPI, add a GitHub trusted publisher for the project `pvm-serial`: owner `zeroinfinity2`, repository `pvm-serial`, workflow `publish-pypi.yml`, environment `pypi`. For a project that isn't on PyPI yet, use a [pending publisher](https://docs.pypi.org/trusted-publishers/creating-a-project-through-oidc/).
