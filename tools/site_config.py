"""Fixed values for the build: URLs, providers, license, modes and styles.

One home for each value. tools/build.py, tools/docs.py and
tools/build_indexes.py import it.
"""
from __future__ import annotations

import json
from pathlib import Path

SLUG = "iceye-open-data"
PUBLIC_BASE = f"https://data.source.coop/portolan-mirrors/{SLUG}"
SOURCE_COOP_PAGE = f"https://source.coop/portolan-mirrors/{SLUG}"
REPO_URL = f"https://github.com/portolan-mirrors/{SLUG}"
CONTACT_EMAIL = "nissim@radiant.earth"
BROWSER_PREFIX = "https://browser.portolan-sdi.org/#/external/"

CATALOG_ID = SLUG
CATALOG_TITLE = "ICEYE SAR Open Data (X-band SAR)"
STAC_VERSION = "1.1.0"

BUCKET = "iceye-open-data-catalog"
# Upstream writes its hrefs with the global S3 host. Both hosts serve the
# same bucket; the hrefs keep the upstream spelling.
UPSTREAM_BASE = "https://iceye-open-data-catalog.s3.amazonaws.com/"
UPSTREAM_HOSTS = ("https://iceye-open-data-catalog.s3.amazonaws.com/",
                  "https://iceye-open-data-catalog.s3-us-west-2.amazonaws.com/",
                  "https://iceye-open-data-catalog.s3.us-west-2.amazonaws.com/")
UPSTREAM_ROOT = UPSTREAM_BASE + "catalog.json"
AWS_REGISTRY_PAGE = "https://registry.opendata.aws/iceye-opendata/"
OPEN_DATA_PAGE = "https://www.iceye.com/open-data-initiative"
OPEN_DATA_DOCS = "https://sar.iceye.com/latest/opendata/opendata/"
MODES_DOC = "https://sar.iceye.com/latest/productspecification/imagingmodes/"
PRODUCTS_DOC = "https://sar.iceye.com/latest/productspecification/dataproducts/"

LICENSE = "CC-BY-4.0"
LICENSE_URL = "https://creativecommons.org/licenses/by/4.0/"
LICENSE_TITLE = "Creative Commons Attribution 4.0 International"

SAR_EXT = "https://stac-extensions.github.io/sar/v1.3.0/schema.json"
SAR_EXT_OLD = "https://stac-extensions.github.io/sar/v1.0.0/schema.json"
SAT_EXT = "https://stac-extensions.github.io/sat/v1.0.0/schema.json"
VIEW_EXT = "https://stac-extensions.github.io/view/v1.0.0/schema.json"
FILE_EXT = "https://stac-extensions.github.io/file/v2.1.0/schema.json"
TABLE_EXT = "https://stac-extensions.github.io/table/v1.2.0/schema.json"
RASTER_EXT_OLD = "https://stac-extensions.github.io/raster/v1.0.0/schema.json"
RASTER_EXT = "https://stac-extensions.github.io/raster/v2.0.0/schema.json"
WEB_MAP_EXT = "https://stac-extensions.github.io/web-map-links/v1.3.0/schema.json"
PORTOLAN_SCHEMA = "https://schemas.portolan-sdi.org/portolan/v0.3.0/schema.json"
# ICEYE's own product-spec schemas require iceye:* fields that only the
# per-product metadata JSON carries, never the scene item. The build drops
# these URIs from the items; see README.md, "Changes from upstream".
ICEYE_SCHEMA_PREFIX = "https://sar.iceye.com/schema/"

COG_TYPE = "image/tiff; application=geotiff; profile=cloud-optimized"
GEOTIFF_TYPE = "image/tiff; application=geotiff"

KEYWORDS = ["SAR", "synthetic aperture radar", "X-band", "ICEYE",
            "spotlight", "stripmap", "ScanSAR", "SLC", "GRD", "open data"]

# The AWS Registry of Open Data entry names ICEYE as the manager of the
# dataset and the licence holder. The host is this mirror. Exactly one host,
# listed last (PORTO-CORE-046, PORTO-CORE-047).
PROVIDERS = [
    {"name": "ICEYE",
     "roles": ["licensor", "producer", "processor"],
     "url": "https://www.iceye.com/"},
    {"name": "Portolan Mirrors on Source Cooperative",
     "roles": ["host"],
     "url": SOURCE_COOP_PAGE,
     "email": CONTACT_EMAIL},
]

