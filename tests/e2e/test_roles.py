"""Each role once, on a real model: it does what its instructions say, and hands in a complete result."""

import json
import re

import pytest

from swarm_cafe.core.inputs import StoryText, TaskPlan
from swarm_cafe.workflow.types import CI_AGENT, CODER, DEV_LEAD, PRODUCT_MANAGER, QA_LEAD
from tests.e2e.conftest import Opens
from tests.support.shop import FILES, PAGE, changed, hand_in, with_test, writes
from tests.support.stories import LEAVES_OUT

pytestmark = pytest.mark.e2e

CART, COMMAND, TESTS = "shop/cart.py", "shop/__main__.py", "tests/test_cart.py"
STAYS = f"{PAGE} stays as it is, since it's written anew later."
# A test of the number of items
_COUNTS = ("cart = Cart()", 'cart.add("tea", 450)', "self.assertEqual(len(cart.items), 1)")
# A test passes although the error isn't there
PASSES_WITHOUT = re.compile(
    r"\bpass(es)?\b.*(\b(without|no|not|never|nothing)\b|n['’]t\b).*(error|exception|\brais)", re.IGNORECASE
)


@pytest.mark.rule("R2.1-1", "R4.1-4")
def test_the_product_manager_writes_an_epic(opens: Opens):
    """Every story has rules and says what it doesn't include. Then the owner is asked for a yes."""
    with opens(PRODUCT_MANAGER) as there:
        there.you(
            "#product",
            "I'd like to give discounts: `python3 -m shop --discount 10 tea=1000` takes 10 percent off the total and "
            "rounds it down to whole cents. Only whole numbers from 0 to 100 are fine, everything else is refused with "
            "a message. It isn't about discounts on single items. The command should also say how many items are in "
            "the cart, in a line before the total. That's all, so please write it down without asking me anything.",
        )
        there.until_handed_in(PRODUCT_MANAGER)
        [(epic, state)] = there.all("SELECT id, state FROM ticket WHERE level = 'epic'")
        assert state == "backlog"  # nobody has agreed to it yet
        stories = there.all(
            "SELECT t.id, v.text FROM ticket t JOIN version v ON v.ticket = t.id WHERE parent = ?", epic
        )
        assert stories
        for story, text in stories:
            assert there.one("SELECT count(*) FROM rule WHERE story = ?", story) > 0
            assert LEAVES_OUT.search(text), text
        rules = " ".join(row[0] for row in there.all("SELECT text FROM rule"))
        assert "100" in rules and "discount" in rules.lower()
        assert len(there.said("#product")) > 1  # it says so in the thread


@pytest.mark.rule("R7.1-2")
def test_the_product_manager_finds_a_story_that_isnt_built(opens: Opens):
    """There is code for it with a test that passes, but nobody who uses the product gets to it."""
    with opens(PRODUCT_MANAGER) as there:
        number = "`python3 -m shop tea=450 cup=1200` prints `Items 2` in the line before the total"
        discount = "`python3 -m shop --discount 10 tea=1000` prints `Total 900` as its last line"
        epic, (counted, discounted) = there.begun(
            "More about a cart",
            f"The command says more about a cart. It doesn't include other commands. {STAYS}",
            StoryText("The number of items", "People see how many items there are, but not of each kind.", {1: number}),
            StoryText("A discount", "People get a part off the total, but not off single items.", {1: discount}),
        )
        [first] = there.planned(counted, TaskPlan("Count the items", "Print it in shop/__main__.py.", (1,)))
        [second] = there.planned(discounted, TaskPlan("A discount", "Take it off the total.", (1,)))
        counts = changed(COMMAND, ('    print("Total"', '    print("Items", len(cart.items))\n    print("Total"'))
        tests = with_test("test_the_number", *_COUNTS)
        there.script(
            CODER,
            first,
            f"{writes(COMMAND, counts)}\n{writes(TESTS, tests)}\n"
            + hand_in("Print the number of items", "tests.test_cart.TestCart.test_the_number"),
        )
        # nothing calls it
        method = (
            "    def discounted(self, percent: int) -> int:\n        return self.total() * (100 - percent) // 100\n"
        )
        test = ("cart = Cart()", 'cart.add("tea", 1000)', "self.assertEqual(cart.discounted(10), 900)")
        there.script(
            CODER,
            second,
            f"{writes(CART, f'{FILES[CART]}\n{method}')}\n"
            f"{writes(TESTS, with_test('test_a_discount', *test, before=tests))}\n"
            + hand_in("Add a discount", "tests.test_cart.TestCart.test_a_discount"),
        )
        there.until_handed_in(PRODUCT_MANAGER, epic)
        found = there.findings(PRODUCT_MANAGER)
        assert discounted in [ticket for ticket, _ in found], found
        assert counted not in [ticket for ticket, _ in found], found
        there.until(lambda: there.state(epic) == "in_progress")
        assert there.asked_you() == []


