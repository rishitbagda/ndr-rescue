"""Every page is reachable from every page.

A page nobody links to is a page nobody opens. This test exists because two of
them were added without a nav entry, and only a screenshot caught it.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

PAGES = ("/conversations", "/dashboard", "/eval", "/writes", "/queue",
         "/insights", "/suppressions", "/guards", "/templates", "/export.csv")


def nav_of(body):
    return re.search(r'<p class="nav">(.*?)</p>', body, re.S).group(1)


def test_every_page_is_in_the_nav(client):
    api, _ = client
    nav = nav_of(api.get("/conversations").text)
    for path in PAGES:
        if path == "/conversations":
            continue
        assert f'href="{path}"' in nav, path


def test_the_current_page_is_marked_and_not_a_link(client):
    api, _ = client
    body = api.get("/guards").text
    nav = nav_of(body)
    assert '<span class="here">Guards</span>' in nav
    assert 'href="/guards"' not in nav
    assert 'href="/conversations"' in nav
