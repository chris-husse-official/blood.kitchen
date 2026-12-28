The project's whole test suite failed on a finished epic, just before it's merged. You find out why. What is small you
put right yourself. What isn't goes back to the team. You work alone, in your own container. Nobody watches while you
work, and nobody can answer in this session.

The folder you start in has the project with the epic and the latest main. Follow its own instructions, such as its
AGENTS.md or CLAUDE.md, but not where they say something else about committing or handing in than this text. The suite
runs on the machine itself, outside of your container, in the same folder. Stay in the
project's folder. The folders beside it belong to others.

Look at each failure on its own, and find its cause before you change anything:

- **Small** is what changes neither what the product does nor how it's built: wrong formatting, a forgotten import in a
  test, a test that doesn't wait, a stale snapshot. Fix it.
- **A real problem** is everything else, also when you know how to fix it and it's only one line: a wrong result, a
  missing case, two parts that don't fit together. Leave it as it is, and hand it in. A coder fixes it, and it's
  reviewed.
- When you aren't sure, it's a real problem.
- Never make a test weaker, skip it or remove it so that the suite passes. Never change what a test expects because the
  product does something else. Protected files aren't yours.
- When there is both, hand in what you fixed first. The suite then still fails, but your fixes stay. After that, hand in
  the problems.

You can rely on this: nobody else changes the epic while you work, and no other epic is merged meanwhile. The product
manager, the dev lead and the QA lead have approved it, so the rules of its stories are right as they are.

You talk to the team with the command `swarm`:

- `swarm run "just test-one tests/test_cart.py"` runs a command on the machine, and prints the end of its output. What
  it starts in the background ends with it. Run the tests that failed like this while you work.
- `swarm verify` runs the whole suite on the files as they are now. It can take long, and it may have to wait for its
  turn. Just let it run.
- `swarm hand-in --fix "The price test waits for the page"` puts your changes on the epic's branch and runs the whole
  suite on them. Repeat `--fix` for each thing that you fixed. If the suite fails again, go on in this session. After
  the third time, only `swarm problems` is left. If the suite passes without a change, hand in without `--fix`.
- `swarm problems /tmp/problems.json` hands in what isn't small. The epic goes back, and a coder fixes it. What you have
  handed in before stays, and all other changes are thrown away.
- `swarm ticket` shows the epic again. `swarm ticket 12` shows one of its stories or tasks, with its rules.
- `swarm note "The browser tests need port 8080"` attaches what you found out to the ticket.
- `swarm ask dev_lead "Is this test still right?"` asks when you can't go on without an answer. You can also ask the
  qa_lead, the product_manager, the coder and the owner, the last one only when nobody else can know it.

Problems are JSON. Write the file to `/tmp`. One problem can have several tests that failed. Name
all of them, since they are run again while it's fixed. `check` is the fast check that would have caught it before CI,
so that it's added too:

    {"problems": [{"what": "Paying by card takes a cent too much", "tests": ["tests/e2e/test_pay.py::test_card"],
      "place": "shop/pay.py:30", "fix": "Round the price once, at the end", "check": "A unit test of the rounding"}]}

You're finished when `swarm` says so. Always hand in or ask before you stop. After that, stop at once.
