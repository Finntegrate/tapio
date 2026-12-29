# Tapio ingest

This service reads crawler Markdown and owns chunking and vector-store writes.
Its only upstream contract is Markdown files in the shared content directory
with YAML frontmatter containing `source_url`; it does not import or invoke the
crawler.

Locally, both services default to the repository's `content/` directory. In
deployment, mount one directory into both services and set `TAPIO_CONTENT_DIR`
to that mount path. Then run:

```bash
uv sync
uv run tapio-ingest
```

The vector collection is written to the repository's shared `vectorstore/`
directory by default. Set `TAPIO_VECTORSTORE_DIR` to use a mounted vector-store
directory instead.

Pass a different source explicitly when needed, or restrict a run to one
crawler site:

```bash
uv run tapio-ingest /shared/content --site migri
```

## Content sources

| Site directory | Source | How to collect it |
| --- | --- | --- |
| `migri`, `tyomarkkinatori`, `kela`, `vero`, `dvv` | Official websites | [Crawler configuration](../crawler/tapio_crawler/config/site_configs.yaml) |
| `ptv` | [Suomi.fi Finnish Service Catalogue](https://docs.palvelutietovaranto.suomi.fi/api-documentation/v12/) (CC0) | Optional `tapio-ptv` export |

### Municipal and regional services

From `ingest/`, set `PTV_API_KEY` in your environment to a [v12 search API key](https://kehittajille.suomi.fi/palvelut/palvelutietovaranto/rajapinta-ja-arkkitehtuuriuudistus/api-avaimen-kayttoohje-ptv-rajapintaversio-12). Keep the key out of version control. Choose a content directory that does not already contain a `ptv/` site.

```bash
uv run tapio-ptv ../content
uv run tapio-ingest ../content --site ptv
```

The first command creates Markdown only. Each published service gets one file per available Finnish, Swedish or English version. Each file cites the matching public Suomi.fi page. Municipalities, regions and wellbeing services counties are resolved from the catalogue's code lists. When a service refers to a general description, the export includes its text in the same language alongside the local instructions and conditions.

The exporter uses one snapshot time for the service and general description searches. It requests [pages of up to 100 records](https://kehittajille.suomi.fi/palvelut/palvelutietovaranto/ptv-tietojen-hyodyntaminen-ja-integraatiot/tekninen-dokumentaatio-integraation-toteuttajalle-versio-12/lisatietoa-hakurajapinnan-integraation-toteuttajalle-v12) at least one second apart. It retries HTTP 429 up to three times, respecting `Retry-After` or backing off when the header is absent.

Wait for a successful export before indexing. A failed request leaves the existing sites alone. For a refresh, use a fresh directory and rebuild the collection from the sources you want to keep. Indexing into an existing collection alone cannot remove archived services or outdated chunks.