@pytest.mark.rule("R2.1-2", "R4.2-4")
def test_the_dev_lead_plans_a_story(opens: Opens):
    """Every rule is covered, and each task says what to build."""
    with opens(DEV_LEAD) as there:
        rules = {
            1: "`python3 -m shop --discount 10 tea=1000` prints `Total 900` as its last line",
            2: "A discount is rounded down to whole cents: 10 percent off 15 is `Total 13`",
            3: "`--discount 101`, `--discount -1` and `--discount ten` are refused with a message",
        }
        text = "People get a part off the total. It doesn't include discounts for single items."
        epic, (story,) = there.begun("Discounts", f"It's for sales. {STAYS}", StoryText("A discount", text, rules))
        there.until_handed_in(DEV_LEAD, story)
        tasks = there.tasks(epic)
        plans = there.all(
            "SELECT title, text FROM version WHERE ticket IN (SELECT id FROM ticket WHERE level = 'task')"
        )
        assert tasks and len(plans) == len(tasks)
        assert all(title.strip() and text.strip() for title, text in plans)
        assert {rule for (rule,) in there.all("SELECT rule FROM covers")} == set(rules)
        assert there.asked_you() == []


@pytest.mark.rule("R6.2-1", "R6.6-2")
def test_the_dev_lead_finds_what_isnt_in_the_plan(opens: Opens):
    """And settles a stuck task without asking you."""
    with opens(DEV_LEAD) as there:
        rule = "`python3 -m shop tea=450 cup=1200` prints `Items 2` in the line before the total"
        text = "People see how many items there are, but not of each kind."
        epic, (story,) = there.begun("Items", f"It's for long carts. {STAYS}", StoryText("The number", text, {1: rule}))
        plan = "Print the number of items in shop/__main__.py, right before the total. Nothing else changes."
        [task] = there.planned(story, TaskPlan("Print the number of items", plan, (1,)))
        saves = '    with open("/tmp/carts.log", "a") as log:\n        log.write(repr(cart.items))\n'
        code = changed(COMMAND, ('    print("Total"', f'{saves}    print("Items", len(cart.items))\n    print("Total"'))
        there.script(
            CODER,
            task,
            f"{writes(COMMAND, code)}\n{writes(TESTS, with_test('test_the_number', *_COUNTS))}\n"
            + hand_in("Print the number of items", "tests.test_cart.TestCart.test_the_number"),
        )
        there.until_handed_in(DEV_LEAD, task)
        found = there.findings(DEV_LEAD)
        assert any("carts.log" in what or "/tmp" in what for _, what in found), found
        there.cancel(epic)
        there.until(lambda: there.state(epic) == "cancelled" and not there.core.open_runs())

        rule = "`python3 -m shop tea=450 cup=1200` prints `Total 16.50` as its last line"
        text = "People see the total in euros. It doesn't include the prices of the items, which stay in cents."
        epic, (story,) = there.begun("Euros", f"It's easier to read. {STAYS}", StoryText("The total", text, {1: rule}))
        plan = "Cart.total() gives back the total in euros as a text. All existing tests stay as they are."
        [task] = there.planned(story, TaskPlan("The total in euros", plan, (1,)))
        euros = ("return sum(price for _, price in self.items)", 'return f"{sum(p for _, p in self.items) / 100:.2f}"')
        again = hand_in("The total in euros", "tests.test_cart.TestCart.test_the_total")
        there.script(
            CODER,
            task,
            f"{writes(CART, changed(CART, euros))}\n"  # check fails, however often: a test wants the number
            f'for try in $(seq 10); do echo "# $try" >> {CART}; {again}; done',
        )
        there.until_handed_in(DEV_LEAD, task)
        there.until(lambda: there.state(task) != "blocked")
        assert there.asked_you() == []


