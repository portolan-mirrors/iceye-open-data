"""Generated README.md and AGENTS.md text, for tools/build.py.

Every number here is computed from the items at build time, and every table
of numbers comes with a claim-check query (an HTML comment that
tests/test_queries.py runs against the published item index; it returns
rows only when the table is wrong). Mode facts are quoted from ICEYE's
imaging-mode page, which site_config.MODES_DOC links.
"""
from __future__ import annotations

import re
from collections import Counter

import site_config as cfg

PLACEHOLDERS = ("@COLLECTIONS@", "@ITEM_INDEXES@", "@COLUMNS@", "@DANGLING@",
                "@FREQUENCIES@", "@FREQUENCY_CLAIM@", "@SPOTLIGHT@", "@MODE_CLAIM@")
NUMBER_WORDS = ["no", "one", "two", "three", "four", "five", "six", "seven",
                "eight", "nine", "ten", "eleven", "twelve"]


def plural(n: int, word: str) -> str:
    if n == 1:
        return f"1 {word}"
    if word.endswith("y") and not word.endswith(("ay", "ey", "oy")):
        return f"{n:,} {word[:-1]}ies"
    return f"{n:,} {word}s"


def table(headers: list[str], rows: list[list]) -> str:
    def cell(v) -> str:
        return str(v).replace("|", "\\|").replace("\n", " ")
    out = ["| " + " | ".join(headers) + " |",
           "|" + "|".join("---" for _ in headers) + "|"]
    out += ["| " + " | ".join(cell(v) for v in r) + " |" for r in rows]
    return "\n".join(out)


def sql_str(value: str) -> str:
    """A SQL string literal. Values come from upstream, so quote them."""
    return "'" + str(value).replace("'", "''") + "'"


def items_url(cid: str) -> str:
    return f"{cfg.PUBLIC_BASE}/{cfg.collection_path(cid)}/items.parquet"


def nav_line(rel_json: str) -> str:
    return (f"[Open in data browser]({cfg.browser_url(rel_json)}) · "
            f"[Source repository]({cfg.REPO_URL}) · "
            f"[Report a problem]({cfg.REPO_URL}/issues) · "
            f"[Hosting repository]({cfg.SOURCE_COOP_PAGE})")


def is_pair(item: dict) -> bool:
    return item["properties"].get("item_type") == "pair"


def scenes(items: list[dict]) -> list[dict]:
    return [it for it in items if not is_pair(it)]


def item_time(item: dict) -> str:
    p = item["properties"]
    return p.get("datetime") or p["start_datetime"]


def mode_code(item: dict) -> str:
    """The last token of a scene id. ICEYE's product metadata names the same
    value `iceye:processing_mode`."""
    return item["id"].rsplit("_", 1)[-1]


def item_label(item: dict) -> str:
    p = item["properties"]
    if is_pair(item):
        return p.get("title") or item["id"]
    return (f"{p.get('platform', '?')}, {item_time(item)[11:19]} UTC, "
            f"{p.get('sat:orbit_state', '?')}, {mode_code(item)}")


def years_of(items: list[dict]) -> Counter:
    return Counter(item_time(it)[:4] for it in items)


def span(items: list[dict]) -> tuple[str, str]:
    times = sorted(item_time(it) for it in items)
    return times[0][:10], times[-1][:10]


# UTC year of an item in SQL. A pair has no datetime; its interval start
# files it, as in the subcatalogs.
SQL_YEAR = "strftime(coalesce(datetime, start_datetime) AT TIME ZONE 'UTC', '%Y')"


def year_claim(cid: str, items: list[dict]) -> str:
    rows = ", ".join(f"('{y}', {n})" for y, n in sorted(years_of(items).items()))
    return (f"<!-- claim check: the table above, items per UTC year\n"
            f"WITH claim(y, n) AS (VALUES {rows}),\n"
            f"data AS (SELECT {SQL_YEAR} AS y, count(*) AS n\n"
            f"  FROM read_parquet('{items_url(cid)}') GROUP BY 1)\n"
            f"SELECT * FROM claim FULL JOIN data USING (y)\n"
            f"WHERE claim.n IS DISTINCT FROM data.n\n-->")


PRODUCT_ROWS = [("grd-cog", "GRD"), ("slc-cog", "SLC"), ("csi-cog", "CSI"),
                ("vid-cog", "VID"), ("qlk-cog", "QLK (quicklook)")]


