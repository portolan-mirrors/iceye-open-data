# AGENTS.md: ICEYE SAR Open Data

Guidance for AI agents and automated clients. **Every claim here is quoted
from ICEYE or the upstream STAC, or measured from the data.** The counts are
in each collection's README, generated at build time, each with a query that
fails the docs check when it goes stale.

The published root is
`https://data.source.coop/portolan-mirrors/iceye-open-data/catalog.json`.
Each collection directory holds `collection.json`, `items.parquet` (one row
per item, stac-geoparquet), `footprints.pmtiles` (scene polygons and centres
as vector tiles), `footprints.parquet` (the same polygons as GeoParquet),
`overview.tif` and styles.
The item JSON sits under `<year>/<UTC date>/<item id>/`.

## What an item is

A scene item is one ICEYE acquisition. Its assets are the products ICEYE
made from it, all in ICEYE's bucket `s3://iceye-open-data-catalog` (public,
`us-west-2`, anonymous reads). Every asset carries `file:size` and a sha2-256
`file:checksum` that this mirror computed by streaming the file.

| Asset key | Product | Media type | Notes |
|---|---|---|---|
| `grd-cog` | GRD amplitude | COG | 1 band (uint16), ground control points in WGS 84 |
| `slc-cog` | SLC complex image | COG | 2 bands, slant plane, no map projection |
| `csi-cog` | CSI color sub-aperture | COG | 3 bands; Dwell, Spot, Spot Precise, most Spot Fine |
| `vid-cog` | VID SAR video | COG | 25 bands; same scenes as CSI |
| `vid-mp4` | VID as video | `video/mp4` | |
| `qlk-cog` | Quicklook | COG | 8-bit, ground control points |
| `qlk-kml` | Quicklook overlay | KML | |
| `visual` | Map image, derived by this mirror | COG | 8-bit RGBA, EPSG:3857, at most 2,048 px a side; hosted in this catalog under `visuals/`, not in ICEYE's bucket |
| `graphic` | Thumbnail | PNG | |
| `*-json` | ICEYE product metadata | JSON | One per product |
| `cphd`, `sicd`, `sidd` | CPHD, SICD and SIDD | binary, NITF | A few scenes only |
| `coherence`, `interferogram` | Pair coherence and interferogram | GeoTIFF | Tenerife pair items; none of the pair GeoTIFFs is a COG |
| `cca`, `mtc`, `ccc-<image ids>` | Pair change composites | GeoTIFF | Tenerife pair items; the three-date `ccc` keys name their image ids |
| `amplitude-<image id>` | Amplitude of one pair scene | GeoTIFF | Tenerife pair items |
| `thumbnail-cca`, `thumbnail-mtc`, `thumbnail-ccc-<image ids>` | Preview of a change composite | JPEG | Tenerife pair items |

A GeoTIFF gets the COG media type only when rio-cogeo's validator passed it;
`checksums.parquet` and `cogs.parquet` at the catalog root record, per
bucket key, the sha256 and the validation result.

## Item index columns

The item index of each collection has these columns. The `sar:product_type`
of each product is on its asset, not in the properties, because one item
holds several products.

@COLUMNS@

## Read every collection at once

The item indexes, read together. DuckDB reads them over HTTPS with range
requests:

```sql
SELECT collection, count(*) AS items,
       min(coalesce(datetime, start_datetime)) AS first,
       max(coalesce(datetime, start_datetime)) AS last
FROM read_parquet([
  @ITEM_INDEXES@
], union_by_name = true)
GROUP BY collection ORDER BY items DESC;
```

Scenes near a point, across every mode (here Rotterdam), with the GRD and
SLC to download:

```sql
INSTALL spatial; LOAD spatial;
SELECT collection, id, datetime, assets."grd-cog".href AS grd,
       assets."slc-cog".href AS slc
FROM read_parquet([
  @ITEM_INDEXES@
], union_by_name = true)
WHERE ST_DWithin(geometry, ST_Point(4.4, 51.9), 1.0)
ORDER BY datetime;
```

Every scene item's satellite is in its id, and the `platform` agrees:

```sql
SELECT count(*) AS scenes
FROM read_parquet([
  @ITEM_INDEXES@
], union_by_name = true)
WHERE item_type IS NULL AND platform = 'ICEYE-' || split_part(id, '_', 5);
```

<!-- claim check: the scene-id layout above holds for every scene
SELECT id, platform FROM read_parquet([
  @ITEM_INDEXES@
], union_by_name = true)
WHERE item_type IS NULL AND platform <> 'ICEYE-' || split_part(id, '_', 5)
-->

## Read the imagery

The COGs answer HTTP range requests and send CORS headers, so GDAL,
rasterio and browsers read windows and overviews without downloading the
file. In this archive every GRD is between 80 MB and 4 GB and every SLC
between 0.3 and 50 GB (`file:size`, checked below). Read an overview
level, not the full image:

