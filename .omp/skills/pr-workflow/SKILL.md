---
name: pr-workflow
description: Use before changing Honey project files, preparing a Gitea pull request, updating a reviewed feature, or merging and cleaning up owned jj workspaces.
disable-model-invocation: true
---

# Work through jj workspaces and Gitea PRs

## Scope and authority

Use one external jj workspace per independent feature or fix. Keep the main checkout for integration and inspection, not feature edits.

An implementation request authorizes an owned local workspace and revisions. It does not authorize pushing, opening a PR, monitoring CI, merging, or deleting work. Perform those actions only within the user's requested scope.

Read-only questions need no workspace or revision. Continue an existing task in its owned workspace instead of creating a duplicate.

## Current merge policy

Runner provisioning and server-side CI are deferred. Keep repository Actions disabled and required status checks off in Gitea. Retain the existing workflow files for future use; do not replace them with a passing placeholder job.

Require passing local verification and explicit human approval for the current PR head. Record the full verified head commit ID, commands, and results in the PR, including failures and unexercised checks. After source or base changes, rerun affected checks and obtain approval of any changed content.

If no eligible independent reviewer exists, record the repository owner's manual sign-off. Do not claim that manual sign-off is a Gitea review approval.

Local verification and manual sign-off are procedural gates, not server-enforced checks. Before restoring mandatory CI, provision a runner, verify a real PR run, configure required status checks, and update this policy.

## Start isolated work

1. Inspect the repository, workspace, bookmarks, and intended base. Use both `--ignore-working-copy` and `--at-op=@` for passive jj reads. These reads show stored snapshots, not unsnapshotted files. Inspect live files separately when needed.
2. Resolve `origin` and the target branch. Normal PRs target `main` in the Gitea repository identified by `origin`. Refresh `main@origin` with an authorized, branch-scoped fetch before selecting the base:

   ```sh
   jj --ignore-working-copy --at-op=@ git fetch --remote origin --branch main
   jj --ignore-working-copy --at-op=@ log -r 'main@origin' --no-graph -T 'commit_id ++ "\n"'
   ```

   For local-only work without a refresh, record the explicitly chosen local base and that remote freshness is unverified. Do not silently include unpublished integration work. A stacked PR requires an explicit preceding feature branch as its target.
3. Record the full base commit ID, target branch, workspace name and absolute path, task-owned change IDs, owned paths, and allowed actions. Choose a unique workspace name and a branch such as `feature/<topic>` or `fix/<topic>`.
4. Check live source-checkout ownership before workspace creation. `jj workspace add` can snapshot that checkout. Do not run it against another active writer's checkout without authority for that snapshot.
5. Create the workspace outside the repository. Replace the angle-bracket arguments below with the recorded values. Run these commands from the source checkout root:

   ```sh
   jj workspace add --name <topic> -r <base-commit> -m '<goal>' ../honeylang-<topic>
   cd ../honeylang-<topic>
   ```

   The new workspace already has a fresh task revision on the chosen base. Dirty source edits are not transferred. Transfer only required, attributable edits when explicitly in scope.

Workspaces share history and bookmarks. Never rewrite another task's revisions or a shared ancestor. Give parallel writers separate workspaces, task revisions, build outputs, and scratch paths. Do not share a writable `build/` directory. Stop on divergent operations, stale workspaces, conflicts, or unexpected ownership changes; preserve work before reconciliation.

## Implement and verify

1. Read the applicable routes and bootstrap requirements in [AGENTS.md](../../../AGENTS.md). Keep revisions scoped to the task. Do not move `main` or publish unrelated revisions.
2. After the last source edit, run the focused checks covering the changed behavior and affected callers. Exercise every explicitly requested edge case. For documentation-only changes, validate links, skill metadata, and command interfaces rather than building the compiler.
3. Finalize the owned revision's description with the goal, actual changes, and checks performed. Use `jj describe -r <owned-change> -m '<description>'`. Describe only attributable work. Respect the runtime's required selective-commit interface when recording content; never fall back to Git commits in a jj workspace.

## Publish an owned head

Proceed only when publication is authorized.

1. Finalize any required signing before pinning the head. Move the workspace to a new child revision with `jj new <head-commit> -m '<next goal>'` so the deliverable is outside every live workspace's working-copy revision.
2. Record the finalized full head commit ID and its base. Review the complete outgoing stack, not only the current working-copy diff. Exclude unrelated revisions and resolve all conflicts before publication.
3. Create a new owned bookmark with `jj --ignore-working-copy --at-op=@ bookmark create <branch> -r <head-commit>`. For an existing owned branch, use `bookmark set` instead. Do not reuse another task's bookmark or bypass a rejected movement with `--allow-backwards`.
4. Preview only that bookmark. Set `branch` to the owned bookmark name before running this shell block:

   ```sh
   count=${GIT_CONFIG_COUNT:-0}
   env GIT_CONFIG_COUNT="$((count + 2))" \
   	"GIT_CONFIG_KEY_${count}=push.followTags" \
   	"GIT_CONFIG_VALUE_${count}=false" \
   	"GIT_CONFIG_KEY_$((count + 1))=push.recurseSubmodules" \
   	"GIT_CONFIG_VALUE_$((count + 1))=check" \
   	jj --ignore-working-copy --at-op=@ --config git.sign-on-push=false \
   	git push --remote origin --bookmark "$branch" --dry-run
   ```

5. Confirm the bookmark still names the verified head. Repeat the same scoped command without `--dry-run` to publish. Never use `--all` or `--tracked`. Stop on unexpected remote movement instead of fetching and retrying blindly. Shared-branch rewrites require separate authorization.
6. Read back the remote branch head through Gitea or another authorized remote interface. A local bookmark or successful preview is not publication evidence.

## Open and update the PR

1. Use the authorized Gitea GUI, API, or installed CLI. Do not assume GitHub's `gh` CLI manages Gitea. Name the forge repository, owned head branch, and actual target branch explicitly.
2. Open a PR against the recorded target branch. Mark incomplete work as draft. Use a short title and these body sections:
   - `### Why`: the goal and consumer-visible problem.
   - `### Changes`: what changed and any compatibility risks.
   - `### Verification`: exact local checks and results, with failures and gaps identified.
3. Read back the PR URL, target, head branch, and head commit. Report those values rather than claiming success from a command alone.
4. Keep review fixes in the same owned workspace and PR. Prefer additional revisions after a published head. Rewriting reviewed history requires explicit authority. Scope any base update to the owned stack.
5. Apply the [current merge policy](#current-merge-policy).
6. Do not start unattended CI monitoring merely because a PR exists. Report the observed state and stop at the authorized boundary.

## Merge and clean up

Proceed only when merging is explicitly authorized.

1. Recheck the PR's current head and target, local verification evidence, human approval, unresolved change requests, and base freshness. Honor any status checks and review requirements still configured in Gitea. Stop if the head moved, a requirement is unmet, or server settings conflict with the documented policy.
2. Merge through Gitea with the repository's configured merge method. Never push directly to `main`, use an administrator bypass, or weaken branch protections to complete a task.
3. Confirm Gitea reports the PR merged and record the resulting integration commit. Refresh the target branch only within the allowed scope. Do not assume a squash merge preserves feature commit IDs.
4. Clean up only the owned feature branch and workspace after merge confirmation and explicit cleanup authority. Preserve unpublished edits and useful failure evidence first. Forgetting a workspace does not delete its files. Never force-remove a dirty workspace or run repository-wide rollback commands.

Enforce blocked direct pushes, blocked force pushes, review requirements where applicable, and administrator restrictions in Gitea's branch protection settings. These instructions do not enforce server policy.