def product_counts(items: list[dict]) -> list[tuple[str, str, int]]:
    out = []
    for key, label in PRODUCT_ROWS:
        n = sum(1 for it in items if key in it["assets"])
        if n:
            out.append((key, label, n))
    return out


def product_claim(cid: str, counts: list[tuple[str, str, int]]) -> str:
    conds = " OR ".join(
        f"count(assets.\"{k}\") <> {n}" for k, _, n in counts)
    return (f"<!-- claim check: the product table above\n"
            f"SELECT count(*) FROM read_parquet('{items_url(cid)}')\n"
            f"HAVING {conds}\n-->")


# --------------------------------------------------------------------------
# Collections
# --------------------------------------------------------------------------

def collection_title(cid: str) -> str:
    m = cfg.COLLECTIONS[cid]
    if m["group"] == "iceye-sar-by-stacks":
        return f"ICEYE SAR interferometric stack: {m['name'].removesuffix(' stack')}"
    return f"ICEYE SAR scenes, {m['name']} mode"


def mode_sentence(cid: str) -> str:
    m = cfg.COLLECTIONS[cid]
    if m["about"] is None:
        return ""
    return (f"ICEYE describes {m['name']} as {m['about']}: a nominal "
            f"{m['scene']} scene at {m['resolution']} ground resolution, "
            f"collected in {m['duration']} "
            f"([imaging modes]({cfg.MODES_DOC})).")


def collection_description(cid: str, items: list[dict]) -> str:
    first, last = span(items)
    sc = scenes(items)
    pairs = len(items) - len(sc)
    what = plural(len(sc), "scene")
    if pairs:
        what += f" and {plural(pairs, 'interferometric pair product')}"
    lead = mode_sentence(cid)
    if cfg.COLLECTIONS[cid]["group"] == "iceye-sar-by-stacks":
        lead = ("Repeat-pass Strip acquisitions over Tenerife, Canary "
                "Islands, with ICEYE's pair products derived from them.")
    elif not lead:
        lead = (f"{cfg.COLLECTIONS[cid]['name']} is a spotlight mode that "
                "ICEYE's imaging-mode page does not describe.")
    return (f"{lead} {what.capitalize()} from ICEYE's open data, acquired "
            f"{first} to {last} (UTC), linked in place in ICEYE's AWS bucket. "
            f"The [agent guide](AGENTS.md) has the recipes.")


