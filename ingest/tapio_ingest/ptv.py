"""Export Suomi.fi Finnish Service Catalogue (PTV) v12 records as citable Markdown."""

import os
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from http import HTTPStatus
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Any
from uuid import UUID

import frontmatter  # type: ignore[import-untyped]
import httpx
import typer

API = "https://api-gw.palvelutietovaranto.suomi.fi/api/v12/"
PORTAL = {"fi": "palvelut", "sv": "service", "en": "services"}
AREA_CODES = {
    "municipalities": "municipality-codes",
    "regions": "region-codes",
    "wellbeingServicesCounties": "wellbeing-services-county-codes",
}
HEADINGS = {
    "conditions": {"fi": "Ehdot", "sv": "Villkor", "en": "Conditions"},
    "userInstructions": {"fi": "Toimi näin", "sv": "Gör så här", "en": "Instructions"},
    "chargeTypeAdditionalInformation": {"fi": "Maksut", "sv": "Avgifter", "en": "Fees"},
    "deadlineAdditionalInformation": {"fi": "Määräaika", "sv": "Tidsfrist", "en": "Deadline"},
    "processingTimeAdditionalInformation": {"fi": "Käsittelyaika", "sv": "Behandlingstid", "en": "Processing time"},
    "validityTimeAdditionalInformation": {"fi": "Voimassaoloaika", "sv": "Giltighetstid", "en": "Validity"},
}
CHARGES = {
    "Free": {"fi": "Maksuton", "sv": "Avgiftsfri", "en": "Free of charge"},
    "Charged": {"fi": "Maksullinen", "sv": "Avgiftsbelagd", "en": "A fee applies"},
}
PAGE_SIZE = 100
MAX_ATTEMPTS = 4

type Record = dict[str, Any]
type AreaNames = dict[str, dict[str, dict[str, str]]]

app = typer.Typer(pretty_exceptions_show_locals=False)


def _wait_seconds(header: str | None, attempt: int) -> float:
    """Respect both Retry-After forms, with exponential backoff if absent."""
    if header:
        if header.isdecimal():
            return max(1, int(header))
        try:
            until = parsedate_to_datetime(header)
            return max(1, (until - datetime.now(UTC)).total_seconds())
        except TypeError, ValueError:
            pass
    return 2 ** (attempt + 1)


def _page(client: httpx.Client, path: str, params: Record) -> Record:
    # Keep requests sequential and at least a second apart, including retries.
    delay = 1.0
    for attempt in range(MAX_ATTEMPTS):
        time.sleep(delay)
        response = client.get(path, params=params)
        if response.status_code != HTTPStatus.TOO_MANY_REQUESTS:
            break
        delay = _wait_seconds(response.headers.get("Retry-After"), attempt)
    response.raise_for_status()
    return response.json()


def _records(client: httpx.Client, path: str, **filters: str) -> Iterator[Record]:
    page = 1
    count = 0
    while True:
        data = _page(client, path, {"page": page, "pageSize": PAGE_SIZE, **filters})
        items = data["items"]
        if data["page"] != page or (not items and page < data["totalPages"]):
            message = f"Unexpected PTV page at {path}, expected page {page}"
            raise ValueError(message)
        yield from items
        count += len(items)
        if page >= data["totalPages"]:
            if count != data["totalItems"]:
                message = f"Incomplete PTV result for {path}"
                raise ValueError(message)
            return
        page += 1


def _area_label(area: Record, names: AreaNames, lang: str) -> str:
    if area["areaType"] == "WholeCountry":
        return {"fi": "Koko maa", "sv": "Hela landet", "en": "Nationwide"}[lang]
    if area["areaType"] == "WholeCountryExceptAland":
        return {"fi": "Koko maa paitsi Ahvenanmaa", "sv": "Hela landet utom Åland", "en": "Nationwide except Åland"}[
            lang
        ]

    labels = []
    for group in AREA_CODES:
        for code in area[group]:
            translations = names[group].get(code, {})
            labels.append(translations.get(lang) or translations.get("fi") or f"{group} {code}")
    return ", ".join(labels)


def _document(service: Record, lang: str, general: Record, names: AreaNames) -> str:
    local = service["languageVersions"][lang]
    shared = general.get("languageVersions", {}).get(lang, {})
    title = local["name"] or shared["name"]
    area = _area_label(service["area"], names, lang)
    parts = [f"# {title}", area, local.get("summary")]
    # PTV local text supplements the shared description in the same language.
    parts.extend((shared.get("description"), local.get("description"), shared.get("backgroundDescription")))
    charge = general.get("chargeType") or service.get("chargeType")
    for field, heading in HEADINGS.items():
        section = [shared.get(field), local.get(field)]
        if field == "chargeTypeAdditionalInformation" and charge:
            section.insert(0, CHARGES[charge][lang])
        if any(section):
            parts.extend((f"## {heading[lang]}", *section))

    body = "\n\n".join(part.strip() for part in parts if part and part.strip())
    post = frontmatter.Post(
        body,
        title=title,
        language=lang,
        area=area,
        source_url=f"https://www.suomi.fi/{PORTAL[lang]}/{service['contentId']}",
    )
    return frontmatter.dumps(post) + "\n"


def export_services(client: httpx.Client, content_dir: Path) -> int:
    """Build a fresh ptv/ snapshot. Leave no partial corpus on failed requests."""
    destination = content_dir / "ptv"
    if destination.exists():
        message = f"{destination} already exists. Choose a fresh content directory."
        raise FileExistsError(message)

    snapshot = datetime.now(UTC).isoformat(timespec="seconds")
    names = {group: {row["code"]: row["name"] for row in _records(client, path)} for group, path in AREA_CODES.items()}
    descriptions = {
        row["contentId"]: row for row in _records(client, "general-description/search", snapshotAtTimestamp=snapshot)
    }

    count = 0
    content_dir.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=content_dir) as tmp:
        staging = Path(tmp) / "ptv"
        staging.mkdir()
        for service in _records(client, "service/search", snapshotAtTimestamp=snapshot):
            service_id = UUID(service["contentId"])
            reference = service["generalDescriptionContentId"]
            general = descriptions[reference] if reference else {}
            for lang in PORTAL:
                if lang not in service["languageVersions"]:
                    continue
                text = _document(service, lang, general, names)
                with (staging / f"{service_id}.{lang}.md").open("x", encoding="utf-8") as output:
                    output.write(text)
                count += 1
        staging.rename(destination)
    return count


@app.command()
def export(content_dir: Annotated[Path, typer.Argument(help="Directory in which to create a new ptv/ site.")]) -> None:
    """Download published services with a PTV v12 read key from PTV_API_KEY."""
    key = os.getenv("PTV_API_KEY")
    if not key:
        typer.echo("Set PTV_API_KEY to a PTV v12 search API key.", err=True)
        raise typer.Exit(1)
    with httpx.Client(base_url=API, headers={"x-api-key": key}, timeout=30) as client:
        count = export_services(client, content_dir)
    typer.echo(f"Wrote {count} Markdown files to {content_dir / 'ptv'}.")
