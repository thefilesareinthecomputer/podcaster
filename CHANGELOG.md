# Changelog

What each release changes, newest first. Work merged into `develop` goes under Unreleased;
the release PR into `main` turns that heading into the version.

## Unreleased

- `develop` is now the default branch; `main` takes changes only by a release PR from it.
- CHANGELOG.md added; `.kg/`, `.claude/inbox/` and local settings files are gitignored.
- Security: `--fetch` refuses every address that is not publicly routable. The old list of
  private ranges let `0.0.0.0`, IPv4-mapped IPv6 loopback (`::ffff:127.0.0.1`) and carrier
  NAT addresses through.

## v0.4.2 - 2026-12-12

- Dropped torch (about 540 MB): misaki's `en` extra is replaced by the four parts Kokoro uses.
- Each release ships `constraints.txt`, and both install lanes pass it with `-c`, so installs get
  the versions the tests ran against. CI refuses a stale copy.

## v0.4.1 - 2026-12-11

- README documents both install lanes: from GitHub at a tag, and from a clone at the tag.

## v0.4.0 - 2026-12-11

- Renders and the mlx_lm writer never reach the network; `podgen download` is the only model fetch.
- New commands: `check`, `download`, `info`. `--json` and `--dry-run` where a program reads or
  writes; one exit-code table, with engine unavailable moved from 2 to 13.
- `PODGEN_HOME` holds the lock and the first-render markers.

## v0.3.0 - 2026-12-11

- Tagged releases on every PR into `main`, installed with a regular (non-editable)
  `uv tool install`. `render --fixture` and `--version` added.
- An engine that cannot run on this machine exits with its reason instead of a traceback.