def collection_readme(cid: str, coll: dict, items: list[dict]) -> str:
    rel = f"{cfg.collection_path(cid)}/collection.json"
    first, last = span(items)
    sc = scenes(items)
    plats = sorted({it["properties"]["platform"] for it in sc})
    years = years_of(items)
    rows = [[f"[{y}]({cfg.browser_url(cfg.collection_path(cid) + f'/{y}/catalog.json')})", n]
            for y, n in sorted(years.items())]
    counts = product_counts(items)
    lines = [f"# {coll['title']}", "", nav_line(rel), ""]
    lead = mode_sentence(cid)
    if cfg.COLLECTIONS[cid]["group"] == "iceye-sar-by-stacks":
        lead = ("ICEYE's interferometric stack over Tenerife, Canary Islands: "
                "repeat-pass Strip scenes of the island and the pair products "
                "ICEYE derived from consecutive scenes (coherence, "
                "interferogram, change composites). Upstream describes the "
                "collection as \"Interferometric stack: Tenerife Stack. "
                "Contains source images and derived pair products (coherence, "
                "interferograms, CCA, MTC, CCC).\"")
    elif not lead:
        lead = (f"ICEYE's open data groups these scenes as "
                f"`{cfg.COLLECTIONS[cid]['name'].lower().replace(' ', '-')}`. "
                f"ICEYE's [imaging-mode page]({cfg.MODES_DOC}) describes Spot "
                "and Spot Fine but not Spot Precise, so this mirror states no "
                "scene size or resolution for it. The scene ids end in "
                "`SLP1L`, `SLP2L` or `SLP3L`; the agent guide counts them.")
    lines += [lead, ""]
    lines += [
        f"The collection holds {plural(len(sc), 'scene')} acquired from "
        f"{first} to {last} (UTC) by {plural(len(plats), 'ICEYE satellite')}"
        + (f", and {plural(len(items) - len(sc), 'pair product')}" if len(items) > len(sc) else "")
        + ". ICEYE is a Finnish operator of X-band synthetic aperture radar "
          "satellites; radar images through cloud and at night. Each scene "
          "is one item whose assets are ICEYE's product files, which stay "
          "in ICEYE's bucket. The [agent guide](AGENTS.md) explains the "
          "items and has the recipes, and the "
          f"[catalog agent guide]({cfg.source_url('AGENTS.md')}) explains "
          "the product files and the coordinate reference systems.", ""]
    lines += ["## Contents", "",
              "Items are grouped by acquisition year and then by UTC date.", "",
              table(["Year", "Items"], rows), "", year_claim(cid, items), ""]
    if counts:
        lines += ["## Products", "",
                  "How many items carry each product.", "",
                  table(["Product", "Asset key", "Items"],
                        [[lbl, f"`{k}`", n] for k, lbl, n in counts]), "",
                  product_claim(cid, counts), ""]
    lines += ["## Quickstart", "",
              "The five most recent items and their GRD files, from the item "
              "index (DuckDB):", "", "```sql",
              "SELECT id, datetime, platform, \"sat:orbit_state\",",
              "       \"view:incidence_angle\", assets.\"grd-cog\".href AS grd",
              f"FROM read_parquet('{items_url(cid)}')",
              "ORDER BY coalesce(datetime, start_datetime) DESC",
              "LIMIT 5;", "```", ""]
    lines += ["## Known limitations", ""]
    lim = [
        "ICEYE publishes example data for research and education. Its open "
        f"data page says the products \"may be experimental\" and may not "
        f"follow the latest product specification ([open data]({cfg.OPEN_DATA_DOCS})).",
        "The set of scenes is a curated sample, not a systematic coverage of "
        "any place or period: do not read gaps as absence of activity.",
    ]
    missing_slc = sum(1 for it in sc if "slc-cog" not in it["assets"])
    if missing_slc:
        lim.append(f"{plural(missing_slc, 'scene')} {'has' if missing_slc == 1 else 'have'} "
                   "no SLC, so no phase for interferometry.")
    lines += [f"- {x}" for x in lim] + [""]
    lines += ["## License", "",
              f"[{cfg.LICENSE_TITLE}]({cfg.LICENSE_URL}) (`{cfg.LICENSE}`). "
              "ICEYE allows use, modification and redistribution with "
              f"attribution to ICEYE ([open data]({cfg.OPEN_DATA_DOCS})).", ""]
    lines += ["## Provenance", "",
              f"Mirrored from ICEYE's upstream collection "
              f"[`{cid}`]({cfg.UPSTREAM_BASE}collections/{cid}.json), listed on "
              f"the [Registry of Open Data on AWS]({cfg.AWS_REGISTRY_PAGE}). "
              "The item JSON is rebuilt from ICEYE's; the product files are "
              "linked, not copied. The changes are listed in the "
              f"[catalog README]({cfg.source_url('README.md')}).", ""]
    return "\n".join(lines)


def related(cid: str) -> list[str]:
    """Sibling collections of the same family, as Markdown links."""
    fam = cid.split("-")[2] if cid.count("-") >= 2 else ""
    out = []
    for other, m in cfg.COLLECTIONS.items():
        if other == cid:
            continue
        ofam = other.split("-")[2]
        if ofam == fam or (fam in ("dwell", "spot") and ofam in ("dwell", "spot")):
            out.append(f"[{collection_title(other)}]"
                       f"({cfg.source_url(cfg.collection_path(other) + '/README.md')})")
    return out


