# Map and routing capability index

The capability index is prepared for `/releases/v2/maps-routing.json` and is not enabled by default. The existing `/releases/maps-routing.json`, `/releases/tiles.json`, and flat indexes keep their current formats. Do not publish incompatible tile formats through those legacy indexes: deployed clients do not understand mandatory capability fields there.

The prepared v2 index has `version: 2` and retains the region metadata and the `map` and `routing` fields. A full asset is eligible for inclusion only when an explicit attestation binds its SHA-256 to the region, kind, content format and a nonempty `requires` list. The required token `map.format.<format>` or `routing.format.<format>` cannot be omitted. Missing or unverified metadata never implies compatibility. A null `map` or `routing` means that no attested asset is available.

Compressed routing variants and deltas require their own SHA-256-bound attestations. Their target digest must match the enclosing full asset. Deltas also bind their base digest, identify their patch algorithm and require both `<kind>.format.<format>` and `patch.algorithm.<algorithm>`. This distinguishes an MBTiles canonical stream format from the patch algorithm used on that stream. A compressed variant's codec must agree with its attestation. Unknown extra requirements are preserved for clients to reject.

Attestations use the following shape. The digest keys, formats and tokens below are examples, not claims about published assets:

```json
{
  "version": 1,
  "assets": {
    "<full-map-sha256>": {
      "region": "graz",
      "kind": "map",
      "format": "mbtiles-mvt-v1",
      "requires": ["map.format.mbtiles-mvt-v1"]
    },
    "<compressed-routing-sha256>": {
      "region": "graz",
      "kind": "routing-compressed",
      "format": "zstd",
      "requires": ["routing-compressed.format.zstd"],
      "target_sha256": "<uncompressed-routing-sha256>"
    }
  }
}
```

The deployment generator prepares v2 and all four pinned legacy indexes together when both `.github/map-v2-attestations.json` and `.github/map-legacy-boundary.json` exist. If only one exists, either input is invalid, or any region lacks both a current attested asset and an attested legacy anchor, the build fails before deployment. Release tags are resolved to their Git commits. Assets from producer commits explicitly reviewed in `.github/map-trusted-producers.json` get their declared format requirements derived automatically, including verified deltas and compressed routing files. An unknown producer commit does not confer capabilities: v2 keeps the attested anchor rather than exposing its assets or blocking unrelated releases. The legacy indexes remain pinned to their anchors. Review a producer change and add its new exact commit when its generated formats remain compatible.

Before activation, the map and routing producers must create verified attestations from the actual assets, and the dashboard and installers must enforce the v2 requirements using capabilities of the board and installation environment that will consume them. The installer must check both the target dashboard firmware that will read the data and the actual stage-0 or existing dashboard that will decode the transfer. In particular, a routing graph's Valhalla compatibility and a display map's MBTiles, vector-tile, style and search schema must be qualified rather than inferred from filenames or a decoder's presence. A style may deliberately contain alternative layers, so treating every source-layer name as mandatory can reject a compatible map. Clients must reject missing or unknown mandatory requirements, verify downloads and reconstructed targets, and retain a compatible full fallback.

`.github/build-legacy-map-boundary.py` prepares all four legacy indexes from an explicit per-region set of immutable, digest-pinned full map and routing assets. It refuses incomplete region coverage and strips compressed variants and deltas rather than assume they are compatible. These anchors still require actual compatibility qualification and release retention. The deployment prepares the boundary and v2 output together. A v2 endpoint alone does not protect older clients; the verified legacy boundary must be active before any incompatible new format is published.
