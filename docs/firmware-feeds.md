# Firmware release feeds

The legacy firmware indexes are `/releases/latest.json` and `/releases/<channel>.json`. The optional versioned indexes use the same JSON shape under `/releases/v2/`. `/releases/v2/bridge.json` records the exact immutable bridge release and asset digests for each channel.

Before the split is activated, v2 offers the same gzip releases as legacy, with additional per-asset `ota` capability metadata and no `bridge.json`. This lets a feed-aware bridge use v2 immediately after commit while blocking zstd-only publication.

Release CI inspects each Mender image and delta and publishes a `.ota-v2.json` sidecar. The indexer verifies its size and SHA-256 against the release, then checks each described asset's size, hash, identity and mandatory capability declarations before adding its policy to v2. Reviewed historical metadata is pinned in `.github/ota-v2-backfill.json` to exact artifact hashes. Assets without metadata remain visible for other consumers but are ineligible for capability-aware OTA clients; their compression is not guessed from filenames. Legacy indexes are unchanged.

The deploy workflow pins Stable to `v1.4.3` and Testing to `testing-20261119T163323`. Nightly remains current in both feeds until `OTA_NIGHTLY_BRIDGE_TAG` names a qualified Nightly release. `bridge.json` lists only pinned channels. The generator fetches bridges by exact tag outside the rolling release-list limit and rejects missing, unpublished or incomplete bridges.

With the split active, the legacy per-channel lists stop at their respective bridge. Older entries remain available as possible delta hops, but no newer release is advertised there. The v2 lists carry the ordinary current releases and retain the exact bridge even after it falls outside the rolling release window. The downloads website displays the v2 latest versions; older installers continue to see the legacy bridge. The build verifies every live index and bridge manifest after deployment.

The feed split does not change firmware compression. Zstd-only publication still requires all three bridge pins. If a release carrying a `.ota-zstd.json` marker is visible while any pin is missing, index generation fails. Generation also rejects any marked release inside a legacy list.

The split must only be activated after the bridge artifacts are confirmed gzip-compatible, the necessary releases are retained, and both MDB and DBC have booted and committed a bridge in acceptance testing. A delta chain that merely reconstructs a bridge as an intermediate file is not a bridge boot. Do not replace or modify published bridge assets. Protect the Nightly bridge from release/tag cleanup for as long as any legacy client may need it.

A feed-aware updater switches only after its rootfs marker, running image and committed Mender identity agree and there is no unresolved activation. Once selected, v2 errors do not fall back to legacy, so v2 must be available before a feed-aware bridge is offered. Custom updater feeds are not changed.

The automatic legacy-feed bridge supports the stable v1.0.0 and later client line. Pre-v1.0 update-service versions that query GitHub Releases directly do not consult this index and are outside the automatic migration guarantee; they need separate migration or recovery.

## Capability anchors

An updater offers a zstd release only if its running image declares `payload.zstd` in `/usr/share/librescoot/ota-supported-capabilities`. Bridges and older images lack that declaration, so they can only install gzip releases. Each channel therefore needs a capability anchor: a published gzip release that ships the declaration. A client installs the anchor first and reaches zstd releases from there.

Anchors are pinned per channel through the repository variables `OTA_STABLE_CAPABILITY_TAG`, `OTA_TESTING_CAPABILITY_TAG` and `OTA_NIGHTLY_CAPABILITY_TAG`. The generator fetches each configured anchor by exact tag and requires a published release with the channel's tag pattern, digested gzip full images for MDB and DBC, no `.ota-zstd.json` marker and verified OTA metadata whose full images need nothing beyond `artifact.mender-v3` and `payload.gzip`. The anchor is always kept in that channel's v2 list, sorted by publication time, even after it falls outside the rolling release window. Whether the image actually ships the declaration is not visible in the release metadata; only pin a release that has been confirmed to carry it.

`/releases/v2/bridge.json` records the validated anchors in a separate `capability_anchors` object, keyed by channel, next to the unchanged `bridges`. Channels without an anchor are absent from it, and an anchor requires its channel's bridge pin. Release builds read this object and keep a channel gzip until its anchor is recorded. If any release in a channel's v2 list carries a `.ota-zstd.json` marker while that channel has no anchor, index generation fails. Protect anchors from release/tag cleanup for as long as their channel offers zstd releases.