# The two upstream grouping catalogs, kept as this mirror's subcatalogs.
# The small stacks group comes first, so a crawler with a node budget (the
# catalog grader stops at 400) reaches it before the mode group's 300-odd
# date subcatalogs.
GROUPS = {
    "iceye-sar-by-stacks": {
        "title": "ICEYE SAR interferometric stacks",
        "upstream": "collections/iceye-sar-by-stacks.json",
    },
    "iceye-sar-by-mode": {
        "title": "ICEYE SAR scenes by imaging mode",
        "upstream": "collections/iceye-sar-by-mode.json",
    },
}

# One entry per upstream collection that holds items. `group` is the
# subcatalog it sits in. The mode facts are quoted from ICEYE's imaging-mode
# page (MODES_DOC) and are None where that page says nothing. `overview_m`
# is the pixel size of the overview mosaic (tools/overviews.py), chosen so a
# nominal scene spans tens of pixels, within the size cap there.
COLLECTIONS: dict[str, dict] = {
    "iceye-sar-spot": {
        "group": "iceye-sar-by-mode", "name": "Spot",
        "scene": "5 x 5 km", "resolution": "1 m", "duration": "typically 10 s",
        "about": "a high-resolution spotlight mode for detailed "
                 "investigation, mainly to identify vessels, aircraft, "
                 "buildings and infrastructure",
    },
    "iceye-sar-spot-fine": {
        "group": "iceye-sar-by-mode", "name": "Spot Fine",
        "scene": "5 x 5 km", "resolution": "0.5 m", "duration": "typically 15 s",
        "about": "a higher-resolution spotlight mode with 600 MHz of "
                 "bandwidth, offered with 1-look and 2-look variants",
    },
    "iceye-sar-spot-precise": {
        "group": "iceye-sar-by-mode", "name": "Spot Precise",
        "scene": None, "resolution": None, "duration": None,
        "about": None,
    },
    "iceye-sar-spot-extended-area": {
        "group": "iceye-sar-by-mode", "name": "Spot Extended Area",
        "scene": "15 x 15 km", "resolution": "1 m", "duration": "typically 10 s",
        "about": "a sliding spotlight mode that covers a wider area at "
                 "about 1 m resolution, trading some looks for coverage",
    },
    "iceye-sar-dwell": {
        "group": "iceye-sar-by-mode", "name": "Dwell",
        "scene": "5 x 5 km", "resolution": "1 m", "duration": "typically 25 s",
        "about": "a spotlight mode with a very long illumination, for fine "
                 "azimuth resolution and less speckle",
    },
    "iceye-sar-dwell-fine": {
        "group": "iceye-sar-by-mode", "name": "Dwell Fine",
        "scene": "5 x 5 km", "resolution": "0.5 m", "duration": "typically 25 s",
        "about": "a Dwell variant at 0.5 m ground resolution with 6 azimuth "
                 "looks",
    },
    "iceye-sar-dwell-precise": {
        "group": "iceye-sar-by-mode", "name": "Dwell Precise",
        "scene": "5 x 5 km", "resolution": "0.25 m", "duration": "typically 25 s",
        "about": "the finest Dwell variant, at 0.25 m, with a narrower "
                 "performant incidence range of 20 to 33 degrees",
    },
    "iceye-sar-stripmap": {
        "group": "iceye-sar-by-mode", "name": "Strip",
        "scene": "30 km (range) x 50 km (azimuth)", "resolution": "3 m",
        "duration": "nominally 10 s",
        "about": "a fixed side-looking beam that images a long strip, for "
                 "situational awareness such as disaster response",
    },
    "iceye-sar-scan": {
        "group": "iceye-sar-by-mode", "name": "Scan",
        "scene": "100 x 100 km", "resolution": "15 m", "duration": "nominally 15 s",
        "about": "a multi-beam ScanSAR (TOPSAR) mode for wide-area "
                 "surveillance and maritime monitoring",
    },
    "iceye-sar-scan-wide": {
        "group": "iceye-sar-by-mode", "name": "Scan Wide",
        "scene": "200 x 300 km", "resolution": "27 m", "duration": "nominally 42 s",
        "about": "the widest-coverage mode, with 8 beams, for large-area "
                 "monitoring",
    },
    "iceye-sar-stack-tenerife": {
        "group": "iceye-sar-by-stacks", "name": "Tenerife stack",
        "scene": None, "resolution": None, "duration": None, "about": None,
    },
}

