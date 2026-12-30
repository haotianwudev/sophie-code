"""The research ideas register (projects/ideas.py) and the viewer's Ideas tab."""
import pytest

from sophie_code.extensions.wiki import WikiStore
from sophie_code.projects import ideas


@pytest.fixture
def store(tmp_path):
    (tmp_path / "wiki").mkdir()
    (tmp_path / "index.md").write_text("# Index\n", encoding="utf-8")
    return WikiStore(tmp_path)


def test_add_then_change_an_idea(store):
    row, new = ideas.save(store, "Do bond funds beat cash in a stock book?", "portfolio", "a second opinion | 2026-12-30")
    assert new and row["no"] == "1" and row["status"] == "open"
    ideas.save(store, "Research spending to price as a factor", "factors", "a paper, not checked")
    row, new = ideas.save(store, status="started", next_step="project bonds", number=1)
    assert not new and row["status"] == "started"
    rows = ideas.read(store)
    assert [r["no"] for r in rows] == ["1", "2"]
    assert rows[0]["source"] == "a second opinion | 2026-12-30"  # a pipe in a cell survives
    assert rows[0]["idea"].startswith("Do bond funds") and rows[0]["next"] == "project bonds"


def test_refuses_a_bad_status_a_twice_written_idea_and_an_unknown_number(store):
    ideas.save(store, "Overnight minus daytime return")
    with pytest.raises(ValueError):
        ideas.save(store, "overnight minus  daytime return")
    with pytest.raises(ValueError):
        ideas.save(store, "Something new to test", status="maybe")
    with pytest.raises(ValueError):
        ideas.save(store, status="done", number=9)


def test_a_row_edited_by_hand_is_read(store):
    ideas.save(store, "First idea written by the tool")
    page = store.get_page(ideas.PAGE)
    body = page.body.rstrip() + "\n| 7 | Written by hand | options | the user | 2026-12-30 | dropped | no data |\n"
    store.write_page(path=ideas.PAGE, title=ideas.TITLE, body=body, page_type="synthesis")
    rows = ideas.read(store)
    assert rows[-1]["no"] == "7" and rows[-1]["status"] == "dropped"
    assert ideas.save(store, "The next one after a hand-written row")[0]["no"] == "8"


def test_tools_and_payload(store):
    save, listing = ideas.make_tools(store)
    assert "Idea 1 added" in save.invoke({"idea": "Index changes around announcements", "area": "factors"})
    assert "Error" in save.invoke({"idea": "x"})
    assert "Index changes" in listing.invoke({"status": "open"})
    assert listing.invoke({"status": "dropped"}).startswith("No dropped")
    data = ideas.payload({"": store})
    assert data["has_wiki"] and data["ideas"][0]["area"] == "factors" and "open" in data["statuses"]
    assert ideas.payload({"": None}) == {"page": ideas.PAGE, "ideas": [], "statuses": list(ideas.STATUSES), "has_wiki": False}


def test_the_ideas_tab_is_a_core_tab_in_the_research_group():
    from sophie_code.extensions import viewer

    assert ("Ideas", "/ideas", "") in viewer.CORE_TABS
    html = viewer.tab_html("Ideas", "x", active="/ideas")
    assert 'href="/ideas"' in viewer.ordered_nav(html, [])
    assert "/api/ideas" in viewer.viewer_ideas.BODY


def test_the_plugin_is_built_in():
    from sophie_code.extensions.plugins import BUILTIN

    assert "sophie_code.projects.ideas:load" in BUILTIN
