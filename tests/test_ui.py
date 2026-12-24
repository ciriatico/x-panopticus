"""The screens in a real browser, over a fake X. Needs `playwright install chromium-headless-shell`."""
import asyncio
import json
import os
import threading
import time
from pathlib import Path

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
import uvicorn  # noqa: E402
from conftest import World, make_post, make_profile  # noqa: E402

from x_panopticus.presentation.api import create_api  # noqa: E402

SHOTS = os.environ.get("SHOTS")


@pytest.fixture
def site(tmp_path):
    world = World(tmp_path)
    world.add_account("spare")
    world.c.accounts.lock = asyncio.Lock()
    server = uvicorn.Server(uvicorn.Config(create_api(world.c), port=0, log_level="error"))
    thread = threading.Thread(target=server.run)
    thread.start()
    while not server.started:
        time.sleep(.02)
    world.url = f"http://localhost:{server.servers[0].sockets[0].getsockname()[1]}"
    yield world
    server.should_exit = True
    thread.join()


@pytest.fixture
def page(site):
    with sync_api.sync_playwright() as p:
        try:
            browser = p.chromium.launch()
        except sync_api.Error as error:
            pytest.skip(str(error).splitlines()[0])
        page = browser.new_context(locale="en-US", viewport={"width": 1280, "height": 900}).new_page()
        page.set_default_timeout(6000)
        problems = []
        page.on("pageerror", lambda e: problems.append(str(e)))
        page.on("console", lambda m: problems.append(m.text) if m.type == "error" and "status of 4" not in m.text else None)
        page.dialogs = lambda d: d.accept()
        page.on("dialog", page.dialogs)
        page.goto(f"{site.url}/#/new")
        yield page
        browser.close()
        assert problems == []


def shot(page, name):
    if SHOTS:
        page.screenshot(path=str(Path(SHOTS) / f"{name}.png"), full_page=True)


def test_from_form_to_reading(site, page):
    for month, day in (("01", 8), ("02", 9), ("03", 2)):
        end = f"2023-{int(month) + 1:02d}-01"
        base = 100 * int(month)
        site.x.pages[f"from:ada min_faves:1000 since:2023-{month}-01 until:{end}"] = [
            [make_post(base + i, text=f"Quartel <b>aberto</b> {base + i} https://x.com/a", date=f"2023-{month}-0{day} 1{i}:00:00+00:00", likes=1500 + i) for i in range(int(month) * 2)]]
    page.get_by_role("button", name="Most liked").click()
    page.get_by_label("Accounts").fill("@ada")
    page.get_by_label("From (included)").fill("2023-01-01")
    page.get_by_label("Until (not included)").fill("2023-07-01")
    page.get_by_text("42 steps").wait_for()
    page.get_by_label("Name").fill("Ada, first half of 2023")
    page.get_by_label("Folder").fill("thesis")
    shot(page, "1-new")
    page.get_by_role("button", name="Add to queue").click()
    page.locator(".tag.done").wait_for(timeout=15000)
    assert page.locator(".detail .rotunda path.cell:not(.outside)").count() == 6
    assert page.get_by_text("Confirmed zero").count() > 1
    shot(page, "2-job")
    page.get_by_role("link", name="Read the posts").click()
    page.get_by_text("12 posts").wait_for()
    assert page.locator(".post b", has_text="@ada").count() == 12 and page.locator(".post .text b").count() == 0
    page.get_by_role("button", name="Star", exact=True).first.click()
    page.get_by_role("button", name="Starred").wait_for()
    page.get_by_role("button", name="Note", exact=True).first.click()
    page.get_by_placeholder("Your note about this post").first.fill("key moment")
    page.keyboard.press("Tab")
    page.get_by_text("Saved").wait_for()
    shot(page, "3-read")
    page.get_by_label("With notes").check()
    page.get_by_text("1 post", exact=True).wait_for()
    with page.expect_download() as download:
        page.get_by_role("link", name="CSV").click()
    assert "key moment" in Path(download.value.path()).read_text()