<!-- claim check: every GRD between 80 MB and 4 GB, every SLC between 0.3 and 50 GB, as stated above
SELECT id FROM read_parquet([
  @ITEM_INDEXES@
], union_by_name = true)
WHERE assets."grd-cog"."file:size" NOT BETWEEN 80e6 AND 4e9
   OR assets."slc-cog"."file:size" NOT BETWEEN 3e8 AND 5e10
-->

```python
import rasterio

url = ("https://iceye-open-data-catalog.s3.amazonaws.com/data/stripmap/"
       "ICEYE_6U1Z38_20250226T015907Z_4503319_X31_SM/"
       "ICEYE_6U1Z38_20250226T015907Z_4503319_X31_SM_GRD.tif")
with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", AWS_NO_SIGN_REQUEST="YES"):
    with rasterio.open(url) as src:
        gcps, gcp_crs = src.gcps
        print(src.count, src.dtypes, src.overviews(1), len(gcps), gcp_crs)
        small = src.read(1, out_shape=(src.height // 16, src.width // 16))
        print(small.shape, int(small.max()))
```

## Coordinate reference systems

ICEYE's GRD, SLC and QLK files are georeferenced by **ground control
points** in WGS 84, with no geotransform: every one of them was checked
with `gdalinfo` when this mirror was first built, and scenes added since
are not re-checked. GDAL and rasterio read them, and
`gdalwarp -t_srs EPSG:4326` (or any target) resamples them onto a map grid.
A tool that needs a geotransform (reads only an origin and a pixel size)
finds none: warp first. Web maps that read COGs directly, such as
portolan-browser, need one too and draw none of ICEYE's rasters. For them
each scene with a GRD has a `visual` asset that this mirror derived: the
GRD's calibrated beta0 (`iceye:calibration_factor` in the GRD's
`ICEYE_PROPERTIES` tag, times the squared amplitude) in dB, warped by
thin-plate spline to Web Mercator, stretched over the collection's fixed dB
range (or the scene's own p2 to p98 when more than a quarter of its pixels
would clip; the asset description says which), as 8-bit RGBA. It is for
looking at, not for measurement: read the GRD for values. Each collection's
`overview` asset is a mosaic of these images.

- **GRD** files are on the ground (ground range, WGS 84 ellipsoid). Their
  pixels keep the radar's azimuth and range axes, so the image is not
  north-up until warped.
- **SLC** files are in the slant plane: two bands, amplitude and phase.
  Pixel distances are slant range, not ground distance. Each SLC metadata
  JSON (`slc-json`) also carries a rational polynomial model under
  `properties."iceye:rpc"`.
- `proj:code` (`EPSG:4326`) and `proj:shape` in the item properties
  describe the GRD (rows and columns of its pixel grid). They do not
  describe the SLC.
- Footprints (`geometry`) are longitude and latitude, WGS 84.

## Quirks that produce silently wrong answers

- `sar:center_frequency` is in GHz in the items (@FREQUENCIES@) and in
  Hz in ICEYE's product metadata JSON (9600000000 for 9.6).

@FREQUENCY_CLAIM@

- `created` is the processing time, often years after `datetime`. Filter
  acquisitions on `datetime`.
- `sar:instrument_mode` is the generic STAC value (`spotlight`, `stripmap`,
  `scan`): @SPOTLIGHT@ are `spotlight`. The collection id names the ICEYE
  mode. Do not group by `sar:instrument_mode` to get modes.

@MODE_CLAIM@

- Pair items (Tenerife stack) have a null `datetime`. Use
  `coalesce(datetime, start_datetime)` when a query spans collections, and
  read dates in UTC: `datetime` is a `TIMESTAMP WITH TIME ZONE`, and
  DuckDB's `year()` uses the session time zone.
- The asset keys hold `-`. In DuckDB, quote them: `assets."grd-cog".href`.
- The upstream `iceye-sar` collection links every scene again, but not the
  Tenerife pair products, which only the stack collection holds. Counting
  from it double-counts scenes against the mode collections and misses the
  pairs. This mirror does not
  publish it. Upstream item links that are not items: @DANGLING@.
- ICEYE says the open data "may contain example datasets that are
  experimental" ([open data](https://sar.iceye.com/latest/opendata/opendata/)).

## Join keys

- Scene to product metadata: each `*-json` asset is ICEYE's metadata for the
  matching product, at the same path with the product suffix.
- Scene id tokens: `ICEYE_<scene id>_<start>_<image id>_<satellite>_<mode code>`.
  The scene id and image id match `iceye:scene_id` and `iceye:image_id` in
  the product metadata. The image id joins scenes to the Tenerife pair
  items' `source_images`; the stack's agent guide has the query.
- No join connects the collections beyond the shared columns: each item is
  in exactly one collection.

## Structure and publishing

Every catalog and collection has `self`, `vcs`, `issues` and an `alternate`
link to the Portolan data browser. The catalog is generated from ICEYE's
STAC by the scripts in the [source repository](https://github.com/portolan-mirrors/iceye-open-data);
edit those, not the published JSON. Report a problem in its
[issue tracker](https://github.com/portolan-mirrors/iceye-open-data/issues).