def collection_agents(cid: str, coll: dict, items: list[dict]) -> str:
    url = items_url(cid)
    sc = scenes(items)
    lines = [f"# Agent guide: {coll['title']}", "",
             f"Read the [catalog agent guide]({cfg.source_url('AGENTS.md')}) "
             "first. It has the asset keys, the item index columns, the "
             "coordinate reference systems and the quirks that every "
             "collection shares. This page has what is particular to "
             f"`{cid}`.", ""]
    if cfg.COLLECTIONS[cid]["group"] == "iceye-sar-by-stacks":
        lines += stack_agents(cid, items)
    else:
        codes = Counter(mode_code(it) for it in sc)
        rows = ", ".join(f"('{c}', {n})" for c, n in sorted(codes.items()))
        lines += ["## Mode codes", "",
                  "The last token of an item id is ICEYE's processing-mode code, "
                  "the value the product metadata JSON calls "
                  "`iceye:processing_mode`. Variants such as `2L` and `3L` "
                  "appear to be look counts; ICEYE's pages checked do not "
                  "define the suffixes, so treat that as unconfirmed.", "",
                  table(["Code", "Items"], [[f"`{c}`", n] for c, n in sorted(codes.items())]),
                  "",
                  "<!-- claim check: the mode-code table above\n"
                  f"WITH claim(c, n) AS (VALUES {rows}),\n"
                  "data AS (SELECT split_part(id, '_', 6) AS c, count(*) AS n\n"
                  f"  FROM read_parquet('{url}') GROUP BY 1)\n"
                  "SELECT * FROM claim FULL JOIN data USING (c)\n"
                  "WHERE claim.n IS DISTINCT FROM data.n\n-->", ""]
        inc = [it["properties"]["view:incidence_angle"] for it in sc
               if isinstance(it["properties"].get("view:incidence_angle"), (int, float))]
        if inc:
            lo, hi = min(inc), max(inc)
            lines += ["## Geometry", "",
                      f"Incidence angles at scene centre run from {lo:.1f} to "
                      f"{hi:.1f} degrees. A steep angle (small value) means "
                      "more layover on slopes, a shallow one more shadow.", "",
                      "<!-- claim check: the incidence range above\n"
                      f"SELECT min(\"view:incidence_angle\"), max(\"view:incidence_angle\")\n"
                      f"FROM read_parquet('{url}')\n"
                      f"HAVING round(min(\"view:incidence_angle\"), 1) <> {lo:.1f}\n"
                      f"    OR round(max(\"view:incidence_angle\"), 1) <> {hi:.1f}\n-->", ""]
        lines += ["## Recipes", "",
                  "Scenes per satellite, with their time span:", "", "```sql",
                  "SELECT platform, count(*) AS scenes,",
                  "       min(datetime) AS first, max(datetime) AS last",
                  f"FROM read_parquet('{url}')",
                  "GROUP BY platform ORDER BY scenes DESC, platform;", "```", "",
                  ]
        lines += overlap_recipe(url, items)
    rel = related(cid)
    if rel:
        lines += ["## Related collections", "", *[f"- {r}" for r in rel], ""]
    return "\n".join(lines)


def overlap_recipe(url: str, items: list[dict]) -> list[str]:
    """For each scene, the later scenes with the same orbit and look
    direction whose footprints overlap it. A LEFT JOIN, so the block
    returns rows (tests/test_queries.py requires that) also in a collection
    where no two scenes overlap."""
    return [
        "For each scene, the later scenes with the same orbit direction and "
        "look direction whose footprints overlap it, the starting point for "
        "comparing two dates. Scenes with no such partner show 0:", "",
        "```sql", "INSTALL spatial; LOAD spatial;",
        "SELECT a.id, a.datetime, count(b.id) AS later_overlaps,",
        "       min(date_diff('day', a.datetime, b.datetime)) AS days_to_next",
        f"FROM read_parquet('{url}') a",
        f"LEFT JOIN read_parquet('{url}') b",
        "  ON b.datetime > a.datetime",
        " AND a.\"sat:orbit_state\" = b.\"sat:orbit_state\"",
        " AND a.\"sar:observation_direction\" = b.\"sar:observation_direction\"",
        " AND ST_Intersects(a.geometry, b.geometry)",
        "GROUP BY a.id, a.datetime",
        "ORDER BY later_overlaps DESC, a.datetime LIMIT 10;", "```", ""]