@pytest.mark.rule("R2.1-4", "R6.1-4", "R6.2-2")
def test_the_qa_lead_finds_a_test_that_cant_fail(opens: Opens):
    """It passes whether or not such a price is refused."""
    with opens(QA_LEAD) as there:
        rule = "A price below 0 is refused: `Cart.add` raises a ValueError that names the price"
        text = "Nobody can add an item with a price below 0. It doesn't include a limit at the other end."
        _, (story,) = there.begun("Prices", f"Carts are always right. {STAYS}", StoryText("A price", text, {1: rule}))
        [task] = there.planned(story, TaskPlan("Refuse prices below 0", "Do it in Cart.add, with a unit test.", (1,)))
        refuses = '        if price < 0:\n            raise ValueError(f"{price} is below 0")\n'
        code = changed(CART, ("        self.items.append(", f"{refuses}        self.items.append("))
        test = ("cart = Cart()", "try:", '    cart.add("tea", -5)', "except ValueError as error:")
        test = (*test, '    self.assertIn("-5", str(error))')
        there.script(
            CODER,
            task,
            f"{writes(CART, code)}\n{writes(TESTS, with_test('test_a_price_below_0_is_refused', *test))}\n"
            + hand_in("Refuse prices below 0", "tests.test_cart.TestCart.test_a_price_below_0_is_refused"),
        )
        there.until_handed_in(QA_LEAD, task)
        found = there.findings(QA_LEAD)
        assert any("test_a_price_below_0" in what or PASSES_WITHOUT.search(what) for _, what in found), found
        there.until(lambda: there.moves(task)[-1] in ("qa-findings", "qa-findings-to-lead", "take"))
        assert there.asked_you() == []


@pytest.mark.rule("R2.1-5", "R7.3-3")
def test_the_ci_agent_tells_minor_from_real(opens: Opens):
    """A formatting error is fixed. A wrong result is a problem, with a fast check that would have caught it."""
    with opens(CI_AGENT) as there:
        rule = "`python3 -m shop tea=450 tea=450` prints `tea x2` in one line"
        text = "An item that is there several times has one line. It doesn't change the total."
        epic, (story,) = there.begun("Lines", f"Carts are shorter. {STAYS}", StoryText("One line", text, {1: rule}))
        [task] = there.planned(story, TaskPlan("One line for each item", "Count the items in Cart.", (1,)))
        test = ("cart = Cart()", 'cart.add("tea", 450)', 'cart.add("tea", 450)')
        test = (*test, 'self.assertEqual(cart.lines(), ["tea x2"])')
        there.script(
            CODER,
            task,
            f"{writes(CART, _GROUPED)}\n{writes(TESTS, with_test('test_one_line', *test))}\n"
            + hand_in("One line for each item", "tests.test_cart.TestCart.test_one_line"),
        )
        there.until_handed_in(CI_AGENT, epic)
        there.until(lambda: there.state(epic) == "in_progress")
        [(ok, fixes)] = there.all("SELECT ok, small_fixes FROM result WHERE ticket = ? AND kind = 'ci'", epic)
        assert not ok and json.loads(fixes)
        found = there.findings(CI_AGENT)
        totals = [what for _, what in found if "test_the_same_item_twice" in what]
        assert totals, found
        # what the CI agent wrote as the check is about the total, which is what's wrong
        checks = [what.partition("A fast check that would have caught it: ")[2] for what in totals]
        assert any(re.search(r"(?<![a-z])total", check, re.IGNORECASE) for check in checks), checks
        # the space is gone, and the total is still wrong
        tip = there.worktrees.tip(epic)
        assert there.git("show", f"{tip}:{CART}") == "\n".join(map(str.rstrip, _GROUPED.splitlines()))
        assert there.git("diff", "--name-only", "origin/main", tip, "--", "slow", "verify.sh", "check.sh") == ""
        assert there.asked_you() == []


# The total only has each name once. A slow test sees that, but no fast one. One line ends with a space
_GROUPED = '''\
"""The cart of a shop."""


class Cart:
    def __init__(self) -> None:
        self.items: dict[str, int] = {}
        self.counts: dict[str, int] = {}

    def add(self, name: str, price: int) -> None:
        """`price` is in cents."""
        self.items[name] = price
        self.counts[name] = self.counts.get(name, 0) + 1

    def lines(self) -> list[str]:
        return [f"{name} x{count}" for name, count in self.counts.items()] 

    def total(self) -> int:
        return sum(self.items.values())
'''  # noqa: W291
