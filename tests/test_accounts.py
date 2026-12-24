import asyncio

import pytest
from conftest import make_post

from x_panopticus.domain.errors import Conflict, DomainError


def overview(world):
    return {x["username"]: x for x in asyncio.run(world.c.accounts.overview())}


def test_first_account_is_used_and_the_next_waits(world):
    world.add_account("second")
    assert {k: v["status"] for k, v in overview(world).items()} == {"reader": "in_use", "second": "ready"}


def test_lost_account_is_reported_and_never_replaced_automatically(world):
    world.add_account("second")
    world.x.pages["from:ada"] = [[make_post(10)]]
    world.x.lost.add("reader")
    job = world.add(mode="raw", queries="from:ada")
    world.drain()
    down = overview(world)["reader"]
    assert down["status"] == "down" and down["down_at"] and "32" in down["down_reason"]
    assert world.job(job).reason == "session_invalid" and world.c.settings.hold() == "session_invalid"
    assert world.x.sent == []

    asyncio.run(world.c.accounts.use("second"))  # the person's choice sets things going again
    world.drain()
    assert world.job(job).status == "done"
    after = overview(world)
    assert after["reader"]["status"] == "down" and after["second"]["requests_today"] == 2


def test_down_account_needs_a_good_test_or_new_cookies(world):
    world.x.lost.add("reader")
    assert asyncio.run(world.c.accounts.test("reader")) is False
    with pytest.raises(Conflict):
        asyncio.run(world.c.accounts.use("reader"))
    world.x.lost.clear()
    assert asyncio.run(world.c.accounts.test("reader")) is True
    assert overview(world)["reader"]["status"] == "in_use"


def test_testing_another_account_does_not_put_it_in_use(world):
    world.add_account("second")
    asyncio.run(world.c.accounts.test("second"))
    now = overview(world)
    assert now["reader"]["status"] == "in_use" and now["second"]["requests_today"] == 1 and now["reader"]["requests_today"] == 0


def test_cap_is_per_account(world):
    world.c.settings.store(world.c.settings.load().changed({"daily_cap": 1}))
    world.add_account("second")
    job = world.add(mode="raw", queries="from:ada")
    world.drain()
    assert world.job(job).reason == "budget"


@pytest.mark.parametrize("token,ct0,code", [("ct0=abc", "b" * 160, "bad_auth_token"), ("a" * 40, "", "bad_ct0")])
def test_bad_paste_is_caught_before_reaching_x(world, token, ct0, code):
    with pytest.raises(DomainError) as e:
        asyncio.run(world.c.accounts.add("x", token, ct0))
    assert e.value.code == code and world.x.sent == []