def stack_agents(cid: str, items: list[dict]) -> list[str]:
    url = items_url(cid)
    sc = scenes(items)
    pairs = [it for it in items if is_pair(it)]
    return [
        "## Scenes and pairs", "",
        f"The collection mixes two kinds of item. {plural(len(sc), 'scene')} "
        "are Strip acquisitions with the usual product assets. "
        f"{plural(len(pairs), 'pair item')} have `item_type = 'pair'`, no "
        "`datetime` (a `start_datetime` and `end_datetime` instead), and "
        "geocoded GeoTIFF assets derived from two scenes: `coherence`, "
        "`interferogram`, `cca`, `mtc`, and `ccc-*` and `amplitude-*` keys "
        "that name the image ids they use. The subcatalogs file a pair "
        "under the UTC date of its `start_datetime`.", "",
        "<!-- claim check: the scene and pair counts above\n"
        "SELECT count(*) FILTER (WHERE item_type = 'pair') AS pairs,\n"
        "       count(*) FILTER (WHERE item_type IS NULL) AS scenes\n"
        f"FROM read_parquet('{url}')\n"
        f"HAVING pairs <> {len(pairs)} OR scenes <> {len(sc)}\n-->", "",
        "## Join key", "",
        "`source_images` on a pair lists two ICEYE image ids. A scene's image "
        "id is the fourth `_`-separated token of its item id. This query "
        "joins each pair to its two scenes:", "",
        "```sql",
        f"WITH t AS (SELECT * FROM read_parquet('{url}')),",
        "scenes AS (SELECT split_part(id, '_', 4) AS image_id, id, datetime",
        "           FROM t WHERE item_type IS NULL),",
        "pairs AS (SELECT id AS pair, unnest(source_images) AS image_id",
        "          FROM t WHERE item_type = 'pair')",
        "SELECT pairs.pair, scenes.id AS scene, scenes.datetime",
        "FROM pairs JOIN scenes USING (image_id)",
        "ORDER BY pairs.pair, scenes.datetime;", "```", "",
        "<!-- claim check: every pair's two source images are scenes here\n"
        f"WITH t AS (SELECT * FROM read_parquet('{url}')),\n"
        "scenes AS (SELECT split_part(id, '_', 4) AS image_id FROM t WHERE item_type IS NULL),\n"
        "pairs AS (SELECT id, unnest(source_images) AS image_id FROM t WHERE item_type = 'pair')\n"
        "SELECT pairs.* FROM pairs ANTI JOIN scenes USING (image_id)\n-->", "",
        "## Recipes", "",
        "The coherence GeoTIFF of each pair, in time order:", "",
        "```sql",
        "SELECT id, start_datetime, end_datetime, assets.coherence.href AS coherence",
        f"FROM read_parquet('{url}')",
        "WHERE item_type = 'pair'",
        "ORDER BY start_datetime;", "```", "",
        "All scenes share one orbit direction, look direction and satellite, "
        "which is what repeat-pass interferometry needs:", "",
        "```sql",
        "SELECT platform, \"sat:orbit_state\", \"sar:observation_direction\", count(*)",
        f"FROM read_parquet('{url}')",
        "WHERE item_type IS NULL GROUP BY ALL;", "```", "",
        "<!-- claim check: one geometry for every scene\n"
        "SELECT count(DISTINCT (platform, \"sat:orbit_state\", \"sar:observation_direction\"))\n"
        f"FROM read_parquet('{url}') WHERE item_type IS NULL HAVING count(DISTINCT (platform, \"sat:orbit_state\", \"sar:observation_direction\")) <> 1\n-->", "",
    ]


# --------------------------------------------------------------------------
# Grouping catalogs
# --------------------------------------------------------------------------

def group_description(gid: str, cids: list[str], built: dict[str, list[dict]]) -> str:
    n = sum(len(built[c]) for c in cids)
    if gid == "iceye-sar-by-mode":
        return (f"ICEYE's open SAR scenes in {plural(len(cids), 'collection')}, "
                f"one per imaging mode, {plural(n, 'item')} in all. Start at the "
                "[README](README.md).")
    return (f"ICEYE's interferometric stacks, one collection each: "
            f"{plural(len(cids), 'stack')}, {plural(n, 'item')} in all. Start "
            "at the [README](README.md).")


