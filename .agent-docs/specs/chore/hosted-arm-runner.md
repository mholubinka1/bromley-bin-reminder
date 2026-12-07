# CI: Move the Docker Build/Publish workflow to GitHub-hosted ARM runners

## Problem Statement

The Docker Build/Publish workflow runs on a self-hosted runner on the production Raspberry
Pi. Every build competes for the Pi's RAM and CPU with the production containers, including
the Bin Reminder container itself, and the runner listener uses memory even when idle. The
repo is public, so GitHub-hosted runners are free, and `ubuntu-24.04-arm` builds the same
native `linux/arm64` image the Pi runs, without emulation.

Moving off the single Pi runner removes an implicit guarantee. One runner ran jobs one at a
time, so main builds published `:latest` in merge order. Hosted runners run main builds in
parallel, so an older, slower run can finish last and leave `:latest` on an older image.
Watchtower would then deploy that older image. On 2026-12-07 two main runs started two
minutes apart and the second took 3m09s; on hosted runners they would have overlapped.

The workflow also has no way to republish without a code change, so the first hosted-built
image, or a rebuild for a patched base image, has to wait for the next commit.

## Solution

Run the job on `ubuntu-24.04-arm`. Before main pushes `:latest`, wait until every older,
unfinished main run of this workflow has finished, and refuse to push if that cannot be
confirmed. Add a manual trigger that publishes like a push. Give branch builds a clear tag
mapping: main publishes `:latest`, Dependabot branches publish `:dependabot`, and every other
branch publishes `:dev`. Use a Docker Hub layer cache so hosted builds, which start with no
local Docker cache, stay fast.

## User Stories

1. As the repo maintainer, I want every build to run on a GitHub-hosted `ubuntu-24.04-arm`
   runner and produce an `arm64` image, so that CI no longer uses the production Pi's RAM
   and CPU.
2. As the repo maintainer, I want main to publish `:latest` in merge order even when merges
   land minutes apart, so that Watchtower never deploys an older image over a newer one.
3. As the repo maintainer, I want a main run to push nothing when it cannot confirm that
   older main runs have finished, so that a GitHub API failure cannot cause an out-of-order
   `:latest`.
4. As the repo maintainer, I want Dependabot branches to publish `:dependabot` and every
   other branch to publish `:dev`, and no branch to publish `:latest`, so that branch builds
   are pullable for testing without touching production.
5. As the repo maintainer, I want to start a run by hand that republishes `:latest` from main
   with no code change, and that pushes the branch's own tag when started on a branch, so
   that I can rebuild for a patched base image or prove a branch builds.
6. As the repo maintainer, I want the first hosted-built `:latest` deployed to the Pi and the
   next 18:00 Reminder run to complete cleanly, so that I know the hosted image works in
   production.
7. As the repo maintainer, I want hosted builds to reuse cached image layers, so that each
   run doesn't reinstall Firefox from scratch and hit the retry timeout.

## Implementation Decisions

- **Image tag script** (new, `.github/scripts/`): takes a branch name and prints the image
  tag: `main` gives `latest`, a name starting `dependabot/` gives `dependabot`, anything else
  gives `dev`. It is the single place the mapping lives. The workflow's tag step calls it
  instead of inlining the logic.
- **Wait-for-older-main-runs script** (new, `.github/scripts/`): lists this workflow's runs
  on main with `gh api "repos/$GITHUB_REPOSITORY/actions/workflows/<file>/runs?branch=main&per_page=100"`
  and filters with `jq` for runs whose id is lower than `GITHUB_RUN_ID` and whose status is
  not `completed`. It does not filter by event, because manual main runs publish too.
  - It polls every 20 s until no older run is unfinished, then exits 0.
  - It fails closed: a failed `gh` call or an empty or malformed answer counts as "not yet
    clear" and is retried on the next poll.
  - At its limit (30 min) it exits 1 with an `::error::` line naming the runs it was waiting
    for, or saying the check never succeeded, so nothing is pushed.
  - The workflow file name, poll interval and limit come from environment variables with
    those defaults, so tests can shorten them.
