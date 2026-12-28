# CI runner environment shims

The self-hosted runners in `compose.invest-hub.yml` mount these files at
`/home/github-runner/work/.env` **read-only**. The existing deploy workflows
still run `source ../.env`; these shims export the required values to the
workflow shell. Each line is also valid Docker Compose env-file syntax and
fails closed when a required value is missing. The shims contain no credentials.

Each runner receives only the variables required by its repository's Compose
file through name-only `environment` entries in `compose.invest-hub.yml`,
inherited from the deployment's `--env-file`:

- `github-runner`: Invest Hub deployment variables.
- `data-hub-runner` and `report-hub-runner`: the shared Data/Report Hub Compose
  variables.

`TZ` is deliberately optional and remains name-only so application defaults
still apply when it is unset. Do not replace a shim with a symlink or bind mount
of the repository's full `.env`; that would restore broad credential exposure.

The runner image is pinned to the tested Actions Runner 2.339.1 digest. Keep the
image, environment allowlists, and shims in sync when adding a deployment
variable. Validate with:

```bash
python3 tests/test_ci_runner_env.py
docker compose --env-file .env -f compose/compose.invest-hub.yml config --quiet
```