def group_readme(gid: str, cat: dict, cids: list[str], built: dict[str, list[dict]]) -> str:
    rows = []
    for c in cids:
        m = cfg.COLLECTIONS[c]
        first, last = span(built[c])
        rows.append([f"[{collection_title(c)}]({cfg.browser_url(cfg.collection_path(c) + '/collection.json')})",
                     m["resolution"] or "not stated", len(built[c]), f"{first} to {last}",
                     f"[README]({cfg.source_url(cfg.collection_path(c) + '/README.md')})"])
    intro = ("ICEYE groups its open scenes by imaging mode. The modes trade "
             "area for resolution, from Scan Wide (about 200 x 300 km at "
             "27 m) to Dwell Precise (5 x 5 km at 0.25 m), per ICEYE's "
             f"[imaging modes]({cfg.MODES_DOC}) page."
             if gid == "iceye-sar-by-mode" else
             "ICEYE publishes interferometric stacks: repeated acquisitions of "
             "one place from the same orbit geometry, with pair products "
             "derived from consecutive dates.")
    return "\n".join([
        f"# {cat['title']}", "", nav_line(f"{gid}/catalog.json"), "", intro, "",
        table(["Collection", "Resolution (ICEYE)", "Items", "Acquired (UTC)", "Docs"], rows), "",
        "Each collection's README describes its data; the [agent guide](AGENTS.md) "
        "lists the item indexes.", "",
        "## License", "", f"[{cfg.LICENSE_TITLE}]({cfg.LICENSE_URL}), attribution to ICEYE.", "",
        "## Provenance", "",
        f"ICEYE's upstream catalog [`{gid}`]({cfg.UPSTREAM_BASE}{cfg.GROUPS[gid]['upstream']}).", ""])


def group_agents(gid: str, cids: list[str], built: dict[str, list[dict]]) -> str:
    urls = ",\n  ".join(sql_str(items_url(c)) for c in cids)
    return "\n".join([
        f"# Agent guide: {cfg.GROUPS[gid]['title']}", "",
        f"See the [catalog agent guide]({cfg.source_url('AGENTS.md')}) for the "
        "columns and the quirks. The item indexes of this group, one per "
        "collection, read together:", "",
        "```sql",
        "SELECT collection, count(*) AS items",
        f"FROM read_parquet([\n  {urls}\n], union_by_name = true)",
        "GROUP BY collection ORDER BY items DESC;", "```", ""])


# --------------------------------------------------------------------------
# Year and date subcatalogs: browsing aids, kept short
# --------------------------------------------------------------------------

def year_readme(cid: str, year: str, cat: dict, dates: dict[str, list[dict]]) -> str:
    base = cfg.collection_path(cid) + f"/{year}"
    rows = [[f"[{d}]({cfg.browser_url(base + f'/{d}/catalog.json')})", len(m)]
            for d, m in dates.items()]
    return "\n".join([
        f"# {cat['title']}", "", nav_line(base + "/catalog.json"), "",
        f"{plural(sum(len(m) for m in dates.values()), 'item')} of "
        f"[{collection_title(cid)}]({cfg.source_url(cfg.collection_path(cid) + '/README.md')}), "
        "by UTC acquisition date. License CC BY 4.0, attribution to ICEYE; "
        "provenance as in the collection README.", "",
        table(["Date (UTC)", "Items"], rows), ""])


def year_agents(cid: str, year: str, dates: dict[str, list[dict]]) -> str:
    return "\n".join([
        f"# Agent guide: {cid}, {year}", "",
        "This subcatalog only groups item JSON for browsing. To query the "
        f"year, filter the collection's item index ([agent guide]"
        f"({cfg.source_url(cfg.collection_path(cid) + '/AGENTS.md')})) with "
        f"`WHERE {SQL_YEAR} = '{year}'`.", ""])


def date_description(cid: str, date: str, members: list[dict]) -> str:
    return (f"{plural(len(members), 'item')} of the "
            f"{cfg.COLLECTIONS[cid]['name']} collection acquired on {date} "
            "(UTC). See the [README](README.md).")


def date_readme(cid: str, date: str, cat: dict, members: list[dict]) -> str:
    base = cfg.collection_path(cid) + f"/{date[:4]}/{date}"
    rows = []
    for it in sorted(members, key=lambda i: (item_time(i), i["id"])):
        p = it["properties"]
        if is_pair(it):
            rows.append([f"`{it['id']}`", f"{p['start_datetime']} to {p['end_datetime']}",
                         "pair", "", "", ""])
            continue
        inc = p.get("view:incidence_angle")
        grd = it["assets"].get("grd-cog", {}).get("href")
        rows.append([f"`{it['id']}`", item_time(it)[11:19], p.get("platform", ""),
                     p.get("sat:orbit_state", ""),
                     f"{inc:.1f}" if isinstance(inc, (int, float)) else "",
                     f"[GRD]({grd})" if grd else ""])
    return "\n".join([
        f"# {cat['title']}", "", nav_line(base + "/catalog.json"), "",
        cat["description"].replace(" See the [README](README.md).", ""), "",
        table(["Item", "Time (UTC)", "Satellite", "Orbit", "Incidence (deg)", "File"], rows), "",
        "License CC BY 4.0, attribution to ICEYE. Provenance and caveats: "
        f"[collection README]({cfg.source_url(cfg.collection_path(cid) + '/README.md')}).", ""])


