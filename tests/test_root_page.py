"""The root page: what a judge sees when they open the bare URL.

It is the first screen and it has to do three things in one look: say what this
is, say the one thing that makes it different, and show the numbers honestly -
including the two that cannot be computed. It reads the store and the two
committed reports and computes nothing new.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_the_root_page_answers(client):
    api, st = client
    response = api.get("/")
    assert response.status_code == 200
    body = response.text
    assert "NDR rescue" in body
    assert "The model reads; the code acts" in body


def test_it_shows_both_sets_side_by_side(client):
    api, st = client
    body = api.get("/").text
    pilot = json.load(open(os.path.join(ROOT, "eval", "report.json"), encoding="utf-8"))
    heldout = json.load(open(os.path.join(ROOT, "eval", "report-heldout_gemini.json"),
                             encoding="utf-8"))

    assert "300 pilot conversations" in body
    assert "50 held-out conversations" in body
    assert f'{pilot["right"]}/{pilot["total"]}' in body
    assert f'{heldout["right"]}/{heldout["total"]}' in body
    assert "wrong actions" in body


def test_it_marks_the_numbers_it_cannot_compute(client):
    api, st = client
    body = api.get("/").text
    assert "Return to origin" in body
    # Re-attempt success needs the courier's next run; cost per rescue is
    # modelled now, so it carries a figure and the word "modelled" instead.
    assert body.count("not measurable yet") == 1
    assert "needs courier data" in body
    assert "modelled" in body


def test_it_links_the_pages_the_brief_cares_about(client):
    api, st = client
    body = api.get("/").text
    for href in ("/conversations", "/dashboard", "/queue", "/guards", "/eval",
                 "/templates"):
        assert f'href="{href}"' in body


def test_it_says_the_desk_view_needs_the_key(client, monkeypatch):
    api, st = client
    monkeypatch.setenv("DESK_KEY", "a-key-that-is-set")
    body = api.get("/").text
    assert "Masked view" in body
    assert "needs the key" in body
    assert "a-key-that-is-set" not in body, "the key never goes into the page"


def test_it_has_no_javascript_and_no_forms(client):
    api, st = client
    body = api.get("/").text
    assert "<script" not in body.lower()
    assert "<form" not in body


def test_it_still_renders_with_no_reports(client, monkeypatch):
    api, st = client
    from app import extras
    monkeypatch.setattr(extras, "load_report", lambda path=None: None)
    body = api.get("/").text
    assert "not scored yet" in body
    assert api.get("/").status_code == 200


def test_home_is_in_the_nav_on_every_page(client):
    api, st = client
    for path in ("/", "/conversations", "/dashboard", "/eval", "/queue",
                 "/guards", "/templates"):
        body = api.get(path).text
        assert 'href="/"' in body or '<span class="here">Home</span>' in body, path


def test_the_model_row_comes_first_and_names_the_model(client):
    """The pair is the point: what it does with a model, then what it does
    without one. Leading with the no-model number undersells the work."""
    api, st = client
    body = api.get("/").text
    live = json.load(open(os.path.join(ROOT, "eval", "report-live-heldout.json"),
                          encoding="utf-8"))

    assert live["extractor"] == "live"
    assert live["model"] in body
    assert f'{live["right"]}/{live["total"]}' in body

    model_at = body.index("the model (")
    baseline_at = body.index("keyword baseline only")
    assert model_at < baseline_at, "the model row is read first"


def test_each_set_has_two_rows(client):
    api, st = client
    body = api.get("/").text
    assert body.count("keyword baseline only") == 2
    assert body.count("the model (") == 2