def test_lost_account_is_announced_and_replaced_by_hand(site, page):
    site.x.lost.add("reader")
    site.x.pages["from:ada"] = [[make_post(10)]]
    page.get_by_label("From accounts").fill("ada")
    page.get_by_role("button", name="Add to queue").click()
    page.get_by_text("The queue is on hold").wait_for()
    shot(page, "4-hold")
    page.get_by_role("link", name="Go to accounts").click()
    page.locator(".account.down").wait_for()
    shot(page, "5-accounts")
    page.get_by_role("button", name="Use this one").click()
    page.locator(".account.in_use", has_text="@spare").wait_for()
    page.get_by_text("The queue is on hold").wait_for(state="detached")
    page.get_by_role("link", name="Progress").click()
    page.locator(".tag.done").wait_for(timeout=10000)


def test_every_screen_in_portuguese_and_small(site, page):
    page.set_viewport_size({"width": 390, "height": 800})
    page.goto(f"{site.url}/#/settings")
    page.get_by_label("Language", exact=True).select_option("pt")
    page.get_by_role("heading", name="Ajustes").wait_for()
    for route, title in {"new": "Nova coleta", "jobs": "Andamento", "files": "Todos os arquivos", "read": "Ler", "graph": "Redes", "network": "Listas de seguidos", "label": "Rotular",
                         "accounts": "Contas", "settings": "Ajustes", "help": "FAQ"}.items():
        page.goto(f"{site.url}/#/{route}")
        page.get_by_role("heading", name=title, exact=True).wait_for()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), route
        shot(page, f"6-{route}")
    page.goto(f"{site.url}/#/settings")
    page.get_by_label("Segundos entre etapas").fill("120")
    page.get_by_role("button", name="Salvar").click()
    page.get_by_text("Salvo").wait_for()
    assert site.c.settings.load().query_pause == 120


def test_every_text_exists_in_both_languages(page):
    missing = page.evaluate("""async () => {
      const files = ['app', 'rotunda', 'view_collect', 'view_jobs', 'view_files', 'view_read', 'view_accounts', 'view_label', 'view_graph'];
      const { has } = await import('/static/i18n.js');
      const text = (await Promise.all(files.map(f => fetch(`/static/${f}.js`).then(r => r.text())))).join('');
      return [...text.matchAll(/\\bt\\('([a-z_0-9]+)'[,)]/g)].map(m => m[1]).filter(k => !has(k));
    }""")
    assert missing == []


def test_label_a_sample_and_review_it(site, page):
    site.e.posts.save([make_post(100 + i, text=f"an attack on someone {i}" if i % 2 else f"good <i>morning</i> {i}") for i in range(12)], "q", "search")
    page.get_by_role("link", name="Label", exact=True).click()
    page.get_by_role("link", name="New rubric").click()
    page.get_by_label("Rubric name").fill("Hostility")
    page.get_by_label("General instructions").fill("Is someone being attacked?")
    page.get_by_label("Category", exact=True).first.fill("attack")
    page.get_by_label("Definition").first.fill("Insults or threatens a person.")
    page.get_by_role("button", name="Save").click()
    page.get_by_role("link", name="New labelling").click()
    page.get_by_text("12 posts to label").wait_for()
    page.get_by_label("How many posts").fill("10")
    page.get_by_text("10 posts to label").wait_for()
    assert page.get_by_label("Seed").input_value() and page.get_by_role("combobox", name="Model").input_value() == "fake-1"
    page.get_by_text("See what the model gets").click()
    assert "ada" not in page.locator("pre").nth(1).inner_text()
    shot(page, "7-label-new")
    page.get_by_role("button", name="Start labelling").click()
    page.locator(".tag.done").wait_for()
    assert page.locator("article.post").count() == 10 and page.get_by_text("because of a word").count() == 0
    attack = page.locator("article.post", has_text="an attack on").first
    attack.get_by_role("button", name="attack").click()
    attack.get_by_text("because of a word").wait_for()
    calm = page.locator("article.post", has_text="good <i>morning</i>").first
    calm.get_by_role("button", name="attack").click()
    page.get_by_text("Compared on 2 posts").wait_for()
    page.get_by_text("Same labels in 50%").wait_for()
    shot(page, "8-label-run")
    page.get_by_role("combobox", name="Show").select_option("disagree")
    page.get_by_text("1 posts").or_(page.get_by_text("1 post", exact=True)).first.wait_for()
    page.get_by_role("combobox", name="Show").select_option("unreviewed")
    page.get_by_label("Hide the model").uncheck()
    page.get_by_role("button", name="Accept").first.click()
    page.get_by_text("1 reviews made after seeing").wait_for()
    with page.expect_download() as download:
        page.get_by_role("link", name="Export CSV").click()
    assert "because of a word" in Path(download.value.path()).read_text()
    page.get_by_role("link", name="Same posts, another model").click()
    page.get_by_text("The same posts as").wait_for()
    page.get_by_role("link", name="Back to labelling").click()
    page.get_by_text("10 of 10 answered, 3 reviewed").wait_for()
    shot(page, "9-label-home")