- **Docker Build/Publish workflow** (modified):
  - `runs-on: ubuntu-24.04-arm`. The job name `ARM64_App_Image_Build_and_Push` is unchanged.
  - Adds `workflow_dispatch:` with no inputs. The `push` trigger on all branches is
    unchanged. There is still no `pull_request` trigger: it would build every PR twice, and
    every PR here comes from a branch in this repo.
  - Concurrency keyed on the run id for main and on the ref for branches. Each main run has
    a group of its own, so none is ever cancelled or held pending, and the wait script alone
    orders their pushes; superseded branch runs are cancelled. A single shared group with
    `cancel-in-progress: false` was rejected because GitHub keeps only one pending run per
    group, so the middle of three quick merges would be cancelled and never published.
    Keying on the commit was rejected for the same reason: three runs of one commit (a push
    and two manual runs) would cancel the middle one.
  - Job permissions `contents: read` and `actions: read`; the wait script needs the latter.
  - The wait step runs before the login/build/push step, only when the ref is main and the
    event is `push` or `workflow_dispatch`, with `GH_TOKEN: ${{ github.token }}` and a step
    `timeout-minutes` longer than the script's own 30 min limit.
  - `docker/setup-buildx-action@v4` (node24) creates a `docker-container` builder, which the
    registry cache needs.
  - The build uses `--cache-from` and `--cache-to type=registry,ref=<image>:buildcache,mode=max`.
    The `type=gha` cache was rejected: the build is a plain `run:` command inside
    `nick-fields/retry`, which doesn't get the cache tokens, so it would need another
    third-party action to expose them. The registry cache reuses the existing Docker Hub login.
    Watchtower follows `:latest` only, so it ignores `:buildcache`.
  - A manual run builds with `--no-cache`, so a rebuild for patched packages reinstalls
    them rather than reusing the cached `apt-get` layer; it still writes a fresh cache.
  - The retry step's `timeout_minutes` goes from 5 to 15 to allow for a build with an empty
    cache.
  - The `Docker info` step is removed. It printed the runner's Docker state, which is not
    useful on a fresh hosted runner.
- Deploy is unchanged: Watchtower on the Pi pulls `:latest`. To deploy at once, run
  `docker compose pull` and `docker compose up -d --no-deps` on `pi@pi-desktop`.

## Testing Decisions

- The two scripts are the test seams. Tests run each script as a subprocess, giving it
  arguments and environment variables and checking its output and exit code. They test
  behaviour, not the workflow's YAML structure.
- The image tag script is tested for `main`, a `dependabot/...` branch, an ordinary branch,
  and names that only look similar (`main-fix`, `feature/dependabot-config`).
- The wait script is tested with a fake `gh` placed first on `PATH`, which replays a scripted
  sequence of answers, and with a poll interval and limit of a second or less. Cases: no older
  runs; an older run that finishes on a later poll; newer runs and completed runs ignored; a
  failed `gh` call followed by success; an empty answer; and the limit reached, which must
  exit 1 and name the waiting runs.
- Prior art: `tests/test_logging.py` already runs a subprocess from pytest.
- Workflow-level behaviour is verified by real runs: a branch push builds on hosted ARM and
  pushes `:dev`; a second push shows the cache in use; after merge, a manual main run
  republishes `:latest` as `arm64` with a new digest; the deploy is checked on the Pi through
  the next 18:00 Reminder run.

## Out of Scope

- Removing the self-hosted runner from the Pi. That follows once the deploy is verified,
  with separate approval.
- Adding tests, lint or type checks to CI. The workflow stays build-and-publish only.
- Branch builds racing for `:dev` or `:dependabot`. Two branches building at once can
  overwrite each other's tag, and the last push wins. This is accepted because nothing
  deploys those tags.

## Further Notes

Known limits of the merge-order fix:

- Re-running a superseded main run still overwrites `:latest` with its older image, because
  the older runs it waits for have all finished by then.
- Only the newest 100 main runs are checked. An unfinished run older than that would be
  missed; in practice main runs finish within minutes.
- The 30 minute limit is shorter than an older run's worst case (its own wait plus three
  15 minute build attempts). A newer run that gives up pushes nothing; the next commit or a
  manual run publishes it.

Going back to the Pi is not a one-line change. It means registering a new self-hosted runner
and setting `runs-on` back, and the Pi then needs `gh` and `jq` for the wait step and
`docker buildx` with the `docker-container` driver for the registry cache.
