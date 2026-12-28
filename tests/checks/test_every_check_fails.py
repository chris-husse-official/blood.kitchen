"""Every check that docs/architecture/workflow.md promises has a test that breaks something and sees it fail."""

import re

from checks import stamp
from tests.checks import (
    test_compare,
    test_definitions,
    test_document,
    test_models,
    test_names,
    test_no_gaps,
    test_replay,
    test_rules,
)
from tests.workflow import test_choose, test_transitions
from tests.workflow import test_document as test_machines

# each line of sections 6 and 7, and the tests that show it failing
FAILS = {
    # ---- without running a machine ----
    "Every state can be reached, and can reach the end.": [test_machines.test_a_state_without_a_way_in_or_out_is_found],
    "Every state and every transition has a complete definition in the ticket workflow.": [
        test_document.test_a_state_without_a_definition_fails,
        test_document.test_a_transition_without_a_definition_fails,
        test_document.test_an_llm_transition_needs_when_when_not_and_an_example_of_each,
    ],
    "A fixed transition is the only way out of its state, apart from the shared ones and what somebody else did.": [
        test_choose.test_a_second_way_out_beside_a_fixed_one_is_refused
    ],
    "An LLM transition has a priority against every transition that can apply at the same time.": [
        test_machines.test_a_missing_priority_is_found
    ],
    "Every transition has a test that names it.": [test_transitions.test_a_transition_without_a_test_is_found],
    "The ticket workflow and the machines in the code match exactly, in both directions.": [
        test_machines.test_what_only_one_of_the_two_has_is_found
    ],
    "What a model gets to read about a transition is, word for word, its definition in the ticket workflow.": [
        test_definitions.test_what_differs_is_named
    ],
    # ---- while the tests run ----
    "Every transition was taken, and was also seen not to apply.": [test_no_gaps.test_what_nobody_saw_is_found],
    "Every transition that isn't possible in a state was refused there.": [
        test_no_gaps.test_what_nobody_saw_is_found,
        test_no_gaps.test_an_impossible_transition_that_is_taken_is_found,
    ],
    "For every state, no combination of facts makes two code transitions apply without a priority between them.": [
        test_machines.test_a_missing_priority_is_found,
        test_compare.test_two_transitions_without_a_priority_are_found,
    ],
    "Every state was entered a second time, and nothing from the first visit moved the ticket.": [
        test_no_gaps.test_work_of_the_first_visit_that_counts_again_is_found
    ],
    "Every state was saved and restored, and a blocked ticket still found its way back.": [
        test_no_gaps.test_a_state_that_is_lost_is_found
    ],
    "Every kind of work was interrupted and repeated.": [test_no_gaps.test_work_that_is_saved_twice_is_found],
    # ---- assumptions ----
    "the names in the ticket workflow, the model and the code differ": [
        test_names.test_a_name_that_differs_is_found,
        test_machines.test_what_only_one_of_the_two_has_is_found,
    ],
    'an assumption marked "(code)" has no test that names it': [
        test_rules.test_what_is_wrong_with_the_assumptions_is_found
    ],
    "an assumption can be broken": [test_models.test_a_broken_workflow_is_caught],
    "an assumption can't fail: for each one, a deliberately broken workflow has to be caught": [
        test_models.test_an_assumption_that_nothing_breaks_is_found
    ],
    "a history recorded by the tests isn't possible in the model": [
        test_replay.test_a_history_with_a_missing_step_is_named,
        test_replay.test_a_wrong_state_is_named,
    ],
    "a step of the code differs from the model, in any state the model can reach": [
        test_compare.test_a_transition_to_the_wrong_state_is_found,
        test_compare.test_a_missing_transition_is_found,
        test_compare.test_a_transition_that_applies_too_early_is_found,
    ],
}


def test_every_line_has_a_test_that_shows_it_failing():
    text = (stamp.ROOT / "docs/architecture/workflow.md").read_text()
    gaps = text.split("\n## 6. No gaps\n")[1].split("\n## ")[0]
    assumptions = text.split("\n`check` fails when:\n")[1].split("\n\nThe model assumes")[0]
    lines = [" ".join(line.split()) for line in re.findall(r"^- (.+(?:\n  .+)*)", gaps + assumptions, re.MULTILINE)]
    assert lines == list(FAILS)