def test_networks(site, page):
    people = {x: i for i, x in enumerate(["ada", "bob", "eve", "star", "odd"], 1)}
    for source, targets in {"ada": ["bob", "star"], "bob": ["ada", "star", "odd"], "eve": ["star", "ada"]}.items():
        site.e.network.save_follows(source, [make_profile(people[x], x) for x in targets])
    page.get_by_role("link", name="Networks").click()
    page.get_by_text("3 accounts, 3 ties").wait_for()
    page.get_by_role("button", name="Followed in common").click()
    page.get_by_label("Followed by at least").fill("1")
    page.get_by_text("5 accounts, 7 ties").wait_for()
    page.locator("circle[data-name=star]").click()
    page.get_by_role("heading", name="@star").wait_for()
    page.locator("aside .facts", has_text="3followed by").wait_for()
    before = page.locator(".canvas > svg").get_attribute("viewBox")
    page.get_by_role("button", name="Zoom in").click()
    assert page.locator(".canvas > svg").get_attribute("viewBox") != before
    with page.expect_download() as download:
        page.get_by_role("button", name="Image (SVG)").click()
    assert "<circle" in Path(download.value.path()).read_text()
    page.get_by_role("button", name="Who talks to whom").click()
    page.get_by_text("No ties with these choices.").wait_for()


def test_groups_are_suggested_then_painted_by_hand(site, page):
    names = ["a1", "a2", "a3", "b1", "b2", "b3"]
    for x in names:
        site.e.network.save_follows(x, [make_profile(names.index(y) + 1, y) for y in names if y != x and (y[0] == x[0] or (x, y) == ("a1", "b1"))])
    page.goto(f"{site.url}/#/graph")
    page.get_by_text("6 accounts, 13 ties").wait_for()
    page.get_by_role("combobox", name="Algorithm").select_option("leiden")
    page.get_by_text("A revision of Louvain").wait_for()
    page.get_by_role("button", name="Name and correct these groups").click()
    page.get_by_text("3 accounts, 0 decided by you").first.wait_for()
    page.get_by_label("Group name").first.fill("Alphas")
    page.keyboard.press("Tab")
    page.get_by_label("Group colour").first.fill("#ff0000")
    page.wait_for_function("document.querySelectorAll('circle[fill=\"#ff0000\"]').length === 3")
    page.get_by_role("button", name="Paint").first.click()
    other = page.locator(".canvas circle:not([fill='#ff0000'])").first
    moved = other.get_attribute("data-name")
    page.locator(f"circle[data-name={moved}]").click()
    page.get_by_text("4 accounts, 1 decided by you").wait_for()
    page.get_by_role("button", name="Paint").first.click()
    page.locator(f"circle[data-name={moved}]").click()
    assert page.get_by_role("combobox", name="Group", exact=True).input_value() == "1"
    shot(page, "10-groups")
    page.reload()
    page.get_by_role("combobox", name="Colour by").select_option(label="My groups 1")
    page.get_by_text("4 accounts, 1 decided by you").wait_for()
    assert site.e.networks.groupings.list()[0]["groups"][0]["name"] == "Alphas"