OVERVIEW_M = {
    "iceye-sar-spot": 600, "iceye-sar-spot-fine": 600,
    "iceye-sar-spot-precise": 600, "iceye-sar-spot-extended-area": 600,
    "iceye-sar-dwell": 600, "iceye-sar-dwell-fine": 600,
    "iceye-sar-dwell-precise": 600, "iceye-sar-stripmap": 600,
    "iceye-sar-scan": 1200, "iceye-sar-scan-wide": 2400,
    "iceye-sar-stack-tenerife": 20,
}

# The product files of a scene item, by upstream asset key. Title and
# description are this mirror's, from ICEYE's data-product page
# (PRODUCTS_DOC) and from reading the files (docs/cog-check.md).
PRODUCT_ASSETS = {
    "grd-cog": ("GRD", "Ground Range Detected (GRD) image, COG",
                "Amplitude, one uint16 band, projected to ground range on the "
                "WGS84 ellipsoid. Georeferenced by ground control points in "
                "WGS 84 (no geotransform): warp it onto a map grid first."),
    "slc-cog": ("SLC", "Single Look Complex (SLC) image, COG",
                "Complex image in the slant plane (acquisition geometry), two "
                "float32 bands. No map projection: geolocate it with the ground "
                "control points in the file or the RPC model in its metadata "
                "JSON."),
    "csi-cog": ("CSI", "Colorized Sub-aperture Image (CSI), COG",
                "Three-band RGB composite of 13 colored sub-aperture images. "
                "On Dwell, Spot, Spot Precise and most Spot Fine scenes."),
    "vid-cog": ("VID", "SAR video (VID), COG",
                "25 bands, one per sub-aperture frame. On Dwell, Spot, Spot "
                "Precise and most Spot Fine scenes."),
}
SIDECAR_ASSETS = {
    "grd-json": ("GRD metadata (ICEYE JSON)",
                 "ICEYE's product metadata for the GRD: orbit states, "
                 "Doppler and RPC coefficients, processing settings."),
    "slc-json": ("SLC metadata (ICEYE JSON)",
                 "ICEYE's product metadata for the SLC, including the RPC "
                 "model that geolocates the slant-range image."),
    "csi-json": ("CSI metadata (ICEYE JSON)", "ICEYE's product metadata for the CSI."),
    "vid-json": ("VID metadata (ICEYE JSON)", "ICEYE's product metadata for the VID."),
    "qlk-json": ("Quicklook metadata (ICEYE JSON)",
                 "ICEYE's product metadata for the quicklook."),
    "qlk-cog": ("Quicklook (QLK), COG",
                "Reduced-resolution 8-bit preview of the GRD, georeferenced "
                "with ground control points."),
    "qlk-kml": ("Quicklook footprint (KML)", "The quicklook as a KML overlay."),
    "vid-mp4": ("SAR video (MP4)", "The VID frames as an MP4 video."),
    "graphic": ("Thumbnail (PNG)", "A small PNG preview of the scene."),
    "cphd": ("Compensated Phase History Data (CPHD)",
             "Phase history before image formation, in ICEYE's CPHD file."),
    "sicd": ("Sensor Independent Complex Data (SICD), NITF",
             "Complex image in an NITF 2.1 container (SICD 1.3.0)."),
    "sicd-xml": ("SICD metadata (XML)", "The SICD's XML metadata."),
    "sidd": ("Sensor Independent Derived Data (SIDD), NITF",
             "Detected image in an NITF 2.1 container (SIDD 3.0.0)."),
    "sidd-xml": ("SIDD metadata (XML)", "The SIDD's XML metadata."),
}
# Pair products of the Tenerife stack, by key prefix. Upstream gives each a
# title; the descriptions are the expansions upstream writes in its titles.
PAIR_ASSETS = {
    "cca": "Colorized Change of Amplitude (CCA) between the two images.",
    "ccc": "Colorized Change of Coherence (CCC) over three images.",
    "mtc": "Multi-Temporal with Coherence (MTC) composite of the pair.",
    "coherence": "Interferometric coherence of the pair.",
    "interferogram": "Interferogram (phase difference) of the pair.",
    "amplitude": "Amplitude image of one source scene, geocoded.",
    "thumbnail": "JPEG preview of the product named in the title.",
}


