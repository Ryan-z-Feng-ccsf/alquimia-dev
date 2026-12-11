"""Build a small manual index and query it directly and through the MCP tools."""

import importlib.util
import json
from pathlib import Path
import shutil
import sys

import anyio
from mcp import Client
import pytest

from mcp_alquimia.manuals.search import MAX_SECTION_CHARS, ManualIndex
from mcp_alquimia.server.app import create_server
from mcp_alquimia.simulation.sessions import SessionManager

pytestmark = pytest.mark.anyio

PFLOTRAN_RST = """\
=========
Chemistry
=========

The CHEMISTRY card defines the reaction network.

MINERALS
--------

Lists the minerals, for example Calcite, that may dissolve or precipitate.

MINERAL_KINETICS
----------------

Gives each mineral a RATE_CONSTANT in mol/m^2-sec.
"""

CRUNCHFLOW_MD = """\
# Keyword blocks

## AQUEOUS_KINETICS

Rate laws for aqueous reactions such as methane oxidation.

```
# not a heading inside a fence
```

## ION_EXCHANGE

Exchange sites and selectivity coefficients.
"""


# Section ids the model eval cites; they shift when headings in docs/alquimia are
# reordered or inserted, so each is pinned to the title it must still carry.
EVAL_CITED_SECTIONS = {
    "alquimia/engine-functionality/0": "Alquimia engine functionality",
    "alquimia/engine-functionality/1":
        "Alquimia engine functionality > temperature_dependent false: temperature has no effect",
    "alquimia/engine-functionality/2":
        "Alquimia engine functionality > pressure_dependent false: pressure has no effect",
    "alquimia/engine-functionality/3":
        "Alquimia engine functionality > porosity_update false: porosity stays at the setup value",
    "alquimia/known-issues/0": "Alquimia known issues",
    "alquimia/known-issues/3": "Alquimia known issues > Interface behaviour that differs from "
                               "the Alquimia API > PFLOTRAN returns an unassigned porosity",
    "alquimia/known-issues/4": "Alquimia known issues > Interface behaviour that differs from "
                               "the Alquimia API > CrunchFlow reports porosity_update true for "
                               "constant-porosity inputs",
    "alquimia/known-issues/5": "Alquimia known issues > Interface behaviour that differs from "
                               "the Alquimia API > Mineral rates follow temperature when "
                               "temperature_dependent is false",
    "alquimia/known-issues/6": "Alquimia known issues > Failures that end a session > A step "
                               "that does not converge ends the session and loses that react call",
    "alquimia/known-issues/7": "Alquimia known issues > Failures that end a session > CrunchFlow: "
                               "a mineral running out is reported as \"did not converge\"",
    "alquimia/known-issues/11": "Alquimia known issues > Results that look wrong > PFLOTRAN: a "
                                "total at or below 1e-40 never changes (clamp floor)",
    "alquimia/known-issues/12": "Alquimia known issues > Results that look wrong > pH is null",
    "alquimia/known-issues/13": "Alquimia known issues > Results that look wrong > A state field "
                                "is null",
}