def test_theme_is_remembered(site, page):
    ground = "getComputedStyle(document.body).backgroundColor"
    before = page.evaluate(ground)
    page.goto(f"{site.url}/#/settings")
    page.get_by_role("button", name="Dark", exact=True).click()
    page.reload()
    page.get_by_role("button", name="Dark", exact=True, pressed=True).wait_for()
    assert page.evaluate(ground) != before


def test_periods_go_around_the_tower(site, page):
    steps = "[...Array({n}).keys()].map(i => ({{idx: i, state: i ? 'pending' : 'done', found: i ? 0 : 7, label: `from:ada since:${{f(i)}} until:${{f(i + 1)}}`}}))"
    show = lambda n, f, status="running": page.evaluate(f"""async () => {{ const {{ periods }} = await import('/static/rotunda.js'), f = {f};
        const x = periods({{ status: '{status}', reason: 'canary_failed', step_list: {steps.format(n=n)} }}); return x && x.map(v => [v.long, v.state, v.month]); }}""")
    month = "i => new Date(Date.UTC(2023, i, 1)).toISOString().slice(0, 10)"
    assert show(6, month)[:3] == [["January", "done", 0], ["February", "running", 1], ["March", "pending", 2]]
    assert show(6, month, "paused")[1][1] == "check"
    assert [x[0] for x in show(24, month)] == [f"Q{q} {y}" for y in (2023, 2024) for q in (1, 2, 3, 4)]
    assert [x[0] for x in show(48, month)] == ["2023", "2024", "2025", "2026"]
    assert show(1, month) is None


def test_finished_collection_brought_from_elsewhere(site, page):
    """Its posts came from a file, so it has results but no requests of its own."""
    jobs = site.e.jobs
    job = site.add(queue=False, mode="raw", queries="from:ada")
    jobs.update_step(jobs.steps(job)[0].id, state="done", found=7, new=7)
    jobs.set_status(job, "done")
    page.goto(f"{site.url}/#/jobs")
    page.locator(".list .finished .tick").wait_for()
    assert "Done on" in page.locator(".list .finished").inner_text() and "Done on" in page.locator(".detail .tag").first.inner_text()
    assert "requests" not in page.locator(".facts").inner_text() and page.locator(".facts").inner_text().startswith("7")
    page.get_by_role("link", name="Read the posts").wait_for()


def test_sort_by_clicking_a_column(site, page):
    site.e.posts.save([make_post(1, "bob", likes=5), make_post(2, "ada", likes=50), make_post(3, "Cid", likes=20)], "q", "search")
    page.goto(f"{site.url}/#/read")

    def order(first):
        page.locator(".post").first.filter(has_text=first).wait_for()
        return [x.strip("@") for x in page.locator(".post .meta b").all_inner_texts()]

    page.locator("[data-sort=likes]").click()
    assert order("@ada") == ["ada", "Cid", "bob"] and page.get_by_label("Order").input_value() == "likes"
    page.locator("[data-sort=likes]").click()
    assert order("@bob") == ["bob", "Cid", "ada"] and "sort=likes_asc" in page.url
    page.locator("[data-sort=account]").click()
    assert order("@ada") == ["ada", "bob", "Cid"]


