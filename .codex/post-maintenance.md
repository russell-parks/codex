# Codex fork post-maintenance instructions

These instructions belong to `fork-maintenance/bootstrap` and travel with the patch stack. Keep repository-specific release policy here rather than in the shared skill.

## After maintenance

Report the rebuilt integration commit and verification results. Build or publish releases only when requested by the user; a routine maintenance run does not authorize publication. Honor publication authorization already given in the session.

## Historical release builds

- Resolve the exact upstream `openai/codex` release tag `rust-v<VERSION>` and its peeled commit SHA. Build each `release/fork-<VERSION>` from that SHA and apply the active manifest features in order, resolving compatibility issues on the owning fork branches. Do not substitute current integration as the historical base.
- Check that the upstream release contains the worktree foundation and the later model-callable TUI worktree tools needed by our extension. Report missing support before selecting historical versions. Select missing published stable releases from the current upstream/fork comparison rather than reusing a previous maintenance run's release list.
- Verify the affected crates and features, then build and smoke-test the actual packaged runtime. Include required helpers, resources, executable permissions, source/version metadata, and checksums.

## GitHub Releases

- A pushed tag or an Actions artifact is not a completed release. Publish a GitHub Release at `fork-v<VERSION>` in `russell-parks/codex`, titled `<VERSION>` to match upstream.
- Fetch the matching upstream release body and preserve it in full. Append clearly labeled fork features and fixes derived from the active branches actually included in this build. Exclude inactive features and distinguish temporary workarounds from new features.
- Publish stable versions with `draft=false` and `prerelease=false`. Only the newest stable version should become latest; historical backfills must not replace a newer latest release.
- Upload only binaries built from our fork. Report supported platforms explicitly; do not copy upstream binaries as if they contain our changes. Current published assets cover macOS arm64.
- Preserve existing release tags and asset names used by Homebrew. Never silently replace published binaries or checksums. For a correction, inspect the existing release and update its metadata or notes without recreating its assets.
- Verify the published title, body, stable/latest status, asset downloads, and checksums. Report links to the actual Releases.

## Homebrew

Maintain our recipes in `~/src/russell-parks/homebrew-tap` (`russell-parks/homebrew-tap`). The `codex-fork` formula follows our latest stable build; `codex-fork@<major>.<minor>` recipes pin their minor series. Keep the three most recent series current and preserve older recipes. Keep them keg-only because they share the `codex` command with the upstream cask. Pin real fork release asset URLs and SHA256 values, and verify packaging and formula behavior before publishing tap updates.

## Build and publication mechanisms

All compilation, compiled tests, package assembly, and runtime smoke tests must run on GitHub-hosted Actions runners. Do not run Cargo, Bazel, or other compilation locally. Local work is limited to source maintenance, static inspection, release coordination, and downloading published metadata or packages when needed. Check the actual workflow at the selected release ref: integration artifacts alone do not publish a release, and the inherited upstream workflow expects `rust-v*` tags and upstream infrastructure. GitHub Actions previously rejected dispatches as disabled for this repository; verify its current state rather than assuming the problem persists or a tag triggers a build. Apply the release policy above regardless of the build mechanism.


## Release backfills and platform coverage

- Process published stable upstream releases in version order, recording each exact peeled upstream tag SHA and the active patch sources. Build each fork branch directly from its matching upstream tag; do not substitute the current integration tree.
- Require GitHub verification and native package smoke tests for macOS x86_64 and arm64, Windows MSVC x86_64 and arm64, and Linux musl x86_64 and arm64. Include runtime helpers, SHA256 checksums, and source provenance.
- Publish an immutable fork release only after its complete GitHub build run succeeds. Preserve the full upstream release notes, then append the included fork features, fixes, supported platforms, and build evidence.
- Update the Homebrew default and its three most recent minor-series formulas from published fork assets and verified checksums; retain older formulas. Run formula installation tests on GitHub.
- Finish historical backfills before rebuilding integration/latest from the synced local main and the active manifest entries.