@pytest.fixture(scope="module")
def builder(project_root):
    """Load the standalone index builder, which has no MCP package dependencies."""
    path = project_root / "build_tools/build_manual_index.py"
    spec = importlib.util.spec_from_file_location("build_manual_index", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def index_path(builder, tmp_path):
    """Index one RST PFLOTRAN manual and one Markdown CrunchFlow manual."""
    (tmp_path / "pflotran").mkdir()
    (tmp_path / "pflotran/chemistry.rst").write_text(PFLOTRAN_RST)
    (tmp_path / "crunchflow").mkdir()
    (tmp_path / "crunchflow/keywords.md").write_text(CRUNCHFLOW_MD)
    output = tmp_path / "index/manual_index.sqlite"
    builder.write_index(builder.collect_rows([
        ("pflotran", tmp_path / "pflotran"), ("crunchflow", tmp_path / "crunchflow")]), output)
    return output


def test_headings_become_title_paths(builder):
    """RST levels follow adornment order; fenced Markdown lines are not headings."""
    rst = [(path, body.strip()) for path, body in builder.split_rst(PFLOTRAN_RST) if body.strip()]
    assert [path for path, _ in rst] == [
        ["Chemistry"], ["Chemistry", "MINERALS"], ["Chemistry", "MINERAL_KINETICS"]]
    markdown = [path for path, body in builder.split_markdown(CRUNCHFLOW_MD) if body.strip()]
    assert markdown == [["Keyword blocks", "AQUEOUS_KINETICS"], ["Keyword blocks", "ION_EXCHANGE"]]


def test_long_sections_split_on_paragraphs(builder):
    """No part exceeds the limit, and short paragraphs stay together."""
    # 462 chars
    body = "\n\n".join(["a" * 40] * 5 + ["b" * 250])
    parts = builder.split_long(body, limit=100)
    assert all(len(part) <= 100 for part in parts)
    assert parts[0] == "\n\n".join(["a" * 40] * 2)
    assert builder.SPLIT_CHARS <= MAX_SECTION_CHARS


@pytest.mark.skipif(shutil.which("pdftotext") is None, reason="needs poppler pdftotext")
def test_pdf_pages_become_sections(builder, monkeypatch, tmp_path):
    """Each form-feed separated page is its own titled section."""
    pdf = tmp_path / "CrunchFlowManual.pdf"
    # Creates the actual file at that path
    # If the file already exists
    # it simply updates its modification timestamp 
    # without changing its contents.
    pdf.touch()
    monkeypatch.setattr(builder.subprocess, "run", lambda *args, **kwargs: type(
        "Result", (), {"stdout": "Page one text\fPage two text"})())
    rows = builder.sections_from_file("crunchflow", pdf, pdf)
    assert [row["title"] for row in rows] == [
        "CrunchFlowManual page 1", "CrunchFlowManual page 2"]
    assert rows[1]["doc_id"] == "crunchflow/crunchflowmanual/1"


def test_search_ranks_keyword_sections(index_path):
    """Keywords with underscores and punctuation match their own section first."""
    # The container server runs as a different user from the image build
    assert index_path.stat().st_mode & 0o444 == 0o444
    manuals = ManualIndex(index_path)
    best = manuals.search("MINERAL_KINETICS rate constant?")["results"][0]
    assert best["title"] == "Chemistry > MINERAL_KINETICS"
    assert best["collection"] == "pflotran"
    only_crunch = manuals.search("kinetics", collection="crunchflow")["results"]
    assert only_crunch and {hit["collection"] for hit in only_crunch} == {"crunchflow"}
    assert manuals.search('methane* (oxidation) "NEAR', limit=1)["results"][0]["title"].endswith(
        "AQUEOUS_KINETICS")
    assert manuals.search("AND OR NOT")["results"] is not None
    section = manuals.read_section(best["doc_id"])
    assert "RATE_CONSTANT" in section["text"]
    assert section["source"] == "chemistry.rst"
    with pytest.raises(ValueError, match="at least one word"):
        manuals.search("?!")
    with pytest.raises(ValueError, match="Unknown doc_id"):
        manuals.read_section("pflotran/missing/0")


async def test_docs_tools_over_mcp(repository_root, index_path, tmp_path):
    """The tools work without engines, validate arguments, and explain a missing index."""
    manager = SessionManager(repository_root, Path(sys.executable), tmp_path / "runs")
    async with Client(create_server(manager, index_path)) as client:
        found = await client.call_tool("search_docs", {"query": "ion exchange", "limit": 1})
        assert not found.is_error, found
        hit, = json.loads(found.content[0].text)["results"]
        assert hit["title"] == "Keyword blocks > ION_EXCHANGE"
        section = await client.call_tool("read_doc", {"doc_id": hit["doc_id"]})
        assert "selectivity" in json.loads(section.content[0].text)["text"]
        schema = {tool.name: tool for tool in (await client.list_tools()).tools}[
            "search_docs"].input_schema
        assert schema["properties"]["limit"]["maximum"] == 20
        assert "description" in schema["properties"]["collection"]
        # The renamed engine argument, an unknown collection, out-of-range limits, and
        # queries without words or too long are all rejected before the index is read.
        for arguments in ({"query": "x", "engine": "crunchflow"},
                          {"query": "x", "collection": "onnx"},
                          {"query": "x", "limit": 0}, {"query": "x", "limit": 21},
                          {"query": "?!"}, {"query": ""}, {"query": "x" * 501},
                          {"query": "x", "top_k": 3}):
            assert (await client.call_tool("search_docs", arguments)).is_error, arguments
        filtered = await client.call_tool(
            "search_docs", {"query": "kinetics", "collection": "crunchflow"})
        results = json.loads(filtered.content[0].text)["results"]
        assert {hit["collection"] for hit in results} == {
            "crunchflow"}
    async with Client(create_server(manager, tmp_path / "absent.sqlite")) as client:
        missing = await client.call_tool("search_docs", {"query": "calcite"})
        assert missing.is_error
        assert "build_manual_index.py" in missing.content[0].text


def test_eval_cited_section_ids_keep_their_titles(builder, project_root):
    """Doc ids are numbered by heading order, so a new or moved heading shifts them.

    The model eval cites these ids, so each must keep its title, built here from
    docs/alquimia without a prebuilt index.
    """
    rows = builder.collect_rows([("alquimia", project_root / "docs/alquimia")])
    titles = {row["doc_id"]: row["title"] for row in rows}

    for doc_id, title in EVAL_CITED_SECTIONS.items():
        assert titles.get(doc_id) == title, (
            f"{doc_id} moved; the model eval cites it, so update the eval or restore the heading order"
        )
