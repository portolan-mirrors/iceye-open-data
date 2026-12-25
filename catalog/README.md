# ICEYE SAR Open Data (X-band SAR)

[Open in data browser](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/iceye-open-data/catalog.json) · [Source repository](https://github.com/portolan-mirrors/iceye-open-data) · [Report a problem](https://github.com/portolan-mirrors/iceye-open-data/issues) · [Hosting repository](https://source.coop/portolan-mirrors/iceye-open-data)

[ICEYE](https://www.iceye.com/) operates a constellation of small X-band
synthetic aperture radar (SAR) satellites, which image the ground
"regardless of time of day or weather conditions". Through its
[Open Data initiative](https://www.iceye.com/open-data-initiative), ICEYE
publishes "a curated selection of SAR imagery" "to promote research,
innovation, and education", in an AWS bucket with a static STAC catalog;
ICEYE names "natural disasters, climate monitoring, infrastructure, and
more" as what the imagery informs
([Registry of Open Data on AWS](https://registry.opendata.aws/iceye-opendata/)).
The items carry no place names or subjects: find scenes by footprint.

This catalog is a Portolan mirror of that archive. Each scene is a STAC item
whose assets are ICEYE's product files: the GRD (ground-range amplitude), the
SLC (complex slant-range image, for interferometry) on most scenes, the
CSI and VID sub-aperture products on Dwell and most Spot scenes, and a
quicklook. The files
stay in ICEYE's bucket and are linked in place; this mirror adds checksums,
item indexes in GeoParquet, footprint tiles, overviews and documentation,
and one map-ready image per scene (`visual`, below).
Agents and scripts start at the [agent guide](AGENTS.md).

## Collections

The scenes are grouped as ICEYE groups them: one collection per imaging mode
under [ICEYE SAR scenes by imaging mode](https://source.coop/portolan-mirrors/iceye-open-data/iceye-sar-by-mode/README.md),
and the Tenerife interferometric stack under
[ICEYE SAR interferometric stacks](https://source.coop/portolan-mirrors/iceye-open-data/iceye-sar-by-stacks/README.md).

@COLLECTIONS@

Each collection's README describes its imaging mode, and its item index
(`items.parquet`) holds one row per item. Inside a collection, items are
grouped by acquisition year and then UTC date.

## Product types

ICEYE's [data product specification](https://sar.iceye.com/latest/productspecification/dataproducts/)
defines the products. The asset keys are the ones ICEYE's items use.

| Product | Asset key | What it is |
|---|---|---|
| GRD, Ground Range Detected | `grd-cog` | Amplitude image projected to ground range on the WGS84 ellipsoid. One band. The product to look at. |
| SLC, Single Look Complex | `slc-cog` | Complex image in the slant plane, the satellite's acquisition geometry. Two bands. Keeps the phase, for interferometry and coherent change detection. |
| CSI, Colorized Sub-aperture Image | `csi-cog` | RGB composite of 13 colored sub-aperture images; motion and material show as color. On Dwell, Spot, Spot Precise and most Spot Fine scenes. |
| VID, SAR video | `vid-cog`, `vid-mp4` | 25 sub-aperture frames, as a 25-band COG and an MP4. Same scenes as CSI. |
| QLK, quicklook | `qlk-cog`, `qlk-kml` | Reduced-resolution 8-bit preview of the GRD. |
| Map image (this mirror's) | `visual` | The GRD as calibrated beta0 in dB, warped to Web Mercator, 8-bit RGBA, at most 2,048 pixels a side. Derived by this mirror and hosted with the catalog, because ICEYE's rasters carry ground control points and no geotransform, which web maps cannot draw. For display, not for measurement. |
| Metadata | `grd-json`, `slc-json`, ... | ICEYE's JSON metadata for each product: acquisition, orbit and processing values; the SLC's also carries an RPC model. |
| CPHD, SICD, SIDD | `cphd`, `sicd`, `sidd` | Phase history and NGA-format complex and detected images, on a few scenes. |
| Pair products | `coherence`, `interferogram`, `cca`, `ccc-*`, `mtc` | Tenerife stack only: interferometric and change products from two or three scenes. |

## How this mirror stays current

ICEYE says "new data is added frequently". A weekly job in the
[source repository](https://github.com/portolan-mirrors/iceye-open-data)
lists ICEYE's bucket, and when the listing changed it rebuilds the catalog,
hashes the new files and republishes what changed. Each collection's
`updated` field is the time of the sync that last changed its items.

## Changes from upstream

- The `iceye-sar` collection, which links every item a second time, is not
  mirrored: the mode and stack collections hold each item once.
- ICEYE's collections give a whole-world extent starting 2020-01-01. This
  mirror computes each extent from its items.
- Upstream item links that are not items are not mirrored: @DANGLING@.
- Items declare SAR extension v1.3.0, which lets each product asset carry
  its own `sar:product_type`, and the file extension, for the sizes and
  sha256 checksums this mirror computed. The `sar.iceye.com` product-spec
  schemas are dropped from the items: they require `iceye:*` fields that
  only the per-product metadata JSON carries.
- The upstream `raster:bands` (raster extension v1.0.0, in the item
  properties, with `ui16` for `uint16` in some items) becomes `bands` on
  the GRD asset, under raster extension v2.0.0.
- Assets get a description, and GeoTIFFs that pass a COG validation get the
  cloud-optimized media type.

## License

ICEYE publishes the data under
[Creative Commons Attribution 4.0 International](https://creativecommons.org/licenses/by/4.0/)
(`CC-BY-4.0`): use, modification and redistribution are allowed, including
commercially, with attribution to ICEYE
([open data documentation](https://sar.iceye.com/latest/opendata/opendata/)).
Attribute as "ICEYE, CC BY 4.0".

## Provenance

Producer and licensor: ICEYE. Upstream catalog:
[iceye-open-data-catalog](https://iceye-open-data-catalog.s3.amazonaws.com/catalog.json)
in `us-west-2`. Mirror host: Portolan Mirrors on
[Source Cooperative](https://source.coop/portolan-mirrors/iceye-open-data),
contact nissim@radiant.earth. This mirror is not affiliated with ICEYE.
