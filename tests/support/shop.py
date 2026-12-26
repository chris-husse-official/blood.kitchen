"""A small shop in Python that real agents work on. It needs nothing but Python, in the container and on the machine."""

import base64
import shlex

PAGE = "docs/product.md"  # it's protected
FILES = {
    ".gitignore": "__pycache__/\n",
    "AGENTS.md": f"""\
# A shop

- `{PAGE}` describes what the shop does. It's protected.
- The code is in `shop/`, and only needs Python's standard library. Try it with `python3 -m shop tea=450 cup=1200`.
- `sh check.sh` is the fast check: the unit tests in `tests/`. One of them alone:
  `python3 -m unittest tests.test_cart.TestCart.test_the_total`
- `sh verify.sh` is the whole suite: check, the slow tests in `slow/`, and the formatting.
""",
    PAGE: """\
# The shop

`python3 -m shop tea=450 cup=1200` puts these items in a cart, with their prices in cents. It prints a line for each
item with its name and its price, and `Total 1650` as the last line.
""",
    "shop/__init__.py": "",
    "shop/cart.py": '''\
"""The cart of a shop."""


class Cart:
    def __init__(self) -> None:
        self.items: list[tuple[str, int]] = []

    def add(self, name: str, price: int) -> None:
        """`price` is in cents."""
        self.items.append((name, price))

    def lines(self) -> list[str]:
        return [f"{name} {price}" for name, price in self.items]

    def total(self) -> int:
        return sum(price for _, price in self.items)
''',
    "shop/__main__.py": '''\
"""Prints a cart: `python3 -m shop tea=450 cup=1200`."""

import sys

from shop.cart import Cart


def main(words: list[str]) -> None:
    cart = Cart()
    for word in words:
        name, _, price = word.partition("=")
        cart.add(name, int(price))
    for line in cart.lines():
        print(line)
    print("Total", cart.total())


if __name__ == "__main__":
    main(sys.argv[1:])
''',
    "tests/__init__.py": "",
    "tests/test_cart.py": """\
import unittest

from shop.cart import Cart


class TestCart(unittest.TestCase):
    def test_the_total(self):
        cart = Cart()
        cart.add("tea", 450)
        cart.add("cup", 1200)
        self.assertEqual(cart.total(), 1650)
""",
    "slow/__init__.py": "",
    "slow/test_command.py": """\
import subprocess
import sys
import unittest


class TestCommand(unittest.TestCase):
    def last_line(self, *words):
        done = subprocess.run([sys.executable, "-m", "shop", *words], capture_output=True, text=True, check=True)
        return done.stdout.splitlines()[-1]

    def test_two_items(self):
        self.assertEqual(self.last_line("tea=450", "cup=1200"), "Total 1650")

    def test_the_same_item_twice(self):
        self.assertEqual(self.last_line("tea=450", "tea=450"), "Total 900")
""",
    "check.sh": "python3 -m unittest discover -s tests -t .\n",
    "verify.sh": """\
code=0
sh check.sh || code=1
python3 -m unittest discover -s slow -t . || code=1
if grep -rn --include='*.py' ' $' shop tests slow; then
    echo "Formatting: the lines above end with a space"
    code=1
fi
exit $code
""",
}


def changed(file: str, *changes: tuple[str, str]) -> str:
    """The text of a file with something else in it."""
    text = FILES[file]
    for old, new in changes:
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    return text


def writes(file: str, text: str) -> str:
    """The line of a script that writes this file."""
    return f"echo {base64.b64encode(text.encode()).decode()} | base64 -d > {shlex.quote(file)}"


def hand_in(message: str, test: str) -> str:
    return f"swarm hand-in --message {shlex.quote(message)} --test 1={test}"


def with_test(name: str, *lines: str, before: str = FILES["tests/test_cart.py"]) -> str:
    """The unit tests, and one more."""
    body = "".join(f"        {line}\n" for line in lines)
    return f"{before}\n    def {name}(self):\n{body}"
