# Source repository for owner-requested improvements

`javis_improve op=source` resolves its repository from host configuration:

1. `JAVIS_SOURCE_REPO=owner/repository`, when nonempty, is the explicit override.
2. Otherwise `JAVIS_IMAGE_SOURCE=ghcr.io/owner/repository` selects that repository. Tags and SHA256 digests are accepted.
3. An unset image source or the official `git.javisos.com/javis-os` image retains `blogminhquy/javis-os`.

An unknown image registry, malformed image reference, or invalid override raises an error before any GitHub access. Configure an explicit repository for custom registries. These variables belong to the deployment environment; tool arguments and customer messages cannot select a repository.

For the Molli deployment, the existing `JAVIS_IMAGE_SOURCE=ghcr.io/hieuvv189/javis-os` selects `hieuvv189/javis-os` without a configuration change. Permission checks, attachment and status all use this target. GitHub must still return `permissions.push: true` through Javis's own GitHub connection. Access through another connector does not grant that permission.

This change does not alter owner authorization, nested execution locks, session requirements or update behavior. It does not prove the new code is running on a VPS. `op=report` remains a user-reviewed issue link to the upstream project.

Validation: `python tests/run.py self_upgrade -v` and `python tools/release.py check`.
Rollback: revert the commit containing this change and rebuild the deployment image. Do not reset the fork to an older upstream revision or remove existing bot restrictions.
