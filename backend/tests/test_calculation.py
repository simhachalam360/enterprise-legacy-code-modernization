"""Questions with values: the AI picks the lines, ordinary code works out the results."""

import json
from decimal import Decimal
from typing import Any

import pytest

from app.ai.calculation import ExpressionError, evaluate, has_values
from app.ai.context import CodeFile, Context, Line, render
from app.ai.metric import TARGET_SCHEMA
from app.ai.provider import Answer, Message
from app.ai.understanding import ask
from app.config import PROJECT_ROOT

QUESTION = "What happens when gross pay is 1500 in TAXCALC?"
CONDITION = (10, "IF LK-GROSS <= 1000", "1500 <= 1000")
FORMULA = (13, "COMPUTE LK-TAX ROUNDED = (LK-GROSS - 1000) * 0.20", "(1500 - 1000) * 0.20")


def source(path: str) -> Context:
    lines = (PROJECT_ROOT / "samples" / path).read_text("utf-8").splitlines()
    file = CodeFile(path, "0" * 64, lines, lines)
    return render([Line(file, number) for number in range(1, len(lines) + 1)])


TAXCALC = source("payroll/src/TAXCALC.cbl")
GROSS = "COMPUTE WS-GROSS = EMP-HOURS * EMP-RATE"
PAYOUT = "MOVE CLM-DAMAGE TO LS-PAYOUT"


class ScriptedProvider:
    model = "scripted"
    is_external = False

    def __init__(self, *turns: tuple[int, str, str] | str, target: str = FORMULA[1]) -> None:
        self.target = {"metric": "", "line": 0, "code": target, "part": ""}
        self.turns = list(turns)
        self.heard: list[str] = []

    def generate(self, system: str, messages: list[Message], schema: dict[str, Any]) -> Answer:
        if schema is TARGET_SCHEMA:
            return Answer(json.dumps(self.target), 1, 1)
        self.heard.append(messages[-1].content)
        turn = self.turns.pop(0)
        done = isinstance(turn, str)
        line, code, expression = (0, "", "") if isinstance(turn, str) else turn
        values = {"line": line, "code": code, "expression": expression, "done": done}
        return Answer(json.dumps({**values, "answer": turn if done else ""}), 1, 1)


def test_the_application_decides_the_branch_and_the_result() -> None:
    provider = ScriptedProvider(CONDITION, FORMULA, "The tax is 100.")
    answer = ask(provider, TAXCALC, QUESTION)
    assert answer.text == (
        "The tax is 100. Steps: 1500 <= 1000 is false; (1500 - 1000) * 0.20 = 100."
    )
    assert [citation["line"] for citation in answer.citations] == [10, 13]
    assert "1500 <= 1000 is false. So skip to ELSE" in provider.heard[1]
    assert "= 100" in provider.heard[2]


def test_a_line_after_if_or_else_needs_its_condition() -> None:
    free = (11, "MOVE 0 TO LK-TAX", "0")
    provider = ScriptedProvider(free, FORMULA, CONDITION, free, FORMULA, "The tax is 100.")
    answer = ask(provider, TAXCALC, QUESTION)
    assert (answer.text or "").startswith("The tax is 100. Steps: 1500 <= 1000 is false;")
    assert "go on with line 10: IF" in provider.heard[1]
    assert "go on with line 10: IF" in provider.heard[2]


def test_a_comment_does_not_continue_a_formula() -> None:
    payroll = source("payroll/src/PAYROLL.cbl")
    formula = (35, "COMPUTE WS-GROSS = EMP-HOURS * EMP-RATE", "100 * 15")
    overtime = (37, "IF EMP-HOURS > 160", "100 > 160")
    provider = ScriptedProvider(formula, overtime, "The gross pay is 1500.", target=GROSS)
    question = "What is the gross pay for 100 hours at a rate of 15?"
    assert ask(provider, payroll, question).status == "answered"


def test_a_call_leads_to_the_statements_of_the_called_program() -> None:
    provider = ScriptedProvider(
        (9, 'CALL "TAXCALC" USING LK-GROSS LK-TAX', ""), CONDITION, FORMULA, "The tax is 100."
    )
    assert ask(provider, TAXCALC, QUESTION).status == "answered"
    assert "Now TAXCALC runs:\n8: MAIN-PARA.\n10: IF" in provider.heard[1]