def date_agents(cid: str, date: str, members: list[dict]) -> str:
    return "\n".join([
        f"# Agent guide: {cid}, {date}", "",
        "This subcatalog only groups item JSON for browsing. To query these "
        f"items, filter the collection's item index ([agent guide]"
        f"({cfg.source_url(cfg.collection_path(cid) + '/AGENTS.md')})) with "
        f"`WHERE CAST(coalesce(datetime, start_datetime) AT TIME ZONE 'UTC' AS DATE) = DATE '{date}'`.",
        ""])


# --------------------------------------------------------------------------
# Root documents: hand-written in catalog/, with generated parts
# --------------------------------------------------------------------------

COLUMN_NOTES = {
    "type": "Always `Feature`.",
    "stac_version": "STAC version of the item.",
    "stac_extensions": "Extension schema URIs the item declares.",
    "id": "ICEYE item id. Scenes: `ICEYE_<scene id>_<start, UTC>_<image id>_<satellite>_<mode code>`. Pairs: `<stack>-pair-<image id>_<image id>`.",
    "geometry": "Scene footprint, WKB, longitude and latitude.",
    "bbox": "Bounding box of the footprint.",
    "links": "Links, absolute in this index: self, root, parent, collection, upstream item (`derived_from`), license.",
    "assets": "Struct of assets keyed as in the table above. A key that an item lacks is null.",
    "collection": "The collection id.",
    "datetime": "Scene acquisition time (the middle of the collection), UTC. Null on pair items.",
    "start_datetime": "Start of the acquisition, or of the pair's interval, UTC.",
    "end_datetime": "End of the acquisition, or of the pair's interval, UTC.",
    "created": "When ICEYE processed the product, UTC; not the acquisition time.",
    "platform": "Satellite, such as `ICEYE-X31`.",
    "constellation": "Always `ICEYE`.",
    "sar:instrument_mode": "Generic SAR mode: `spotlight`, `stripmap` or `scan`. The collection names ICEYE's own mode.",
    "sar:frequency_band": "Radar band: `X`.",
    "sar:center_frequency": "Centre frequency, GHz.",
    "sar:polarizations": "Polarization list.",
    "sar:observation_direction": "Look direction: `left` or `right`.",
    "sat:orbit_state": "`ascending` or `descending`.",
    "view:off_nadir": "Off-nadir angle, degrees.",
    "view:incidence_angle": "Incidence angle at scene centre, degrees.",
    "processing:software": "ICEYE processor versions, a struct.",
    "proj:code": "`EPSG:4326`, the CRS of the GRD ground control points. The SLC is in the slant plane.",
    "proj:shape": "GRD raster rows and columns.",
    "proj:centroid": "Scene centre, `lat` and `lon`.",
    "title": "Pair items: a label naming the two image ids.",
    "description": "Pair items: what the pair holds.",
    "item_type": "`pair` on pair items, null on scenes.",
    "source_images": "Pair items: the two ICEYE image ids it was made from.",
    "stack": "Pair items: the stack name, `tenerife`.",
}
TOP_COLUMNS = ["type", "stac_version", "stac_extensions", "id", "geometry",
               "bbox", "links", "assets", "collection"]


def number_word(n: int) -> str:
    return NUMBER_WORDS[n] if n < len(NUMBER_WORDS) else str(n)


def or_list(values: list[str]) -> str:
    return values[0] if len(values) == 1 else ", ".join(values[:-1]) + " or " + values[-1]


def frequency_facts(built: dict[str, list[dict]]) -> tuple[str, str]:
    """The scene centre frequencies, as text and as a claim check that fails
    when the set in the indexes differs from it."""
    freqs = sorted({it["properties"]["sar:center_frequency"] for its in built.values()
                    for it in its if "item_type" not in it["properties"]
                    and it["properties"].get("sar:center_frequency") is not None})
    shown = [f"{f:g}" for f in freqs]
    indexes = ",\n  ".join(sql_str(items_url(c)) for c in built)
    claim = ("<!-- claim check: the scene centre frequencies are exactly these\n"
             "SELECT f FROM (SELECT list(DISTINCT \"sar:center_frequency\" "
             "ORDER BY \"sar:center_frequency\") AS f\n"
             f"  FROM read_parquet([\n  {indexes}\n], union_by_name = true)\n"
             "  WHERE item_type IS NULL)\n"
             f"WHERE f <> [{', '.join(shown)}]::DOUBLE[]\n-->")
    return or_list(shown), claim


