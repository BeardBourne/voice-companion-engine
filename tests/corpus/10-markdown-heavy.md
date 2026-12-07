# Release notes

## What changed

> Heads up: the `v2` API is deprecated.

The **cache** layer is now *optional*. Set `CACHE_URL` to enable it, e.g. `CACHE_URL=redis://localhost:6379`.

### Breaking

`config.yml` moved to `~/.config/tool/config.yml`. The old path still works (only until v3.0.0).
