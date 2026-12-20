# DSimbot sandbox image

Execution image used by the LangBot Box Docker backend for Agent workspaces and skills.

- Local image name: `dsimbot-sandbox:latest`
- Upstream source: [langbot-app/dockerfiles](https://github.com/langbot-app/dockerfiles/tree/main/langbot-sandbox)
- Vendored from upstream commit: `a238fa49e7980573df3ec0934cce6bb0769f24a6`

The Dockerfile is intentionally kept close to upstream. DSimbot-specific additions belong in
`requirements.txt` or a small extra layer, with the smoke test kept passing.

## Build and verify locally

```bash
docker build -t dsimbot-sandbox:latest ./docker/dsimbot-sandbox
docker run --rm --network none dsimbot-sandbox:latest   python -c "import pandas, matplotlib; print(pandas.__version__, matplotlib.__version__)"
```

The image build already runs `tests/smoke_test.py` inside the fresh image: pandas CSV processing,
Matplotlib Agg rendering and Noto CJK font coverage.

## Use it in LangBot

Set the local Box image in `data/config.yaml` (or the `BOX__LOCAL__IMAGE` environment variable):

```yaml
box:
  local:
    image: 'dsimbot-sandbox:latest'
```

For a runner that pulls from GitHub Container Registry instead, use the published name
`ghcr.io/<owner>/dsimbot-sandbox:latest`. Restart LangBot and recreate existing sandbox
sessions/containers after changing the image; updating LangBot alone does not replace running
sandbox containers.

## CI

`.github/workflows/build-sandbox-image.yml` builds `linux/amd64` and `linux/arm64` and publishes
`ghcr.io/<owner>/dsimbot-sandbox` (latest, branch/sha and release tags) when the repository
has package write access.

## Upstream sync

This directory is a vendored copy from `langbot-app/dockerfiles`. When upstream changes its
Dockerfile or dependency pins, compare the upstream directory and re-apply DSimbot-specific
requirements rather than overwriting our smoke-test expectations. Keep this note updated with
the upstream commit used for the next sync.