def test_named_conditions() -> None:
    provider = ScriptedProvider(
        (11, "EVALUATE TRUE", "TRUE"),
        (13, "MOVE CLM-DAMAGE TO LS-PAYOUT", "TRUE"),
        (12, "WHEN CLM-FIRE", "CLM-TYPE = 'F'"),
        (12, "WHEN CLM-FIRE", "TRUE"),
        (13, "MOVE CLM-DAMAGE TO LS-PAYOUT", "1000"),
        (21, "IF CLM-DAYS-LATE > 30", "0 > 30"),
        (24, "IF LS-PAYOUT > OWN-RISK", "1000 > 250"),
        (25, "SUBTRACT OWN-RISK FROM LS-PAYOUT", "1000 - 250"),
        "The payout is 750.",
        target=PAYOUT,
    )
    answer = ask(provider, source("claims/src/CLMPAY.cbl"), "Payout for a fire damage of 1000?")
    assert "Copy the WHEN line" in provider.heard[1]
    assert "Only an IF or WHEN" in provider.heard[2]
    assert "write TRUE if this WHEN line fits" in provider.heard[3]
    assert answer.text == (
        "The payout is 750. Steps: WHEN CLM-FIRE is true; 1000; 0 > 30 is false; "
        "1000 > 250 is true; 1000 - 250 = 750."
    )


def test_a_choice_leads_to_its_own_paragraph() -> None:
    fire_only = (13, "MOVE CLM-DAMAGE TO LS-PAYOUT", "9000")
    provider = ScriptedProvider(
        (14, "WHEN CLM-THEFT", "TRUE"),
        (31, 'IF CLM-POLICE-REPORT = "Y"', '"Y" = "Y"'),
        (32, "MOVE CLM-DAMAGE TO LS-PAYOUT", "9000"),
        (24, "IF LS-PAYOUT > OWN-RISK", "9000 > 250"),
        (36, "IF LS-PAYOUT > 5000", "9000 > 5000"),
        (37, "MOVE 5000 TO LS-PAYOUT", "5000"),
        (21, "IF CLM-DAYS-LATE > 30", "0 > 30"),
        (24, "IF LS-PAYOUT > OWN-RISK", "5000 > 250"),
        (25, "SUBTRACT OWN-RISK FROM LS-PAYOUT", "5000 - 250"),
        "4750",
        target=PAYOUT,
    )
    context = source("claims/src/CLMPAY.cbl")
    answer = ask(provider, context, "Payout for a theft damage of 9000 with a police report?")
    assert (answer.text or "").startswith("The LS-PAYOUT is 4750. Steps:")
    assert "Go on with line 31: IF CLM-POLICE-REPORT" in provider.heard[1]
    assert "Not finished: go on with line 36" in provider.heard[4]
    provider = ScriptedProvider(fire_only, *["The payout is 9000."] * 3, target=PAYOUT)
    assert ask(provider, context, "Payout for a theft damage of 9000?").status == "unproven"
    assert "runs only for line 12: WHEN CLM-FIRE" in provider.heard[1]


def test_the_ai_cannot_stop_early_or_take_both_branches() -> None:
    fire = (12, "WHEN CLM-FIRE", "TRUE")
    damage = (13, "MOVE CLM-DAMAGE TO LS-PAYOUT", "200")
    provider = ScriptedProvider(
        fire,
        damage,
        "The payout is 200.",
        (24, "IF LS-PAYOUT > OWN-RISK", "200 > 250"),
        (21, "IF CLM-DAYS-LATE > 30", "0 > 30"),
        (24, "IF LS-PAYOUT > OWN-RISK", "200 > 250"),
        (25, "SUBTRACT OWN-RISK FROM LS-PAYOUT", "250 - 200"),
        (27, "MOVE 0 TO LS-PAYOUT", "0"),
        "The payout is 0.",
        target=PAYOUT,
    )
    context = source("claims/src/CLMPAY.cbl")
    answer = ask(provider, context, "Payout for a fire damage of 200?")
    assert (answer.text or "").startswith("The payout is 0.")
    assert "Not finished: go on with line 21" in provider.heard[3]
    assert "Not finished: go on with line 21" in provider.heard[4]
    assert "Not finished: go on with line 27" in provider.heard[7]
    stubborn = ScriptedProvider(fire, damage, *["The payout is 200."] * 4, target=PAYOUT)
    assert ask(stubborn, context, "Payout for a fire damage of 200?").status == "unproven"