def is_geotiff(key: str) -> bool:
    return key.lower().endswith((".tif", ".tiff"))


def browser_url(rel_path: str) -> str:
    url = f"{PUBLIC_BASE}/{rel_path}"
    return BROWSER_PREFIX + url.removeprefix("https://")


def source_url(rel_path: str) -> str:
    """The Source Cooperative page that renders a published Markdown file."""
    return f"{SOURCE_COOP_PAGE}/{rel_path}"


# --------------------------------------------------------------------------
# Styles. Two source layers in footprints.pmtiles (tools/build_indexes.py):
# scene footprints and their centre points, which keep 5 km scenes visible at
# world zoom. Each style colors both layers with one expression, and the fill
# layer carries the browser legend (match or step on a fill-color).
# --------------------------------------------------------------------------

INCIDENCE_BANDS = [20, 30, 40]  # degrees; the step colors below pair with them

# A different palette per collection, so sibling cards do not read as one
# dataset. Indexed by collection order.
PALETTES = [
    ["#1b9e77", "#d95f02", "#7570b3", "#e7298a"],
    ["#66a61e", "#e6ab02", "#a6761d", "#1f78b4"],
    ["#e31a1c", "#33a02c", "#ff7f00", "#6a3d9a"],
    ["#b15928", "#1f9fb4", "#c51b7d", "#4d9221"],
    ["#2c7fb8", "#d7301f", "#238b45", "#88419d"],
    ["#8c510a", "#01665e", "#c51b7d", "#2166ac"],
    ["#762a83", "#1b7837", "#e08214", "#b2182b"],
    ["#e66101", "#5e3c99", "#1a9641", "#d01c8b"],
    ["#a6611a", "#018571", "#7b3294", "#ca0020"],
    ["#d95f0e", "#2b8cbe", "#31a354", "#756bb1"],
    ["#f03b20", "#3182bd", "#636363", "#addd8e"],
]
CATEGORY_COLORS = {
    "orbit_state": {"ascending": "#e66101", "descending": "#5e3c99"},
    "look_direction": {"left": "#0571b0", "right": "#ca0020"},
    "item_type": {"scene": "#1b7837", "pair": "#c51b7d"},
}
INCIDENCE_COLORS = ["#fef0d9", "#fdcc8a", "#fc8d59", "#d7301f"]

# Candidate styles, in order of preference for the default. A style is
# published only when its field holds two or more values in the collection
# (a band for the incidence style), so no style paints every scene one color
# and no legend lists a value the data lacks.
STYLES = [
    {"id": "year", "field": "year", "title": "Items by acquisition year",
     "description": "Each item colored by the UTC year it was acquired in."},
    {"id": "item-type", "field": "item_type", "title": "Scenes and pair products",
     "description": "Source scenes and the interferometric pair products "
                    "derived from them."},
    {"id": "orbit-direction", "field": "orbit_state",
     "title": "Scenes by orbit direction",
     "description": "Ascending and descending passes. Repeat-pass "
                    "interferometry needs scenes from the same direction."},
    {"id": "look-direction", "field": "look_direction",
     "title": "Scenes by look direction",
     "description": "Left- or right-looking acquisitions. Layover and "
                    "shadow fall on opposite sides of a slope."},
    {"id": "incidence-angle", "field": "incidence_angle",
     "title": "Scenes by incidence angle",
     "description": "Incidence angle at the scene centre, in 10-degree bands "
                    "from under 20 to 40 and over."},
]


def palette(cid: str) -> list[str]:
    return PALETTES[list(COLLECTIONS).index(cid) % len(PALETTES)]