def test_put_collections_in_folders_and_label_one(site, page):
    for name, ids in (("One", (1, 2)), ("Two", (3,)), ("Three", (4, 5, 6))):
        site.e.archive.load([json.dumps(make_post(i, busca=name)) for i in ids], name, "Imports")
    page.goto(f"{site.url}/#/files")
    page.get_by_text("Where it is stored").wait_for()
    site.e.folders.create("Thesis")
    page.reload()
    page.get_by_label("One", exact=True).check()
    page.get_by_label("Two", exact=True).check()
    page.get_by_text("2 collections chosen").wait_for()
    shot(page, "files-1")
    page.get_by_label("Move to").select_option("Thesis")
    page.get_by_text("Moved to Thesis").wait_for()
    page.locator(".list").get_by_text("Thesis").click()
    page.get_by_role("heading", name="Thesis").wait_for()
    page.get_by_text("2 collections, 3 posts").first.wait_for()
    assert page.locator(".files tbody tr").count() == 2
    shot(page, "files-2")
    page.get_by_label("Two", exact=True).check()
    site.e.labelling.save_rubric({"name": "r", "categories": [{"name": "a", "definition": "x"}, {"name": "b", "definition": "y"}]})
    page.get_by_role("link", name="Label a sample").click()
    page.get_by_text("1 collection chosen").wait_for()
    assert page.get_by_role("checkbox", name="Two").is_checked() and not page.get_by_role("checkbox", name="One").is_checked()
    page.locator(".pick .folder", has_text="Thesis").locator("input").check()
    page.get_by_text("2 collections chosen").wait_for()
    assert page.get_by_role("checkbox", name="One").is_checked() and not page.get_by_role("checkbox", name="Three").is_checked()
    shot(page, "files-3")


def test_environments_from_the_menu(site, page):
    site.e.posts.save([make_post(i, text="about buses") for i in range(1, 4)], "q", "search")
    page.goto(f"{site.url}/#/read")
    page.get_by_text("3 posts", exact=True).wait_for()
    assert "env=1" in page.url
    page.locator(".switch summary").click()
    page.get_by_role("link", name="Manage environments").click()
    page.get_by_role("heading", name="Environments").wait_for()
    assert page.get_by_role("button", name="Delete").count() == 0  # the only one stays
    answers = []
    page.remove_listener("dialog", page.dialogs)
    page.on("dialog", lambda d: d.accept(answers.pop(0)))
    page.get_by_role("button", name="Edit").click()
    page.get_by_label("Name of the environment").fill("Buses")
    page.get_by_label("Description").fill("Free fares.\nSince 2023.")
    page.get_by_role("button", name="Save").click()
    page.locator(".switch b", has_text="Buses").wait_for()
    assert page.locator(".about").inner_text() == "Free fares.\nSince 2023." and page.locator("dialog").count() == 0
    page.get_by_role("button", name="New environment").click()
    page.get_by_label("Name of the environment").fill("COVID")
    page.get_by_role("button", name="Create environment").click()
    page.wait_for_url("**/?env=2#/jobs")
    page.locator(".switch b", has_text="COVID").wait_for()
    assert page.title() == "COVID · X Panopticus"
    page.get_by_role("link", name="Read", exact=True).click()
    page.get_by_text("0 posts", exact=True).wait_for()
    shot(page, "10-environment")
    page.locator(".switch summary").click()
    page.get_by_role("link", name="Buses").click()  # the same screen, in the other environment
    page.get_by_text("3 posts", exact=True).wait_for()
    assert page.url.endswith("/?env=1#/read")
    page.keyboard.press("Escape")
    with page.expect_download() as download:
        page.get_by_role("link", name="CSV").click()
    assert "about buses" in Path(download.value.path()).read_text()
    page.goto(f"{site.url}/?env=1#/environments")
    page.locator(".environments").wait_for()
    shot(page, "11-environments")
    answers.append("covid?")
    page.get_by_role("button", name="Delete").nth(1).click()
    page.get_by_text("The name does not match").wait_for()
    answers.append("COVID")
    page.get_by_role("button", name="Delete").nth(1).click()
    page.get_by_text("COVID was deleted").wait_for()
    assert page.locator(".environments tbody tr").count() == 1
    page.goto(f"{site.url}/?env=2#/read")  # an old address falls back to one that exists
    page.get_by_text("3 posts", exact=True).wait_for()
    assert "env=1" in page.url
