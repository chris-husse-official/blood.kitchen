"""The order of the merges that follows from what the repositories of a project need of each other."""

import random

import pytest

from swarm_cafe.workflow.order import Repositories, added_merges, all_needed, in_words, wrong_needs


@pytest.mark.parametrize(
    ("names", "needs", "wanted"),
    [
        ("web api", {"web": ["api"]}, "api web"),
        ("api web", {"web": ["api"]}, "api web"),
        ("web api", {}, "web api"),
        ("web api", {"web": [], "api": []}, "web api"),
        ("app web api", {"app": ["web"], "web": ["api"], "api": []}, "api web app"),
        ("docs app web api", {"app": ["web"], "web": ["api"]}, "docs api web app"),
        ("web docs api", {"web": ["api"]}, "docs api web"),
        ("web api", {"web": ["api"], "api": ["web"]}, "web api"),
    ],
)
def test_each_comes_after_what_it_needs(names: str, needs: dict[str, list[str]], wanted: str):
    """And otherwise as they were given. Even a circle, which no settings have, has an end."""
    assert Repositories(names.split(), needs).in_order() == wanted.split()


@pytest.mark.parametrize("seed", range(200))
def test_what_a_plan_lacks_comes_after_what_it_needs_and_before_what_needs_it(seed: int):
    """With any needs that have no circle, and any plan that keeps to them."""
    chance = random.Random(seed)
    names = chance.sample("abcdef", 6)
    needs = {name: [on for on in names[:at] if chance.random() < 0.3] for at, name in enumerate(names)}
    order, half_way = Repositories(sorted(names), needs).in_order(), chance.random() < 0.5
    in_plan = [name for name in names if chance.random() < 0.5]
    planned = {name: all_needed(needs, name) & set(in_plan) for name in in_plan}
    if gates := chance.random() < 0.5:
        order = ["gates", *order] if half_way else [order[0], "gates", *order[1:]]
    added = added_merges(order, planned, needs, half_way=half_way)
    assert added.keys() == set(order) - set(in_plan)
    before: dict[str, set[str]] = dict(planned)
    for name, others in added.items():
        before[name] = others.union(*(before[other] for other in others))  # those are there already
        assert all_needed(needs, name) <= before[name] | {"gates"}
        assert all(name not in all_needed(needs, other) for other in before[name])
    if gates:
        assert len(added["gates"]) <= (0 if half_way else 1)
        assert all("gates" in before[name] for name in added if name not in added["gates"] | {"gates"})


@pytest.mark.parametrize(
    ("needs", "wanted"),
    [
        ({"web": ["api"], "api": []}, []),
        ({"web": ["apii"]}, [("web", "there is no other repository 'apii', only api, app")]),
        ({"web": ["web"]}, [("web", "there is no other repository 'web', only api, app")]),
        ({"web": ["api"], "api": ["web"]}, [("web", "web needs api, api needs web. That is a circle")]),
        (
            {"app": ["web"], "web": ["api"], "api": ["app"]},
            [("app", "app needs web, web needs api, api needs app. That is a circle")],
        ),
    ],
)
def test_what_can_not_be_needed(needs: dict[str, list[str]], wanted: list[tuple[str, str]]):
    found = wrong_needs(["web", "api", "app"], needs)
    assert [name for name, _ in found] == [name for name, _ in wanted]
    assert all(said.startswith(why) for (_, said), (_, why) in zip(found, wanted, strict=True))


def test_what_leads_into_a_circle_is_not_named():
    ((name, said),) = wrong_needs(["a", "b", "c"], {"a": ["b"], "b": ["c"], "c": ["b"]})
    assert name == "b" and said.startswith("b needs c, c needs b. ")


def test_in_words():
    said = in_words({"web": ["api", "app"], "api": []}, ["web", "api", "app"])
    assert (
        said == "- `web`: needs `api`, `app`\n- `api`: needs no other one\n- `app`: nobody has said yet what it needs"
    )
