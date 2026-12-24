from datetime import date

import pytest

from x_panopticus.domain.errors import PlanError
from x_panopticus.domain.planning import expected_authors, is_closed, plan


def targets(kind, **params):
    return [x.target for x in plan(kind, params)]


def test_search_builder():
    assert targets("search", accounts="@ada, https://x.com/bob", any_words="qg, forças armadas", exclude="copa",
                   min_likes=5, max_likes=9, since="2022-12-15", until="2023-01-08", split="month") == [
        'from:ada (qg OR "forças armadas") -copa min_faves:5 -min_faves:10 since:2022-12-15 until:2023-01-01',
        'from:ada (qg OR "forças armadas") -copa min_faves:5 -min_faves:10 since:2023-01-01 until:2023-01-08',
        'from:bob (qg OR "forças armadas") -copa min_faves:5 -min_faves:10 since:2022-12-15 until:2023-01-01',
        'from:bob (qg OR "forças armadas") -copa min_faves:5 -min_faves:10 since:2023-01-01 until:2023-01-08']
    assert targets("search", accounts="ada,bob", per_account=False) == ["(from:ada OR from:bob)"]


@pytest.mark.parametrize("params,code", [
    ({}, "empty_query"), ({"accounts": "not a name"}, "bad_username"), ({"accounts": "a", "since": "x"}, "bad_date"),
    ({"accounts": "a", "split": "month"}, "split_needs_dates"),
    ({"accounts": "a", "since": "2023-02-01", "until": "2023-01-01"}, "bad_range"),
    ({"accounts": "a", "since": "1900-01-01", "until": "2023-01-01", "split": "day"}, "too_many_steps")])
def test_mistakes_are_explained(params, code):
    with pytest.raises(PlanError) as e:
        plan("search", params)
    assert e.value.code == code


def test_tweet_links_and_ids():
    assert targets("tweets", tweets="https://x.com/ada/status/123?s=20\n456\nhttps://twitter.com/i/status/789/photo/1") == ["123", "456", "789"]


@pytest.mark.parametrize("query,authors", [
    ("from:Ada since:2023-01-01", {"ada"}), ("(from:ada OR from:bob) bus", {"ada", "bob"}), ("from:ada (x OR y)", {"ada"}),
    ("from:ada OR fares", None), ("fares", None), ("fares -from:ada", None), ('"from:ada"', None), ("(from:ada OR fares)", None)])
def test_expected_authors(query, authors):
    assert expected_authors(query) == authors


def test_only_past_windows_are_closed():
    assert is_closed("from:a until:2023-01-01", date(2023, 1, 2))
    assert not is_closed("from:a until:2023-01-01", date(2023, 1, 1))
    assert not is_closed("from:a", date(2023, 1, 1))
