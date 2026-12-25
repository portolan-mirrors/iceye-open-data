# ICEYE SAR Open Data: a Portolan mirror

[Open in data browser](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/iceye-open-data/catalog.json) ·
[Source repository](https://github.com/portolan-mirrors/iceye-open-data) ·
[Report a problem](https://github.com/portolan-mirrors/iceye-open-data/issues) ·
[Hosting repository](https://source.coop/portolan-mirrors/iceye-open-data)

This repository builds a [Portolan](https://www.portolan-sdi.org/) catalog of
[ICEYE's SAR Open Data](https://registry.opendata.aws/iceye-opendata/): X-band
SAR scenes in ten imaging modes (Spot, Spot Fine, Spot Precise, Spot
Extended Area, Dwell, Dwell Fine, Dwell Precise, Stripmap, Scan, Scan Wide)
and an interferometric stack over Tenerife. Each scene carries ICEYE's
products: GRD (ground-range amplitude), SLC (complex slant-range image),
CSI and VID (sub-aperture colour image and video), a quicklook, ICEYE's
metadata JSON, and on a few scenes CPHD, SICD and SIDD. The catalog
publishes to [Source Cooperative](https://source.coop/portolan-mirrors/iceye-open-data)
at `https://data.source.coop/portolan-mirrors/iceye-open-data/catalog.json`.

The product files (7.25 TB in 11,395 objects, December 2026) stay in
ICEYE's public bucket `iceye-open-data-catalog` in `us-west-2`. The catalog
links to them in place. This mirror hosts the STAC JSON, one stac-geoparquet
item index per collection, footprint tiles, an overview mosaic per
collection, styles, thumbnails and docs. The data is licensed
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) by ICEYE. Contact:
[nissim@radiant.earth](mailto:nissim@radiant.earth).

## What the build does

ICEYE's static STAC 1.0.0 catalog offers the same scenes three ways: one
`iceye-sar` collection with every scene, ten collections by imaging mode
(`iceye-sar-by-mode`), and one stack collection (`iceye-sar-by-stacks`)
that adds 18 interferometric pair items. `tools/build.py` mirrors the mode
and stack collections, each item once, and checks that every `iceye-sar`
item is in one of them. It fails on a duplicate id, a vanished collection or
an asset that names no object in the bucket listing. It then:

- upgrades the items to STAC 1.1.0 and SAR extension v1.3.0, sets
  `sar:product_type` per product asset, moves `raster:bands` to v2 `bands`
  on the GRD asset, and drops the `sar.iceye.com` product-spec schemas,
  which the items fail (they need `iceye:*` fields that only the product
  JSON has). Upstream items fail STAC validation; these pass;
- adds `file:size` from the bucket listing and a sha2-256 `file:checksum`
  from `checksums.parquet`, and the COG media type only for GeoTIFFs that
  passed `tools/cog_check.py` (`cogs.parquet`);
- converts every item time to UTC, and groups each collection's items by
  year and then UTC date, so no catalog or collection lists 20 or more
  items or collections directly (a busy year lists more date catalogs,
  which PTL-CAT-001 does not count);
- keeps ICEYE's preview links (CSI PNG, VID GIF) and the links between the
  Tenerife scenes and their pair products;
- computes the extents (upstream gives a whole-world placeholder) and
  summaries, and writes every README and AGENTS.md below the root from
  `tools/docs.py`, with the counts computed and a claim check beside each.

## Items by instrument mode

The check that portolan-data issue 166 asks for: a DuckDB query over the
item indexes counts items by `sar:instrument_mode` (`NULL` is the Tenerife
pair products, which have no mode). Run on the build, 25 December 2026:

```sql
SELECT "sar:instrument_mode" AS mode, count(*) AS items
FROM read_parquet('build/catalog/*/*/items.parquet', union_by_name = true)
GROUP BY ALL ORDER BY items DESC;
```

```text
┌───────────┬───────┐
│   mode    │ items │
├───────────┼───────┤
│ spotlight │   545 │
│ stripmap  │   142 │
│ scan      │    41 │
│ NULL      │    18 │
└───────────┴───────┘
```

## Layout

| Path | Tracked | What |
|---|---|---|
| `catalog/` | yes | Root `catalog.json`, `README.md` and `AGENTS.md` (with placeholders), the logo, the collection thumbnails |
| `tools/` | yes | Fetch, checksums, COG check, build, docs, overviews, indexes, thumbnails, sync, publish |
| `sync/state.json` | yes | The sync record: the listing digest, the table digests, and per collection the items digest and `updated` |
| `sources/` | no | The upstream STAC, the bucket listing, `checksums.parquet`, `cogs.parquet`, `visuals.parquet` |
| `build/catalog/` | no | The published catalog: the above plus, in December 2026, 746 items, 2 group catalogs, 11 collections, 414 year and date catalogs, the generated docs, indexes, tiles and overviews |

## Rebuild and publish

```bash
PY=.venv/bin/python   # uv venv --python 3.12 .venv && uv pip install -r requirements.txt
$PY tools/fetch_upstream.py    # sources/: STAC, listing, published tables
$PY tools/checksums.py         # sha256 of new or replaced product files
$PY tools/cog_check.py         # COG validation of new or replaced GeoTIFFs
$PY tools/visuals.py           # build/visuals/: a map image of each new or replaced GRD
$PY tools/build.py             # build/catalog/: STAC and docs
$PY tools/overviews.py         # build/overviews/: one mosaic of the scene visuals per collection
$PY tools/build_indexes.py     # items.parquet, footprints.pmtiles, overview, checksums
$PY tests/run_all.py           # gates: tests, links, rashid, STAC schemas
$PY tests/test_queries.py      # every documented query, against the build
```

The tools also need GDAL (`gdalwarp`, `gdalbuildvrt`, `gdal_translate`,
`gdal_edit.py`) and tippecanoe, and the gates need rashid (in
`requirements.txt`) and Node with `npm install --global
stac-node-validator@2.0.0`, as in `ci.yml`. Anonymous reads of ICEYE's bucket need no
credentials; with `AWS_PROFILE` set globally, run them under
`env -u AWS_PROFILE`.

`checksums.parquet` holds the sha256 of every object under `data/` with
its key, ETag and size. ICEYE uploaded almost every large file in parts
(4,453 multipart ETags, 7.246 TB), so the ETags are not digests.
`tools/checksums.py` streams through sha256 only the objects whose ETag or
size changed. The first run streamed the whole archive, 7.25 TB, in about
2.4 hours (143 minutes on 2026-12-25) with 16 streams in us-west-2. The table is published at the
catalog root, and `tools/fetch_upstream.py` starts from the published copy,
as it does for `cogs.parquet`.

ICEYE's rasters carry ground control points and no geotransform, so a web
map that reads COGs directly (portolan-browser) draws none of them.
`tools/visuals.py` derives a `visual` asset for each scene with a GRD: the
GRD's calibrated beta0 in dB, warped to Web Mercator and stretched over the
collection's fixed range (`VISUAL_DB` in `tools/site_config.py`), as an
8-bit RGBA COG of at most 2,048 pixels a side, published under `visuals/`
(about 4 MB a scene, 3.2 GB for the 728 scenes in December 2026).
`sources/visuals.parquet` records each image's GRD ETag and rendering
version, so a sync draws only new or replaced scenes; it is published at
the catalog root and fetched like the other tables. A change to a dB range
or to the method redraws that collection's scenes.

`tools/overviews.py` averages each scene's visual to the collection's
pixel (`OVERVIEW_M`: 100 m for Spot and Dwell, 200 m for Stripmap, 400 m
for Scan, 800 m for Scan Wide, 20 m for the Tenerife stack) and mosaics
them, newest on top, into a sparse COG with the `visual` and `overview`
roles. A collection whose visuals did not change reuses the published
overview after checking its checksum and its title, which names the
method.

The Spot and Dwell thumbnails are contact sheets of six scenes, drawn by
`tools/contact_sheet.py` from the visuals; the others are footprint maps
from `tools/thumbnails.sh`.

After a style change, re-render the thumbnails with `tools/thumbnails.sh`
(needs a running chiitiler) and look at each image. Then run
`tools/build.py` and `tools/build_indexes.py` again, so the thumbnail
checksums match the new bytes, and run the gates again. Commit the images.

`tools/build.py` reads `sync/state.json`. A collection whose items match the
recorded digest keeps its recorded `updated`, so it rebuilds byte for byte.
CI writes to the real bucket (`write_prefix` in `catalog.publish.yaml`)
with the org OIDC role. A maintainer publishes a docs or build change by
hand through the Source Cooperative gateway with `source-coop` CLI
credentials, through an AWS profile whose `credential_process` refreshes
them (do not export them into the shell). The dry run uses the same
endpoint and credentials as the upload, so it lists what the upload will
change:

```bash
# ~/.aws/config:
#   [profile source-coop-proxy]
#   credential_process = source-coop creds
#   endpoint_url = https://data.source.coop
#   region = us-west-2
(
  export AWS_PROFILE=source-coop-proxy \
    PUBLISH_WRITE_PREFIX=s3://portolan-mirrors/iceye-open-data \
    PUBLISH_ENDPOINT_URL=https://data.source.coop
  $PY tools/publish.py              # dry run
  $PY tools/publish.py --confirm    # upload
)
```

The subshell keeps the Source Cooperative endpoint and credentials out of
later commands, such as the next anonymous read of ICEYE's bucket.

## How this mirror stays current

ICEYE says "new data is added frequently"
([Registry of Open Data on AWS](https://registry.opendata.aws/iceye-opendata/))
and states no schedule. So `.github/workflows/sync.yml` runs weekly, Mondays
at 06:40 UTC, with no person or agent in the loop:

1. **Probe.** `tools/sync.py probe` lists the whole bucket anonymously
   (about 12 LIST requests) and hashes every key, ETag, size and
   LastModified. When the hash equals `upstream_digest` in
   `sync/state.json`, the run ends. It downloads nothing.
2. **Prepare.** `tools/sync.py prepare` fetches the STAC files whose ETag
   changed, hashes the new and replaced product files (`--max-tb 2`),
   validates the new GeoTIFFs, renders the `visual` of each new or replaced
   GRD (`tools/visuals.py`), and builds. The build hashes each
   collection's items and compares the hash with the state, so it knows
   which collections changed and gives only those a new `updated`. It
   rebuilds the overviews of collections whose visuals changed and
   reuses the published ones otherwise. It writes the new state.
3. **Gate.** `tests/run_all.py`, the same gates as `ci.yml`.
4. **Publish.** The job assumes the org role
   `arn:aws:iam::939788573396:role/source-coop-portolan-mirrors` through
   GitHub OIDC. It needs no repository secret. `tools/publish.py` uploads
   only the files whose bytes changed, data before metadata.
5. **Check.** A separate job, with no cloud credentials, runs
   `tests/test_queries.py --live`: every documented query and claim check
   against the bucket.
6. **Commit.** A second job, with write access to the repository and no
   cloud credentials, commits `sync/state.json` to `main`.

A failed run opens the issue "Scheduled sync failed", or comments on it. A
new upstream collection opens "Upstream lists a collection this mirror does
not carry". Run the workflow by hand with `force` to rebuild without an
upstream change and republish (`tools/sync.py prepare --publish`; only
differing bytes upload), or with `dry_run` to see which collections
changed.
Locally:

```bash
env -u AWS_PROFILE $PY tools/sync.py probe
env -u AWS_PROFILE $PY tools/sync.py prepare --dry-run
```

Things the sync does not do:

- It does not adapt the build to a new upstream shape. A new asset key, a
  duplicate id or a vanished collection fails the build, so the run fails
  and opens the issue. A new collection is reported and not mirrored until
  a maintainer adds it to `tools/site_config.py`.
- It keeps no archive of earlier item indexes. ICEYE's archive only grows;
  every item JSON stays published, and git keeps every state.
- It does not render thumbnails, which need chiitiler and a person to look
  at them. Re-render by hand (`tools/thumbnails.sh`) when a collection gains
  scenes in new places, and commit them.
- A failed run never commits. If it failed after `tools/publish.py` ran,
  the bucket is ahead of git: the run saved the state it published from as
  the `sync-state` artifact. Copy it to `sync/state.json`, commit it, and
  run the workflow with `force`, which republishes from a fresh build and
  uploads only the bytes that differ.
- The first full hash of the archive is a bootstrap, done by hand in
  us-west-2 and published with the catalog. The `--max-tb 2` guard makes a
  runner that finds no published table fail instead of starting it.
- GitHub disables a schedule after 60 days without repository activity. A
  sync commits only when the upstream listing moved, so a long upstream
  pause can lapse the schedule. Re-enable it from the Actions tab.

## Checks

- `ci.yml` builds the catalog from the upstream STAC on every pull request
  and runs the unit tests, rashid, stac-node-validator and the link check.
- `docs-check.yml` reads the published docs from the bucket and runs every
  SQL block and claim check in them against the published item indexes,
  weekly and after each push to `main`. It keeps one issue open while a
  query fails.
- `links.yml` runs the Portolan link checker.
- `sync.yml` keeps the mirror current (above).
