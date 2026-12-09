# sbx kit: opencode

Docker Sandboxes kit for running OpenCode with the AVA provider in any project:

    sbx run opencode

The `kit.shortcuts.opencode` setting points at this directory, so the bare
agent name resolves here instead of `docker.io/sbx/opencode`. To go back to
the stock kit: `sbx settings unset kit.shortcuts.opencode`.

## What it does

The descriptor builds `FROM docker.io/sbx/opencode:latest` and writes
`opencode.json` at sandbox creation with:

- the AVA provider (`ava-coding.aidia.it`), authenticated through the sbx
  proxy from the global `AVA_API_KEY` secret (never exposed to the sandbox)
- yolo permissions: one wildcard allow rule, with one exception: `git push`
  is denied, so the sandbox never touches origin. The container is the
  guardrail; the workspace mount is still the real repo, so git history and
  snapshots are the undo path
- the AVA CLI plugins (`ava-usage`, `ava-brand`) from dotfiles, vendored into
  `files/plugins/` by `scripts/sync-sbx-kit.mjs`, plus the `cli.json` that
  loads them
- slash commands: a startup hook generates one wrapper per linked skill with
  the same template as `scripts/sync-opencode-commands.mjs`. The skills store
  flattens the bucket folders, so the sandbox gets a wrapper for every linked
  skill, not just the engineering bucket
- the sbx MCP gateway block, same as the stock kit ships

Skills are not listed in the config: the sbx skills store, fed from this
repo with `sbx skills add`, links them read-only into the agent's global
skills directory at start. Refresh with `sbx skills update`.

## Maintenance

The next sandbox creation rebuilds the kit from source, so editing the
descriptor is enough. The stock kit is pinned by the `FROM` line only at
image level; `latest` keeps following upstream releases. If the stock kit
changes its gateway settings, mirror them in the `mcp` block here.

After changing a plugin in dotfiles, run `node scripts/sync-sbx-kit.mjs` and
commit the vendored copies: the kit image carries them, so nothing is fetched
at sandbox create.
