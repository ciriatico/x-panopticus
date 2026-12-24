"""Redraws the pictures in the README. Everything in them is made up, and nothing contacts X.

    .venv/bin/python docs/make_screenshots.py [folder] [en|pt]
"""
import asyncio
import random
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent / "tests"))

import uvicorn  # noqa: E402
from conftest import World, make_post, make_profile  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

from x_panopticus.infrastructure.sqlite.database import Database  # noqa: E402
from x_panopticus.presentation.api import create_api  # noqa: E402

TEXTS = [
    ("night_bus_nina", "First month without paying for the bus and I have already visited my mother three times across town."),
    ("garage_gazette", "The council votes on Thursday on free buses every Sunday."),
    ("prof_turnstile", "Free fares without more buses only change the size of the queue."),
    ("circular_line", "The 407 went by full twice today. Free and full, but it went by."),
    ("uptown_live", "Shops downtown report more people on the free Sundays."),
    ("tere_counts", "People who call it free forgot to ask who pays. Even so, I am for it."),
    ("back_seat", "My grandmother now goes to the market twice a week, just because she can."),
    ("last_stop_blog", "A map of the 14 towns nearby that already have free fares."),
]
PEOPLE = [x for x, _ in TEXTS] + ["bus_map", "window_seat", "fleet_on_time", "free_pass_now", "old_conductor", "route_nerds", "city_budget", "bike_and_bus", "quiet_carriage", "ticket_museum"]
CAMPS = [PEOPLE[:7], PEOPLE[7:13], PEOPLE[13:]]
STOP_AT = 27  # requests, somewhere in September


def fill(world):
    dice, number = random.Random(7), 1000
    for month in range(1, 13):
        end = f"2025-{month + 1:02d}-01" if month < 12 else "2026-01-01"
        pages = []
        for _ in range(0 if month == 7 else 3):
            page = []
            for _ in range(20):
                number += 1
                who, text = TEXTS[number % len(TEXTS)]
                page.append(make_post(number, who, text, f"2025-{month:02d}-{dice.randint(1, 28):02d} {dice.randint(7, 22):02d}:{dice.randint(0, 59):02d}:00+00:00", int(dice.paretovariate(1.1) * 90),
                                      retweetCount=dice.randint(2, 400), replyCount=dice.randint(0, 90)))
            pages.append(page)
        world.x.pages[f'"free fares" since:2025-{month:02d}-01 until:{end}'] = pages
    for camp in CAMPS:
        for name in camp:
            follows = [x for x in PEOPLE if x != name and dice.random() < (.62 if x in camp else .1)]
            world.c.network.save_follows(name, [make_profile(PEOPLE.index(x) + 1, x) for x in follows])
    world.add_account("research_b")
    world.add_account("research_c")
    asyncio.run(world.c.accounts.use("research_a"))
    world.c.accounts.lock = asyncio.Lock()
    first = world.c.job_service.create("Free fares in 2025", "search", {"mode": "build", "any_words": "free fares", "since": "2025-01-01", "until": "2026-01-01", "split": "month"}, "free fares", "", True)
    world.c.job_service.create("@circular_line, latest posts", "timeline", {"accounts": "circular_line"}, "free fares", "", True)
    world.c.job_service.create("Who the bus pages follow", "following", {"accounts": "garage_gazette, bus_map"}, "", "", True)
    return first


def main(folder, language):
    with tempfile.TemporaryDirectory() as temporary:
        world = World(Database(Path(temporary) / "demo.db"), Path(temporary), account="research_a")
        first = fill(world)
        quick = world.c.pacer.sleep

        async def sleep(seconds):
            if len(world.x.sent) >= STOP_AT:
                world.c.pacer.waiting_until = time.time() + 14
                await asyncio.Event().wait()
            await quick(seconds)
        world.c.pacer.sleep = sleep
        server = uvicorn.Server(uvicorn.Config(create_api(world.c), port=0, log_level="error"))
        threading.Thread(target=server.run, daemon=True).start()
        while not server.started or len(world.x.sent) < STOP_AT:
            time.sleep(.05)
        url = f"http://localhost:{server.servers[0].sockets[0].getsockname()[1]}"
        with sync_playwright() as p:
            browser = p.chromium.launch()
            for theme in ("light", "dark"):
                page = browser.new_context(locale="en-US", color_scheme=theme, viewport={"width": 1440, "height": 900}, device_scale_factor=1.5).new_page()
                page.goto(url)
                page.evaluate("x => localStorage.setItem('language', x)", language)

                def shot(name, route, ready, act=None):
                    page.goto(f"{url}/#/{route}")
                    page.reload()
                    page.locator(ready).first.wait_for()
                    if act:
                        act()
                    page.evaluate("document.fonts.ready")
                    page.wait_for_timeout(300)
                    page.screenshot(path=str(Path(folder) / f"{name}-{theme}.png"))
                shot("progress", f"jobs/{first}", ".rotunda")
                shot("read", "read?sort=likes", ".post")
                shot("networks", "graph?kind=follows", ".canvas circle", lambda: (page.locator("circle[data-name=circular_line]").click()))
                if folder != HERE:
                    shot("jobs", "jobs", ".rotunda")
                    shot("accounts", "accounts", ".account")
                    shot("new", "new", ".kinds", lambda: page.locator("textarea").nth(1).fill("free fares\nbus"))
                    shot("label", "label", ".provider")
                    shot("settings", "settings", "form")
            browser.close()
        server.force_exit = server.should_exit = True


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE, sys.argv[2] if len(sys.argv) > 2 else "en")
