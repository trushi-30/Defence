# Geo-Temporal Fusion: a separate track

This is its own track, kept deliberately apart from the core drone design, test,
iterate platform. The two share an idea (a time, source, and fidelity tagged event
record), but they ship on separate timelines and do not block each other. The core
platform stays drone only. This document is the home for everything fusion.

A note on scope, stated once: this is civilian. The fusion layer answers where and
when things happened across many sources, for operational and situational
awareness. It is not a targeting system.

---

## What it is

Take many heterogeneous data sources, normalize them into one schema, index them by
location (a hex grid) and time, and serve a single source tagged timeline that
answers "what happened here, and when, across every source." That is the whole
product in one sentence.

The reason it can reuse the core platform's idea cheaply: the event graph already
tags every record with a time, a source, and a fidelity. Add a coordinate plus a
hex index and a normalization step, and the same kind of store becomes a fusion
store. Nothing about the drone design loop has to change, and nothing about fusion
depends on the drone loop being finished.

## How it could connect later (optional, not required)

If and when it is useful, a drone fleet flying missions produces telemetry and
perception detections, each already an event with a time and a source. Give each
event a position (where the drone was, or where a detected object sits in the
world), and the fleet's output fuses with any external relational source on two
common keys, time and coordinates. This is an option, not a dependency. The fusion
track is built and graded on its own, with generic sources, and only borrows drone
output if there is a reason to.

---

## J1: heterogeneous source normalization

1. Define a source adapter contract: each source declares its own columns and a
   mapping into the unified event fields (time, latitude, longitude, source id,
   category, and a free form attributes bag that preserves the source specific
   columns we do not flatten).
2. Write one adapter per source type to start (a CSV or table adapter, plus one
   more real source). Each adapter reads native rows and emits unified events,
   keeping a typed attributes payload so nothing is lost.
3. Make extensibility the first class property the challenge grades: adding a new
   source must mean writing one adapter, with zero changes to the store or the
   timeline code. Document the contract so a new source is a half day, not a
   rewrite.

## J2: geo-temporal indexing (hex grid plus time)

1. Add latitude, longitude, and a hex cell id to the event schema (use H3 for the
   hex grid, it is the standard and gives multi resolution cells and cheap neighbor
   lookups).
2. On ingest, compute the H3 cell at one or two chosen resolutions and store it on
   the event, plus the timestamp already present. Index on (hex cell, time) so a
   location plus time window query is fast.
3. Support a hex set, not just a single cell: a query can ask for a cell and its k
   ring of neighbors, or a drawn area resolved to a set of cells, so the map can
   zoom.

## J3: timeline fusion and filtering

1. Timeline query: given a hex cell or hex set and a time window, return every
   event from every source in that cell and window, merged into one chronological
   list, each row tagged with its source so the origin is never lost.
2. Attribute filtering: filter the merged timeline on the unified fields (source,
   category, time) and on the preserved source specific attributes, so a query like
   "only detections, only this category, in this area, in this hour" is one call.
   Make filtering robust to missing fields across sources, since not every source
   has every attribute.
3. Query performance is graded, so back the store with proper indexes (hex cell,
   time, source) and keep the hot path a single indexed read, not a scan.

## J4: the MVP surface (map plus timeline)

1. A minimal map view: hex cells drawn over a base map, shaded by event count or by
   a chosen category, click a cell to select it.
2. A timeline panel beside the map: the chronological, source tagged, filterable
   list for the selected cell or area and time window.
3. Expose the same two queries through an API and as MCP tools (fuse_sources,
   query_timeline), so an agent can ask for a fused timeline the same way it asks
   for anything else.

---

## First task (the end to end skeleton)

Stand up a small event schema with time, latitude, longitude, source id, category,
an H3 hex cell id, and a free form attributes bag. Write two real adapters (a CSV
adapter plus one more source). Serve one timeline query: a hex cell plus a time
window returns a merged, source tagged, chronological list. Two real sources, one
query, end to end. That single slice proves normalization, the hex plus time index,
and the fused timeline all at once, and everything else (the k ring, attribute
filters, the map, the MCP tools) is an extension of that slice.

## Order of work for this track

1. Schema plus store (time, coordinate, H3 hex, source, category, attributes bag;
   indexes on hex cell, time, source). Days.
2. Adapter contract plus two adapters (CSV plus one more). Prove extensibility.
3. One timeline query (hex cell plus time window, merged and source tagged).
4. Attribute filtering and the k ring / drawn area hex set.
5. The map plus timeline MVP, then the fuse_sources and query_timeline MCP tools.

This track is self contained. It does not wait on the drone platform, and the drone
platform does not wait on it.