def test_every_visited_program_must_be_finished() -> None:
    files = [source("payroll/src/PAYROLL.cbl"), TAXCALC]
    both = render([line for context in files for line in context.lines])
    offset = len(files[0].lines)
    gross = (35, "COMPUTE WS-GROSS = EMP-HOURS * EMP-RATE", "170 * 20")
    tax = (offset + 10, "IF LK-GROSS <= 1000", "3400 <= 1000")
    result = (offset + 13, FORMULA[1], "(3400 - 1000) * 0.20")
    provider = ScriptedProvider(gross, tax, result, *["The gross pay is 3400."] * 4, target=GROSS)
    question = "What is the gross pay for 170 hours at a rate of 20?"
    assert ask(provider, both, question).status == "unproven"
    assert "go on with line 37: IF EMP-HOURS > 160" in provider.heard[-1]


def test_a_result_that_was_not_worked_out_is_never_shown() -> None:
    wrong = "The tax is 300."
    provider = ScriptedProvider(CONDITION, FORMULA, *[wrong] * 4)
    assert ask(provider, TAXCALC, QUESTION).status == "unproven"
    invented = (13, FORMULA[1], "(1500 - 777) * 0.20")
    provider = ScriptedProvider(CONDITION, invented, FORMULA, "The tax is 100.")
    assert (ask(provider, TAXCALC, QUESTION).text or "").startswith("The tax is 100.")
    assert "777" in provider.heard[2]


def test_a_formula_on_two_lines_is_one_step() -> None:
    payroll = source("payroll/src/PAYROLL.cbl")
    first = "COMPUTE WS-GROSS = 160 * EMP-RATE"
    provider = ScriptedProvider(
        (37, "IF EMP-HOURS > 160", "170 > 160"),
        (38, first, "160 * 20"),
        (0, "", "160 * 20 + (170 - 160) * 20 * 1.5"),
        (41, 'CALL "TAXCALC" USING WS-GROSS WS-TAX', ""),
        "The gross pay is 3500.",
        target=GROSS,
    )
    answer = ask(provider, payroll, "What is the gross pay for 170 hours at a rate of 20?")
    assert "has two lines" in provider.heard[2]
    assert (answer.status, (answer.text or "")[:23]) == ("answered", "The gross pay is 3500. ")


@pytest.mark.parametrize(
    ("expression", "result"),
    [
        ("(1500 - 1000) * 0.20", Decimal(100)),
        ("0.1 + 0.2", Decimal("0.3")),
        ("1,500 / 2", Decimal(750)),
        ("007 = 7", True),
        ("1000 <= 1000", True),
        ("5 <> 5", False),
        ('"Y" = "N"', False),
        ("NOT 1 > 2 AND 3 >= 3", True),
    ],
)
def test_expressions(expression: str, result: bool | Decimal) -> None:
    assert evaluate(expression) == result


@pytest.mark.parametrize(
    "expression",
    [
        "",
        "LK-GROSS - 1000",
        "__import__('os')",
        "9 ** 9 ** 9",
        "1 / 0",
        "(1).real",
        "1 +",
        "9" * 300,
    ]
    + ["(" * 90 + "1" + ")" * 90 + "x", "[1]", '"a" < "b"', "1 if 1 else 2"],
)
def test_nothing_but_arithmetic_is_accepted(expression: str) -> None:
    with pytest.raises(ExpressionError):
        evaluate(expression)


def test_only_questions_with_values_are_worked_out() -> None:
    assert has_values(QUESTION) and has_values("Pay for 1,500.50 euros?")
    assert not has_values("What does CALC01 do in 1000-MAIN?")