def incidence_band(angle: float) -> int:
    """Index of the step band an incidence angle falls in."""
    return sum(1 for edge in INCIDENCE_BANDS if angle >= edge)


def tile_properties(item: dict) -> dict:
    """The properties of an item's features in footprints.pmtiles, which
    the styles read. A pair product has no datetime, so its interval start
    stands in."""
    p = item["properties"]
    when = p.get("datetime") or p.get("start_datetime")
    props = {
        "id": item["id"],
        "datetime": when,
        "year": int(when[:4]),
        "platform": p.get("platform"),
        "orbit_state": p.get("sat:orbit_state"),
        "look_direction": p.get("sar:observation_direction"),
        "incidence_angle": p.get("view:incidence_angle"),
        "item_type": p.get("item_type", "scene"),
    }
    return {k: v for k, v in props.items() if v is not None}


def style_values(features: list[dict]) -> dict[str, list]:
    """The distinct values of each styled field, from the tile properties
    (tools/build_indexes.py writes the same properties)."""
    out: dict[str, set] = {s["field"]: set() for s in STYLES}
    for f in features:
        for field in out:
            v = f.get(field)
            if v is None:
                continue
            out[field].add(incidence_band(v) if field == "incidence_angle" else v)
    return {k: sorted(v) for k, v in out.items()}


def styles_for(values: dict[str, list]) -> list[dict]:
    return [s for s in STYLES if len(values.get(s["field"], [])) >= 2]


def _match(field: str, values: list, colors: list[str]) -> list:
    expr: list = ["match", ["get", field]]
    for v, c in zip(values, colors):
        expr += [v, c]
    return expr + ["#bdbdbd"]


def style_doc(cid: str, style: dict, values: dict[str, list]) -> dict:
    """One MapLibre style over the collection's footprints.pmtiles."""
    field = style["field"]
    present = values[field]
    if field == "year":
        colors = palette(cid)
        # A fifth year and later reuse the palette from its start.
        color = _match(field, present,
                       [colors[i % len(colors)] for i in range(len(present))])
    elif field in CATEGORY_COLORS:
        color = _match(field, present, [CATEGORY_COLORS[field][v] for v in present])
    elif field == "incidence_angle":
        color = ["step", ["get", field], INCIDENCE_COLORS[0]]
        for edge, c in zip(INCIDENCE_BANDS, INCIDENCE_COLORS[1:]):
            color += [edge, c]
    else:
        raise ValueError(f"no color rule for {field}")
    src = f"pmtiles://{PUBLIC_BASE}/{collection_path(cid)}/footprints.pmtiles"
    return {
        "version": 8,
        "name": f"{style['title']}, {COLLECTIONS[cid]['name']}",
        "metadata": {"description": style["description"]},
        "sources": {"scenes": {"type": "vector", "url": src,
                               "attribution": "ICEYE, CC BY 4.0"}},
        "layers": [
            {"id": "scene-fill", "type": "fill", "source": "scenes",
             "source-layer": "scenes",
             "paint": {"fill-color": color, "fill-opacity": 0.55}},
            {"id": "scene-outline", "type": "line", "source": "scenes",
             "source-layer": "scenes", "minzoom": 6,
             "paint": {"line-color": "#252525", "line-width": 0.6}},
            {"id": "scene-centre", "type": "circle", "source": "scenes",
             "source-layer": "scene_centres", "maxzoom": 7,
             "paint": {"circle-color": color,
                       "circle-radius": ["interpolate", ["linear"], ["zoom"],
                                         0, 4, 7, 7],
                       "circle-stroke-color": "#252525",
                       "circle-stroke-width": 0.8}},
        ],
    }


def write_styles(directory: Path, cid: str, values: dict[str, list]) -> list[dict]:
    """Write the styles the collection's values support; return them."""
    directory.mkdir(parents=True, exist_ok=True)
    chosen = styles_for(values)
    for st in chosen:
        (directory / f"{st['id']}.json").write_text(
            json.dumps(style_doc(cid, st, values), indent=2) + "\n", encoding="utf-8")
    return chosen


def collection_path(cid: str) -> str:
    """Path of a collection's directory under the catalog root."""
    return f"{COLLECTIONS[cid]['group']}/{cid}"