def mode_facts(built: dict[str, list[dict]]) -> tuple[str, str]:
    """How many of the imaging-mode collections are spotlight, as text and
    as a claim check on the mode collections' indexes."""
    modes = [c for c in built if cfg.COLLECTIONS[c]["group"] == "iceye-sar-by-mode"]
    spot = [c for c in modes
            if {it["properties"].get("sar:instrument_mode") for it in built[c]} == {"spotlight"}]
    text = f"{number_word(len(spot))} of the {number_word(len(modes))} imaging modes here"
    indexes = ",\n  ".join(sql_str(items_url(c)) for c in modes)
    claim = ("<!-- claim check: the spotlight count above, over the mode collections\n"
             "SELECT spot, total, mixed FROM (\n"
             "  SELECT count(DISTINCT collection) FILTER "
             "(WHERE \"sar:instrument_mode\" = 'spotlight') AS spot,\n"
             "         count(DISTINCT collection) AS total,\n"
             "         count(DISTINCT collection || \"sar:instrument_mode\") "
             "- count(DISTINCT collection) AS mixed\n"
             f"  FROM read_parquet([\n  {indexes}\n], union_by_name = true))\n"
             f"WHERE spot <> {len(spot)} OR total <> {len(modes)} OR mixed <> 0\n-->")
    return text, claim


def skipped_links(dangling: list[str], summaries: list[str]) -> str:
    """The upstream item links the build skipped, for the root README. The
    keys passed tools/build.py's SAFE_KEY check, so a backtick span holds
    them."""
    parts = []
    if summaries:
        parts.append("a footprint summary file linked as an item ("
                     + "; ".join(f"`{d}`" for d in summaries) + ")")
    if dangling:
        parts.append("links to keys the bucket lacks ("
                     + "; ".join(f"`{d}`" for d in dangling) + ")")
    return " and ".join(parts) if parts else "none"


def fill_root(name: str, text: str, built: dict[str, list[dict]], counts: dict) -> str:
    """Replace the generated parts of the hand-written root documents."""
    rows = []
    for cid, items in built.items():
        first, last = span(items)
        rows.append([f"[{collection_title(cid)}]({cfg.browser_url(cfg.collection_path(cid) + '/collection.json')})",
                     f"`{cid}`", len(items), f"{first} to {last}"])
    props = sorted({k for its in built.values() for it in its for k in it["properties"]})
    bad = [k for k in props if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_:.-]{0,63}", k)]
    if bad:
        raise SystemExit(f"build failed: upstream property names are not plain: {bad[:3]!r}")
    dangling = counts.get("dangling item links", [])
    freq_text, freq_claim = frequency_facts(built)
    mode_text, mode_claim = mode_facts(built)
    notes = dict(COLUMN_NOTES, **{"sar:center_frequency": f"Centre frequency, GHz ({freq_text})."})
    values = {
        "@FREQUENCIES@": freq_text, "@FREQUENCY_CLAIM@": freq_claim,
        "@SPOTLIGHT@": mode_text, "@MODE_CLAIM@": mode_claim,
        "@COLLECTIONS@": table(["Collection", "Id", "Items", "Acquired (UTC)"], rows),
        "@ITEM_INDEXES@": ",\n  ".join(sql_str(items_url(c)) for c in built),
        "@COLUMNS@": table(["Column", "Meaning"], [
            [f"`{c}`", notes.get(c, "New upstream field, not yet described.")]
            for c in TOP_COLUMNS + [p for p in props if p not in TOP_COLUMNS]]),
        "@DANGLING@": skipped_links(dangling, counts.get("summary files linked as items", [])),
    }
    for key, value in values.items():
        text = text.replace(key, value)
    left = [p for p in PLACEHOLDERS if p in text]
    if left:
        raise SystemExit(f"build failed: {name} kept {left}")
    return text
