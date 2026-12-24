import asyncio

from conftest import make_post, make_profile

from x_panopticus.application.pacing import Pacer


def test_collects_pages_paces_and_counts(world):
    world.x.pages["from:ada"] = [[make_post(10), make_post(11)], [make_post(11), make_post(12)]]
    job = world.add(mode="raw", queries="from:ada")
    world.drain()
    step = world.c.jobs.steps(job)[0]
    assert (world.job(job).status, step.state, step.found, step.new, step.pages) == ("done", "done", 3, 3, 2)
    assert world.slept == [90, 20]  # control search first, then a step pause, then a page pause
    assert world.c.requests.today("reader") == 3
    found = world.c.posts.page({"job": job}, "newest", 10, 0)["items"]
    assert {x["id"] for x in found} == {10, 11, 12} and found[0]["sources"][0]["collection"] == "study"


def test_zero_counts_only_when_search_is_proven_to_work(world):
    job = world.add(mode="raw", queries="from:nobody")
    world.drain()
    assert world.states(job) == ["empty"] and world.x.sent == ["news", "from:nobody", "news"]


def test_broken_search_holds_the_queue_and_keeps_zeros_out(world):
    job = world.add(mode="raw", queries="a\nb\nc\nd")
    later = world.add(mode="raw", queries="z")
    original = world.x._stream

    def breaks(target, cursor, field="posts"):
        if world.x.sent.count("news") == 1:
            world.x.pages["news"] = []
        return original(target, cursor, field)

    world.x._stream = breaks
    world.drain()
    assert (world.job(job).status, world.job(job).reason) == ("paused", "canary_failed")
    assert world.states(job) == ["pending"] * 4
    assert world.job(later).status == "queued" and world.c.settings.hold() == "canary_failed"


def test_foreign_author_stops_and_is_not_saved(world):
    world.x.pages["from:ada"] = [[make_post(10, "mallory")]]
    job = world.add(mode="raw", queries="from:ada")
    world.drain()
    assert world.job(job).reason == "foreign_author" and world.c.posts.overview({})["total"] == 0


def test_stops_on_rate_limit_and_resumes_from_the_same_place(world):
    world.x.pages["from:ada"] = [[make_post(10)], [make_post(11)], [make_post(12)]]
    job = world.add(mode="raw", queries="from:ada")
    world.x.fail_after = 3
    world.drain()
    assert (world.job(job).status, world.job(job).reason, world.c.settings.hold()) == ("paused", "rate_limit", "rate_limit")
    world.x.fail_after, world.x.sent = None, []

    async def resume():
        world.c.scheduler.enqueue(job)
        await world.c.scheduler.run_next()

    asyncio.run(resume())
    assert world.x.sent == ["news", "from:ada#2"]
    assert world.c.jobs.steps(job)[0].found == 3 and world.job(job).status == "done"


def test_daily_cap_pauses_and_continues_next_day(world):
    world.x.pages["from:ada"] = [[make_post(10)], [make_post(11)]]
    world.c.settings.store(world.c.settings.load().changed({"daily_cap": 2}))
    job = world.add(mode="raw", queries="from:ada")
    world.drain()
    assert world.job(job).reason == "budget" and world.c.settings.hold() == "" and world.c.requests.today("reader") == 2
    world.c.db.run("UPDATE requests SET day='2000-01-01'")
    world.drain()
    assert world.job(job).status == "done"


def test_no_cap_by_default(world):
    assert Pacer(world.c.settings, world.c.requests, lambda: "reader").has_budget()
    assert world.c.settings.load().daily_cap == 0


def test_closed_window_is_not_searched_twice(world):
    query = "from:ada until:2023-02-01"
    world.x.pages[query] = [[make_post(10)]]
    world.add(mode="raw", queries=query)
    world.drain()
    world.x.sent = []
    again = world.add(mode="raw", queries=query)
    world.drain()
    assert world.x.sent == [] and world.c.jobs.steps(again)[0].found == 1
    assert world.c.posts.overview({"job": again})["total"] == 1


def test_most_liked_goes_down_only_while_needed(world):
    jan, feb = "since:2023-01-01 until:2023-02-01", "since:2023-02-01 until:2023-03-01"
    world.x.pages[f"from:ada min_faves:1000 {jan}"] = [[make_post(10)]]
    world.x.pages[f"from:ada min_faves:500 -min_faves:1000 {jan}"] = [[make_post(11), make_post(12)]]
    world.x.pages[f"from:ada min_faves:200 -min_faves:500 {jan}"] = [[make_post(13), make_post(14)]]
    job = world.add("top", accounts="ada", since="2023-01-01", until="2023-03-01", goal=5)
    world.drain()
    states = world.states(job)
    # January: top band, no probe, 500+, 200+, then enough. February: top band, empty probe, stop.
    assert states[:7] == ["done", "skipped", "done", "done", "skipped", "skipped", "skipped"]
    assert states[7:] == ["empty", "empty"] + ["skipped"] * 5
    assert world.job(job).status == "done"
    assert sum(feb in str(x) for x in world.x.sent) == 2


def test_following_protected_missing_and_incomplete(world):
    world.x.profiles = {"locked": make_profile(5, "locked", protected=True), "ada": make_profile(6, "ada", following=10)}
    world.x.pages[6] = [[make_profile(20, "x"), make_profile(21, "y")]]
    job = world.add("following", accounts="locked,ghost,ada")
    world.drain()
    assert world.states(job) == ["protected", "not_found", "pending"] and world.job(job).reason == "incomplete"

    async def resume():
        world.c.scheduler.enqueue(job)
        await world.c.scheduler.run_next()

    asyncio.run(resume())  # still short the second time: accepted, with a warning in the log
    assert world.job(job).status == "done"
    assert world.c.network.page({"source": "ada"}, 10, 0)["total"] == 2


def test_single_posts_and_replies(world):
    world.x.pages[50] = make_post(50)
    world.x.pages[60] = [[make_post(61, "bob", inReplyToTweetId=60)]]
    a, b = world.add("tweets", tweets="50,51"), world.add("replies", tweets="60")
    world.drain()
    assert world.states(a) == ["done", "not_found"] and world.states(b) == ["done"]
    assert world.c.posts.page({"job": b}, "newest", 5, 0)["items"][0]["type"] == "reply"


def test_pausing_a_running_job_keeps_what_was_collected(world):
    world.x.pages["from:ada"] = [[make_post(i)] for i in range(10, 200)]
    job = world.add(mode="raw", queries="from:ada")

    async def go():
        run = asyncio.create_task(world.c.scheduler.run_next())
        while world.c.posts.overview({})["total"] < 3:
            await asyncio.sleep(0)
        world.c.scheduler.pause(job)
        await run

    asyncio.run(go())
    assert (world.job(job).status, world.job(job).reason) == ("paused", "user")
    step = world.c.jobs.steps(job)[0]
    assert step.state == "pending" and step.cursor == str(step.found) and world.c.settings.hold() == ""


def test_nothing_starts_without_an_account(world):
    asyncio.run(world.c.accounts.delete("reader"))
    job = world.add(mode="raw", queries="from:ada")
    world.drain()
    assert world.job(job).status == "queued" and world.x.sent == []


def test_restart_recovers_a_running_job(world):
    job = world.add(mode="raw", queries="from:ada")
    world.c.jobs.set_status(job, "running")
    world.c.jobs.recover()
    assert (world.job(job).status, world.job(job).reason) == ("paused", "restart")
