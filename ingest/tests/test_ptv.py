"""PTV v12 mapping, pagination and ingestion with no live API key."""

from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from unittest.mock import patch
from uuid import UUID

import httpx
import pytest
from langchain_chroma import Chroma
from langchain_text_splitters import MarkdownTextSplitter
from typer.testing import CliRunner

from tapio_ingest import ptv
from tapio_ingest.markdown_utils import read_markdown_file
from tapio_ingest.vectorstore.vectorizer import MarkdownVectorizer

FIRST = str(UUID(int=1))
SECOND = str(UUID(int=2))
GENERAL = str(UUID(int=3))


def catalogue():
    return {
        "municipality-codes": [{"code": "091", "name": {"fi": "Helsinki", "sv": "Helsingfors"}}],
        "region-codes": [],
        "wellbeing-services-county-codes": [{"code": "01", "name": {"en": "Test county"}}],
        "general-description/search": [
            {
                "contentId": GENERAL,
                "chargeType": "Free",
                "languageVersions": {
                    "en": {"description": "Shared text", "conditions": "General conditions"},
                    "fi": {"userInstructions": "Tee hakemus."},
                },
            },
        ],
        "service/search": [
            {
                "contentId": FIRST,
                "generalDescriptionContentId": GENERAL,
                "area": {
                    "areaType": "LimitedArea",
                    "municipalities": ["091"],
                    "regions": [],
                    "wellbeingServicesCounties": ["01"],
                },
                "languageVersions": {
                    "en": {
                        "name": "Library: membership",
                        "summary": "Apply for a card.",
                        "description": "Local **Markdown**",
                        "userInstructions": "Bring an ID.",
                        "conditions": "Local conditions",
                    },
                    "sv": {"name": "Bibliotekskort", "description": "Ansök om ett kort."},
                },
            },
            {
                "contentId": SECOND,
                "generalDescriptionContentId": None,
                "chargeType": "Charged",
                "area": {"areaType": "WholeCountryExceptAland"},
                "languageVersions": {"fi": {"name": "Muutto", "userInstructions": "Tee ilmoitus."}},
            },
        ],
    }


def _page(items, page=1):
    # Test with one item per page, including a final page with no next link.
    return {
        "page": page,
        "pageSize": 1,
        "totalItems": len(items),
        "totalPages": len(items),
        "items": items[page - 1 : page],
    }


@pytest.mark.integration
def test_snapshot_reaches_the_vectorizer_with_portal_links(tmp_path, tmp_chroma_db, mock_embeddings, monkeypatch):
    records = catalogue()
    requests = []
    monkeypatch.setattr(ptv, "PAGE_SIZE", 1)

    def respond(request):
        requests.append(request)
        path = request.url.path.removeprefix("/api/v12/")
        assert request.url.params["pageSize"] == "1"
        page = int(request.url.params["page"])
        return httpx.Response(200, json=_page(records[path], page))

    with (
        httpx.Client(base_url=ptv.API, transport=httpx.MockTransport(respond)) as client,
        patch.object(ptv, "time") as clock,
    ):
        assert ptv.export_services(client, tmp_path) == 3
        with pytest.raises(FileExistsError, match="fresh"):
            ptv.export_services(client, tmp_path)

    assert len(requests) == 6
    assert all(call.args == (1,) for call in clock.sleep.call_args_list)
    snapshots = [r.url.params["snapshotAtTimestamp"] for r in requests if r.url.path.endswith("/search")]
    assert len(snapshots) == 3
    assert len(set(snapshots)) == 1
    assert [r.url.params["page"] for r in requests[-2:]] == ["1", "2"]

    site = tmp_path / "ptv"
    meta, body = read_markdown_file(str(site / f"{FIRST}.en.md"))
    assert meta["title"] == "Library: membership"
    assert meta["area"] == "Helsinki, Test county"
    assert meta["language"] == "en"
    assert "Shared text\n\nLocal **Markdown**" in body
    assert "General conditions\n\nLocal conditions" in body
    assert "## Instructions\n\nBring an ID." in body
    assert "## Fees\n\nFree of charge" in body
    assert "Tee hakemus." not in body

    meta, body = read_markdown_file(str(site / f"{FIRST}.sv.md"))
    assert "Helsingfors" in meta["area"]
    assert "## Avgifter\n\nAvgiftsfri" in body
    assert "Ansök om ett kort." in body
    assert "Shared text" not in body
    meta, body = read_markdown_file(str(site / f"{SECOND}.fi.md"))
    assert "Koko maa paitsi Ahvenanmaa" in body
    assert "## Maksut\n\nMaksullinen" in body

    db = Chroma(collection_name="test_ptv", embedding_function=mock_embeddings, persist_directory=tmp_chroma_db)
    vectorizer = MarkdownVectorizer(db, MarkdownTextSplitter(chunk_size=1000, chunk_overlap=200))
    assert vectorizer.process_directory(str(tmp_path), site_filter="ptv") == 3
    assert {row["citation_url"] for row in db.get()["metadatas"]} == {
        f"https://www.suomi.fi/services/{FIRST}",
        f"https://www.suomi.fi/service/{FIRST}",
        f"https://www.suomi.fi/palvelut/{SECOND}",
    }


