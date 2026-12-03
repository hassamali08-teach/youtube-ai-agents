# Aklilu Studio: 21 YouTube AI agents (developer README)

This repo is a Claude Code plugin marketplace (`aklilu-studio`) containing one plugin,
`youtube-studio`, plus Cloudflare Workers for the always-on agents (added in M3).

> Built by [Hassam Islam](https://github.com/hassamali08-teach) (dtek) for a client YouTube channel.
> This is a public showcase copy: client documents, credentials and progress notes are not included.

## Layout

```
.claude-plugin/marketplace.json        marketplace catalog
plugins/youtube-studio/
  .claude-plugin/plugin.json           plugin manifest (bump version on every release)
  .env.example, requirements.txt
  scripts/common/                      shared helpers: locate, config, ffmpeg, elevenlabs
  skills/<name>/SKILL.md (+ scripts/, reference/)
test/                                  helper tests; test/sample-video/ holds the client video (gitignored)
```

## Develop locally (Windows)

```powershell
python -m pip install -r "plugins/youtube-studio/requirements.txt"
python -m unittest discover -s test -v
claude plugin validate .
```

Try the plugin inside Claude Code without installing it:

```powershell
claude --plugin-dir "./plugins/youtube-studio"
```

Or install it from this folder as a marketplace (what the client does, but from GitHub):

```
/plugin marketplace add ./
/plugin install youtube-studio@aklilu-studio
/youtube-studio:setup
```

## Where the `.env` lives

An installed plugin's folder is replaced on every update, so `.env` is **not** kept there.
`config.py` looks for it in this order:

1. `YOUTUBE_STUDIO_ENV` environment variable (full path to a file)
2. The plugin's data folder (`${CLAUDE_PLUGIN_DATA}`, kept across updates); skills pass it with `--data-dir`
3. `plugins/youtube-studio/.env` (developer fallback in this repo)

`/youtube-studio:setup` creates the file from `.env.example` and tells the user where it is.

## Releasing

Bump `version` in `plugins/youtube-studio/.claude-plugin/plugin.json` **and** the matching
entry in `.claude-plugin/marketplace.json`, then add a line to `CHANGELOG.md`.
Clients only receive an update when the version changes.
