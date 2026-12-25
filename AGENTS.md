# AGENTS.md

## This Repository

The git-backed Portolan mirror of ICEYE's SAR Open Data
(portolan-data issue 166). It publishes to
`s3://portolan-mirrors/iceye-open-data` and is served at
`https://data.source.coop/portolan-mirrors/iceye-open-data/`. Contact:
nissim@radiant.earth.

### The publish boundary

`build/catalog/` is the published catalog (`publish_dir` in
`catalog.publish.yaml`). `tools/build.py` writes it: a copy of `catalog/`
plus the generated items, collections, subcatalogs and READMEs. Everything
in `build/catalog/` is published and nothing outside it ever is. Do not add
a path outside `publish_dir` to `tools/publish.py`.

`catalog/` holds what people write by hand: the root `catalog.json`,
`README.md` and `AGENTS.md` (with `@...@` placeholders that
`tools/docs.py` fills), the logo, and the collection thumbnails. Every
other published file is generated. Edit `tools/site_config.py` and
`tools/docs.py`, never a file in `build/`.

### Generated files stay out of git

The item JSON, the collection and subcatalog JSON, the generated READMEs
and agent guides, `items.parquet`, `footprints.pmtiles`, `overview.tif`
and the source tables (`checksums.parquet`, `cogs.parquet`) are generated
and gitignored. The thumbnails are the exception: they are committed,
because a render needs chiitiler and a person must look at each image.

### Link in place

The product files stay in ICEYE's bucket (`iceye-open-data-catalog`,
us-west-2). Never copy them. A GeoTIFF is typed as a COG only after it
passed `tools/cog_check.py`. The 174 Tenerife pair GeoTIFFs fail it, so
they keep the GeoTIFF type and the `source` role (PORTO-FMT-045).

### Publishing

Two paths publish, and both use `tools/publish.py`, never `portolan push`.
The weekly `sync.yml` workflow republishes what changed upstream, with the
org OIDC role (`README.md`, "How this mirror stays current"). A change to
the build, the docs or the thumbnails is published by hand after it merges
to `main`: the steps are in `README.md`, with `source-coop` CLI credentials
and `PUBLISH_WRITE_PREFIX`/`PUBLISH_ENDPOINT_URL` pointing at the gateway.
Publishing never deletes. Remove a stale object from the bucket by hand.

`sync/state.json` is written only by `tools/sync.py`. Do not edit it by
hand: its digests decide which collections keep their `updated` date.

### The conformance allow-list

`ACCEPTED` in `tests/test_conformance.py` is empty. Never add an entry
without a matching row in `docs/conformance.md` giving the rule, where it
fires, why it is accepted, and the issue tracking its removal.

### Published agent guides

Every claim in a published `AGENTS.md` or README is quoted from ICEYE or
the upstream STAC, measured from the bucket, or computed from the items at
build time, with a claim check beside it where it can go stale. Do not
write a count by hand. Put it in `tools/docs.py`, which computes it.
