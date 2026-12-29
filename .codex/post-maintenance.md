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
- Upload only binaries built from our fork. Report supported platforms explicitly; do not copy upstream binaries as if they contain our changes. Require macOS arm64/Intel, Windows MSVC arm64/x86_64, and Linux musl arm64/x86_64 packages; state that these fork packages are unsigned.
- Preserve existing release tags and asset names used by Homebrew. Never silently replace published binaries or checksums. For a correction, inspect the existing release and update its metadata or notes without recreating its assets.
- Verify the published title, body, stable/latest status, asset downloads, and checksums. Report links to the actual Releases.

## Homebrew

Maintain our recipes in `~/src/russell-parks/homebrew-tap` (`russell-parks/homebrew-tap`). The linkable `codex` formula follows the highest stable semantic version published as a verified `fork-v<VERSION>` release, even when upstream has newer releases. Never mark the default formula keg-only or force an overwrite of an existing command. Keep `codex@<major>.<minor>` recipes keg-only and pinned to their minor series. Keep the three most recent series current and preserve older recipes and existing compatibility aliases. Pin real fork release asset URLs and SHA256 values, and verify packaging and formula behavior before publishing tap updates.

The separate keg-only `codex@latest` formula follows verified `integration/latest` snapshots. Publish each complete six-platform build as an immutable prerelease at `integration-<full fork SHA>`; never mark it as the latest stable release. The integration workflow requests publication after its source checks and six native package jobs pass. A historical build must continue using stable `fork-v<VERSION>` publication.

After rebuilding integration, verify the successful build and its snapshot release, then dispatch `update-latest.yml` in `russell-parks/homebrew-tap` to promote it. That workflow also checks twice hourly. It verifies source and package provenance, tests the candidate on all four native Homebrew platforms, then advances only `Formula/codex-latest.rb` (installed through the `codex@latest` alias) if the integration SHA and tap base are still current. A changed branch during testing requires another promotion run. Do not mix packages between builds or substitute a source build on this machine.

## Build and publication mechanisms

All compilation, compiled tests, package assembly, and runtime smoke tests must run on GitHub-hosted Actions runners. Do not run Cargo, Bazel, or other compilation locally. Local work is limited to source maintenance, static inspection, release coordination, and downloading published metadata and checksums when needed. Check the actual workflow at the selected release ref: integration artifacts alone do not publish a release, and the inherited upstream workflow expects `rust-v*` tags and upstream infrastructure. Keep inherited upstream workflows disabled in the fork's Actions settings. Check for newly inherited workflows on sync. If GitHub reports that Actions is disabled despite enabled settings, check the fork's Actions tab for a re-enable prompt before contacting Support. Apply the release policy above regardless of the build mechanism.


## Verified build and publication workflow

- Process one stable release at a time in ascending version order. After verifying publication, promote that version in the tap and pass its install checks before dispatching the next build. Reuse a matching published release or successful build with six unexpired artifacts. A skipped duplicate run points to the original run in its summary and cannot itself be used for publication.
- Build the exact `release/fork-<VERSION>` commit with `gh workflow run integration-artifact.yml -R russell-parks/codex --ref release/fork-<VERSION> -f ref=release/fork-<VERSION>`. Stable branch pushes do not request builds. The dispatch branch must identify the exact source so the recorded run SHA matches publication. Keep all six platforms, the two-job matrix limit and the shared architecture queues. Superseded integration builds may be cancelled, but releases and publications must finish. Read the Rust channel from that source tree, install the matching compiler and target, and require source verification plus all six native package jobs before publication.
- Publication tooling can be corrected without changing a verified historical build. Dispatch the workflow from its maintained `ci/integration-artifact` branch with `ref=release/fork-<VERSION>` and `publish_run_id=<SUCCESSFUL_BUILD_RUN_ID>`. Record the workflow revision separately from the exact fork build SHA. The workflow checks out that built source and publication tooling from the selected workflow revision.
- Use the release ID returned by GitHub when creating a draft; a new draft may not yet appear in tag or release-list lookups. Resume only a draft with the same source SHA and matching uploaded asset hashes. Require its complete asset set and verify the published tag points to the exact built commit. Never replace a conflicting draft, tag, or published asset silently.
- Standard macOS ARM64 runner queues can fail before a runner is acquired. Inspect job annotations, distinguish capacity failures from compilation failures, and retry or change the GitHub-hosted ARM64 image when needed. Native ARM64 smoke tests remain required. Do not use this machine as a fallback.
- Homebrew Intel archive names need an explicit version inside their `on_intel` blocks because `x86_64` can be mistaken for the version. Keep `livecheck` and any `keg_only` declaration before platform blocks, and let GitHub's native install tests and Homebrew audits verify the generated recipes.

## Release backfills and platform coverage

- Process published stable upstream releases in version order, recording each exact peeled upstream tag SHA and the active patch sources. Build each fork branch directly from its matching upstream tag; do not substitute the current integration tree.
- Require GitHub verification and native package smoke tests for macOS x86_64 and arm64, Windows MSVC x86_64 and arm64, and Linux musl x86_64 and arm64. Include runtime helpers, SHA256 checksums, and source provenance.
- Publish an immutable fork release only after its complete GitHub build run succeeds. Preserve the full upstream release notes, then append the included fork features, fixes, supported platforms, and build evidence.
- Update the Homebrew default and its three most recent minor-series formulas from published fork assets and verified checksums; retain older formulas. Run formula installation tests on GitHub.
- Finish historical backfills before rebuilding integration/latest from the synced local main and the active manifest entries.