@pytest.mark.parametrize("status", [429, 503])
def test_http_failure_after_one_service_leaves_no_partial_site(tmp_path, status):
    records = catalogue()

    def respond(request):
        if request.url.params["page"] == "2":
            return httpx.Response(status, headers={"Retry-After": "4"})
        return httpx.Response(200, json=_page(records[request.url.path.removeprefix("/api/v12/")]))

    with (
        httpx.Client(base_url=ptv.API, transport=httpx.MockTransport(respond)) as client,
        patch.object(ptv, "time") as clock,
        pytest.raises(httpx.HTTPStatusError),
    ):
        ptv.export_services(client, tmp_path)
    assert list(tmp_path.iterdir()) == []
    assert [call.args[0] for call in clock.sleep.call_args_list][6:] == ([4, 4, 4] if status == 429 else [])


def test_retry_same_page_and_reject_incomplete_data():
    responses = [
        httpx.Response(429, headers={"Retry-After": "3"}),
        httpx.Response(200, json=_page(["ok"])),
        httpx.Response(200, json=_page([], page=2)),
        httpx.Response(200, json={**_page([]), "totalItems": 1}),
    ]
    transport = httpx.MockTransport(lambda _request: responses.pop(0))
    with httpx.Client(base_url=ptv.API, transport=transport) as client, patch.object(ptv, "time") as clock:
        assert list(ptv._records(client, "service/search")) == ["ok"]
        assert [call.args[0] for call in clock.sleep.call_args_list] == [1, 3]
        with pytest.raises(ValueError, match="Unexpected"):
            list(ptv._records(client, "service/search"))
        with pytest.raises(ValueError, match="Incomplete"):
            list(ptv._records(client, "service/search"))


def test_retry_after_date_and_fallback():
    future = format_datetime(datetime.now(UTC) + timedelta(seconds=60), usegmt=True)
    assert 1 < ptv._wait_seconds(future, 0) <= 60
    assert ptv._wait_seconds(None, 0) == 2
    assert ptv._wait_seconds("invalid", 1) == 4


def test_cli_requires_a_read_key(tmp_path, monkeypatch):
    monkeypatch.delenv("PTV_API_KEY", raising=False)
    result = CliRunner().invoke(ptv.app, [str(tmp_path)])
    assert result.exit_code == 1
    assert "PTV_API_KEY" in result.stderr
    assert list(tmp_path.iterdir()) == []


def test_cli_uses_the_search_key_only_on_the_api(tmp_path, monkeypatch):
    records = catalogue()
    records["service/search"] = [
        {
            "contentId": SECOND,
            "generalDescriptionContentId": None,
            "area": {"areaType": "WholeCountry"},
            "languageVersions": {"en": {"name": "National service", "description": "Available to everyone."}},
        },
    ]

    def respond(_transport, request):
        assert request.url.host == "api-gw.palvelutietovaranto.suomi.fi"
        assert request.headers["x-api-key"] == "example-only"
        return httpx.Response(200, json=_page(records[request.url.path.removeprefix("/api/v12/")]))

    monkeypatch.setenv("PTV_API_KEY", "example-only")
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", respond)
    with patch.object(ptv, "time"):
        result = CliRunner().invoke(ptv.app, [str(tmp_path)])
    assert result.exit_code == 0
    assert "Wrote 1 Markdown" in result.stdout
    text = (tmp_path / "ptv" / f"{SECOND}.en.md").read_text(encoding="utf-8")
    assert "Nationwide" in text
    assert "example-only" not in text + result.output
