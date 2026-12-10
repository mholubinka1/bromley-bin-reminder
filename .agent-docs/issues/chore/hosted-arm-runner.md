> Work complete — all slices verified; the Pi's self-hosted runner was removed on 2026-12-10.

# Issues: chore/hosted-arm-runner

## Build on hosted ARM with the new tag mapping and layer cache

**GitHub issue**: #338

**Blocked by**: None

**User stories**: 1, 4, 7

### What to build

Move the Docker Build/Publish job from the self-hosted Pi runner to `ubuntu-24.04-arm`,
keeping its job name. Move the image tag mapping into a script in `.github/scripts/`: main
publishes `:latest`, Dependabot branches publish `:dependabot`, and every other branch
publishes `:dev`. Add `docker/setup-buildx-action@v4` and a Docker Hub registry cache
(`:buildcache`, `mode=max`), raise the retry timeout to 15 minutes, and remove the
`Docker info` step.

### Acceptance criteria

- [x] Given a push to `main`, when the image tag script runs, then it prints `latest`.
- [x] Given a push to a branch named `dependabot/uv/filelock-4.3.0`, when the image tag script runs, then it prints `dependabot`.
- [x] Given a push to any other branch, including `main-fix` and `feature/dependabot-config`, when the image tag script runs, then it prints `dev`.
- [x] Given the workflow on this branch, when it is pushed, then the job runs on `ubuntu-24.04-arm` under the same job name, with no `Docker info` step, and pushes `:dev` as `arm64`.
- [x] Given a branch build has already filled `:buildcache`, when the branch is pushed again, then the build reuses cached layers and finishes within the 15-minute retry timeout.

---

## Publish main in merge order, plus a manual trigger

**GitHub issue**: #339

**Blocked by**: #338

**User stories**: 2, 3, 5

### What to build

Add a fail-closed script in `.github/scripts/` that waits until every older, unfinished main
run of this workflow has finished, and run it before the push on main (push or manual start).
Key concurrency on the run for main and on the ref for branches, cancelling only
superseded branch runs. Give the job `contents: read` and `actions: read`, and add a
`workflow_dispatch` trigger with no inputs.

### Acceptance criteria

- [x] Given no older unfinished main run, when the wait script runs, then it exits 0 at once.
- [x] Given an older main run still in progress, when it finishes on a later poll, then the wait script exits 0 only after that poll.
- [x] Given newer runs, or older runs that have completed, when the wait script runs, then it ignores them.
- [x] Given a failed `gh` call or an empty answer, when the wait script polls, then it treats the result as not yet clear and retries.
- [x] Given an older run that never finishes, when the limit is reached, then the wait script exits 1 with an `::error::` naming that run.
- [x] Given the workflow, when it runs on main by push or by manual start, then the wait step runs before the push. On a branch the wait step is skipped. Main runs each have their own group and are never cancelled; superseded branch runs are cancelled.
- [x] Given this branch, when it is started by hand with `gh workflow run --ref chore/hosted-arm-runner`, then it builds and pushes `:dev`.

---

## Publish and deploy the first hosted image

**GitHub issue**: #340

**Blocked by**: #339

**User stories**: 6

### What to build

After merge, start a manual run on main to publish the first hosted-built `:latest`, deploy
it on the Pi, and confirm the next 18:00 Reminder run is clean. This slice is verified after
merge, not during the BDD loop.

### Acceptance criteria

- [x] Given the PR is merged, when a manual run on main finishes, then the wait step is clear and `:latest` has a new digest, a new push time and architecture `arm64`.
- [x] Given the new `:latest`, when it is deployed on `pi@pi-desktop`, then the running container's image digest matches the registry digest.
- [x] Given the deployed container, when the next 18:00 Reminder run happens, then the logs show no `ERROR`, `Traceback` or `CRITICAL` since the restart.

### Verification

- The merge's push run (47887250157), rather than a manual run, published the first hosted
  `:latest` on 2026-12-07: wait step clear, digest `sha256:fc084d3e…`, architecture `arm64`.
  No manual run was needed.
- Deployed on the Pi on 2026-12-07 at 19:59 UTC; the running container's digest matched the
  registry.
- The 18:00 Reminder runs on 2026-12-08 and 2026-12-09 rendered the WasteWorks page and found
  5 collections, with no `ERROR`, `Traceback` or `CRITICAL` in the logs.
- The self-hosted runner was unregistered and removed from the Pi on 2026-12-10, freeing about
  139 MiB of RAM and 1.6 GB of disk.

---
