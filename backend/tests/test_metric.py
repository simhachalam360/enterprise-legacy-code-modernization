"""The answer to a question with values is the value that was asked for, and nothing else."""

import json
from collections.abc import Sequence
from typing import Any

import pytest

from app.ai.calculation import VALUE_SCHEMA
from app.ai.context import CodeFile, Context, Line, render
from app.ai.metric import (
    PART_SCHEMA,
    SAME_SCHEMA,
    TARGET_SCHEMA,
    Target,
    TargetError,
    adds_a_calculation,
    find_target,
    limit_not_exceeded,
    part_with_values,
    receivers,
)
from app.ai.provider import Answer, Message
from app.ai.understanding import REPLY_SCHEMA, QuestionAnswer, ask
from app.config import PROJECT_ROOT

SPLIT = "COMPUTE WS-GROSS = 160 * EMP-RATE"
OVERTIME = "(EMP-HOURS - 160) * EMP-RATE * 1.5"
FIRST = ("COMPUTE WS-GROSS = EMP-HOURS * EMP-RATE", "180 * 20")
LONG = ("IF EMP-HOURS > 160", "180 > 160")
SUM = (SPLIT + " + (EMP-HOURS - 160) * EMP-RATE * 1.5", "160 * 20 + (180 - 160) * 20 * 1.5")
CALL = ('CALL "TAXCALC" USING WS-GROSS WS-TAX', "")
TAXED = ("IF LK-GROSS <= 1000", "3800 <= 1000")
TAX = ("COMPUTE LK-TAX ROUNDED = (LK-GROSS - 1000) * 0.20", "(3800 - 1000) * 0.20")
NET = ("COMPUTE PAY-NET = WS-GROSS - WS-TAX", "3800 - 560")


def code(files: dict[str, str]) -> Context:
    lines = []
    for path, text in files.items():
        content = text.splitlines()
        file = CodeFile(path, "0" * 64, content, content)
        lines += [Line(file, number) for number in range(1, len(content) + 1)]
    return render(lines)


def sample(*paths: str) -> Context:
    return code({path: (PROJECT_ROOT / "samples" / path).read_text("utf-8") for path in paths})


PAYROLL = sample(
    "payroll/copybooks/EMPREC.cpy", "payroll/src/PAYROLL.cbl", "payroll/src/TAXCALC.cbl"
)
# Another system, so that nothing depends on the names or the layout of the payroll sample.
ENERGY = code(
    {
        "BILL.cbl": """\
       PROGRAM-ID. BILL.
       01  USED-KWH                PIC 9(5).
       01  BASE-RATE               PIC 9V99.
       01  METER-FEE               PIC 9(3).
       01  BILL-AMOUNT             PIC 9(7)V99.
       01  VAT-AMOUNT              PIC 9(7)V99.
       PROCEDURE DIVISION.
       WORK.
           IF USED-KWH > 500
               COMPUTE BILL-AMOUNT = METER-FEE
                   + 500 * BASE-RATE
                   + (USED-KWH - 500) * BASE-RATE * 2
           ELSE
               COMPUTE BILL-AMOUNT = METER-FEE + USED-KWH * BASE-RATE
           END-IF
           CALL "ADDVAT" USING BILL-AMOUNT VAT-AMOUNT
           GOBACK.""",
        "ADDVAT.cbl": """\
       PROGRAM-ID. ADDVAT.
       01  LK-NET                  PIC 9(7)V99.
       01  LK-VAT                  PIC 9(7)V99.
       PROCEDURE DIVISION USING LK-NET LK-VAT.
       WORK.
           COMPUTE LK-VAT = LK-NET * 0.19
           GOBACK.""",
    }
)


type Turn = tuple[str, str] | str


class ScriptedProvider:
    model = "scripted"
    is_external = False

    def __init__(
        self,
        target: tuple[str, str, str],
        turns: Sequence[Turn] = (),
        choice: int = 0,
        reply: str = "",
        same: bool = True,
        value: tuple[str, bool, int] = ("nothing", False, 0),
    ) -> None:
        self.targets = [target] * 3
        self.turns = list(turns)
        self.choice = choice
        self.reply = reply
        self.same = same
        self.value = value
        self.heard: list[str] = []

    def generate(self, system: str, messages: list[Message], schema: dict[str, Any]) -> Answer:
        self.heard.append(messages[-1].content)
        value: dict[str, Any]
        if schema is TARGET_SCHEMA:
            metric, line, part = self.targets.pop(0)
            value = {"metric": metric, "line": 0, "code": line, "part": part}
        elif schema is PART_SCHEMA:
            value = {"meaning": [], "choice": self.choice}
        elif schema is VALUE_SCHEMA:
            says, known, number = self.value
            value = {"name": "", "says": says, "known": known, "number": number}
        elif schema is SAME_SCHEMA:
            value = {"field": "", "asked": "", "same": self.same}
        elif schema is REPLY_SCHEMA:
            evidence = [{"line": 0, "code": FIRST[0]}]
            value = {"evidence": evidence, "found": bool(self.reply), "answer": self.reply}
        else:
            turn = self.turns.pop(0)
            line, expression = ("", "") if isinstance(turn, str) else turn
            done = isinstance(turn, str)
            value = {"line": 0, "code": line, "expression": expression, "done": done}
            value["answer"] = turn if done else ""
        return Answer(json.dumps(value), 1, 1)


def cited(answer: QuestionAnswer) -> list[tuple[str, int]]:
    return [(c["path"].rsplit("/", 1)[-1], c["line"]) for c in answer.citations]


def target_of(context: Context, question: str, *target: str, choice: int = 0) -> Target:
    metric, line, part = target
    found = find_target(ScriptedProvider((metric, line, part), choice=choice), context, question)
    assert found is not None
    return found


def files(context: Context) -> list[str]:
    return list(dict.fromkeys(line.file.path.rsplit("/", 1)[-1] for line in context.lines))


# --- The reported question ---


def test_overtime_pay_is_not_the_gross_pay_or_the_tax() -> None:
    provider = ScriptedProvider(
        ("overtime pay", SPLIT, OVERTIME), [FIRST, LONG, SUM, CALL, TAXED, TAX]
    )
    question = "What is the overtime pay for 180 hours at a rate of 20?"
    answer = ask(provider, PAYROLL, question)
    assert (answer.text or "").startswith("The overtime pay is 600. Steps: 180 > 160 is true; ")
    # Neither the tax nor the total that was replaced later proves the overtime pay.
    assert cited(answer) == [("PAYROLL.cbl", 37), ("PAYROLL.cbl", 38)]
    assert "TAXCALC.cbl" not in provider.heard[1]
    assert provider.turns == [CALL, TAXED, TAX]  # it stops as soon as the value is known


def test_the_tax_cannot_be_given_as_the_overtime_pay() -> None:
    wrong = ScriptedProvider(
        ("overtime pay", SPLIT, OVERTIME),
        [FIRST, LONG, TAXED, TAX, *["The overtime pay is 560."] * 2],
    )
    answer = ask(wrong, PAYROLL, "What is the overtime pay for 180 hours at a rate of 20?")
    assert (answer.status, answer.text) == ("unproven", None)


@pytest.mark.parametrize("hours", ["0", "150", "160"])
def test_an_amount_above_a_limit_is_zero_up_to_the_limit(hours: str) -> None:
    provider = ScriptedProvider(("overtime pay", SPLIT, OVERTIME), [(LONG[0], f"{hours} > 160")])
    answer = ask(provider, PAYROLL, f"What is the overtime pay for {hours} hours at a rate of 20?")
    assert (answer.text or "").startswith("The overtime pay is 0, because the limit of 160 is not")
    assert cited(answer) == [("PAYROLL.cbl", 37)]


def test_the_other_part_is_the_whole_amount_up_to_the_limit() -> None:
    turns: list[Turn] = [(LONG[0], "150 > 160"), (FIRST[0], "150 * 20"), "The regular pay is 3000."]
    provider = ScriptedProvider(("regular pay", SPLIT, "160 * EMP-RATE"), turns)
    answer = ask(provider, PAYROLL, "What is the regular pay for 150 hours at a rate of 20?")
    assert (answer.text or "").startswith("The regular pay is 3000.")
    assert cited(answer) == [("PAYROLL.cbl", 35), ("PAYROLL.cbl", 37)]


def test_no_number_when_a_skipped_part_is_not_known() -> None:
    formula = "COMPUTE BILL-AMOUNT = METER-FEE"
    provider = ScriptedProvider(
        ("base charge", formula, "500 * BASE-RATE"), [("IF USED-KWH > 500", "300 > 500")]
    )
    answer = ask(provider, ENERGY, "What is the base charge for 300 kWh at a rate of 1?")
    assert (answer.text or "").startswith("For these values, the code does not run the line")


@pytest.mark.parametrize(
    ("part", "condition", "expression", "limit"),
    [
        ("(AA - 10) * BB", "IF AA > 10", "10 > 10", "10"),
        ("BB * (AA - 10)", "IF AA NOT > 10", "5 <= 10", "10"),
        ("AA - MAX-A", "IF MAX-A < AA THEN", "10 < 7", "10"),
        ("(AA - 10) * BB", "IF AA > 10", "11 > 10", None),
        ("(AA - 10) * BB", "IF AA > 20", "15 > 20", None),
        ("(AA - 10) * BB + CC", "IF AA > 10", "5 > 10", None),
        ("BB / (AA - 10)", "IF AA > 10", "5 > 10", None),
        ("(AA - 10) * BB", "IF AA > 10 AND BB > 3", "5 > 10 and 4 > 3", None),
        ("10 * BB", "IF AA > 10", "5 > 10", None),
    ],
)
def test_when_an_amount_is_above_a_limit(
    part: str, condition: str, expression: str, limit: str | None
) -> None:
    assert limit_not_exceeded(part, condition, expression) == limit


# --- Other values of the same programs ---


def test_a_value_with_an_unclear_name_is_looked_up_in_the_sum() -> None:
    provider = ScriptedProvider(("regular pay", FIRST[0], ""), [LONG, SUM], choice=1)
    answer = ask(provider, PAYROLL, "What is the regular pay for 180 hours at a rate of 20?")
    assert (answer.text or "").startswith("The regular pay is 3200.")
    assert "IF EMP-HOURS > 160" in provider.heard[1] and "1: 160 * EMP-RATE" in provider.heard[1]
    with pytest.raises(TargetError):
        target_of(PAYROLL, "The regular pay for 180?", "regular pay", FIRST[0], "", choice=9)


def test_gross_pay_leaves_the_tax_program_out() -> None:
    turns: list[Turn] = [FIRST, "The gross pay is 3600.", LONG, SUM, CALL, "The gross pay is 3800."]
    provider = ScriptedProvider(("gross pay", FIRST[0], ""), turns, choice=3)
    answer = ask(provider, PAYROLL, "What is the gross pay for 180 hours at a rate of 20?")
    assert (answer.text or "").startswith("The gross pay is 3800.")
    assert {path for path, _ in cited(answer)} == {"PAYROLL.cbl"}
    assert "TAXCALC does not matter here" in provider.heard[-1]


def test_net_pay_includes_the_tax_because_the_code_needs_it() -> None:
    turns: list[Turn] = [
        FIRST,
        LONG,
        SUM,
        CALL,
        TAXED,
        TAX,
        "The net pay is 560.",
        NET,
        "The net pay is 3240.",
    ]
    provider = ScriptedProvider(("net pay", NET[0], ""), turns)
    answer = ask(provider, PAYROLL, "What is the net pay for 180 hours at a rate of 20?")
    assert (answer.text or "").startswith("The net pay is 3240.")
    assert "The called program is finished. Go on with line 43" in provider.heard[-3]
    assert "The question asks for the net pay" in provider.heard[-2]
    assert ("TAXCALC.cbl", 13) in cited(answer)


def test_the_tax_uses_the_finished_gross_pay() -> None:
    skipped = (TAXED[0], "180 * 20 <= 1000")
    turns: list[Turn] = [skipped, FIRST, CALL, LONG, SUM, CALL, TAXED, TAX, "The tax is 560."]
    provider = ScriptedProvider(("tax", TAX[0], ""), turns)
    answer = ask(provider, PAYROLL, "What is the tax for 180 hours at a rate of 20?")
    assert (answer.text or "").startswith("The tax is 560.")
    assert "Use one number for each name" in provider.heard[2]
    assert "Not finished" in provider.heard[4]  # the overtime was not added yet


def test_a_needed_call_after_a_false_condition_is_not_missed() -> None:
    free: list[Turn] = [("IF LK-GROSS <= 1000", "800 <= 1000"), ("MOVE 0 TO LK-TAX", "0")]
    turns: list[Turn] = [(FIRST[0], "40 * 20"), (LONG[0], "40 > 160"), free[0], CALL]
    provider = ScriptedProvider(("tax", TAX[0], ""), [*turns, *free, "The tax is 0."])
    answer = ask(provider, PAYROLL, "What is the tax for 40 hours at a rate of 20?")
    assert (answer.text or "").startswith("The tax is 0. Steps:")
    assert 'CALL "TAXCALC"' in provider.heard[3] and "Not finished" in provider.heard[4]
    assert ("TAXCALC.cbl", 11) in cited(answer)


def test_single_mistakes_do_not_add_up() -> None:
    slip = ("NOT IN THE SOURCE", "1")
    turns: list[Turn] = [slip, FIRST, slip, slip, LONG, slip, SUM, slip, "The gross pay is 3800."]
    provider = ScriptedProvider(("gross pay", FIRST[0], ""), turns, choice=3)
    question = "What is the gross pay for 180 hours at a rate of 20?"
    assert (ask(provider, PAYROLL, question).text or "").startswith("The gross pay is 3800.")


# --- Another system ---


@pytest.mark.parametrize(
    ("metric", "part", "result"),
    [
        ("peak charge", "(USED-KWH - 500) * BASE-RATE * 2", "400"),
        ("base charge", "500 * BASE-RATE", "500"),
        ("meter fee", "METER-FEE", "30"),
        ("extra usage", "(USED-KWH - 500)", "200"),
    ],
)
def test_any_part_of_any_formula(metric: str, part: str, result: str) -> None:
    formula = "COMPUTE BILL-AMOUNT = METER-FEE + 500 * BASE-RATE + (USED-KWH - 500) * BASE-RATE * 2"
    turns = [("IF USED-KWH > 500", "700 > 500"), (formula, "30 + 500 * 1 + (700 - 500) * 1 * 2")]
    provider = ScriptedProvider((metric, "COMPUTE BILL-AMOUNT = METER-FEE", part), turns)
    answer = ask(
        provider, ENERGY, f"What is the {metric} for 700 kWh, a rate of 1 and a fee of 30?"
    )
    assert (answer.text or "").startswith(f"The {metric} is {result}.")
    assert {path for path, _ in cited(answer)} == {"BILL.cbl"}


# --- Insurance claims ---

CLAIMS = sample("claims/copybooks/CLMREC.cpy", "claims/src/CLMMAIN.cbl", "claims/src/CLMPAY.cbl")
IN_TIME = [
    ("insurance payout", "the insurance payout for fire damage of 1000 when the claim is on time"),
    ("payout amount", "the payout amount for a fire damage claim of 1000 with no late submission"),
]
FIRE: list[Turn] = [("WHEN CLM-FIRE", "TRUE"), ("MOVE CLM-DAMAGE TO LS-PAYOUT", "1000")]
RISK = "IF LS-PAYOUT > OWN-RISK"
MINUS = "SUBTRACT OWN-RISK FROM LS-PAYOUT"


@pytest.mark.parametrize(("metric", "words"), IN_TIME)
def test_a_payout_proves_that_the_claim_is_in_time(metric: str, words: str) -> None:
    turns: list[Turn] = [*FIRE, (RISK, "1000 > 250"), ("IF CLM-DAYS-LATE > 30", "0 > 30")]
    turns += [(RISK, "1000 > 250"), (MINUS, "1000 - 250"), "The payout is 750."]
    provider = ScriptedProvider((metric, "MOVE CLM-DAMAGE TO LS-PAYOUT", ""), turns)
    answer = ask(provider, CLAIMS, f"What is {words}?")
    assert (answer.text or "").startswith("The payout is 750.")
    assert ("CLMPAY.cbl", 21) in cited(answer) and ("CLMPAY.cbl", 25) in cited(answer)
    assert "CLMMAIN.cbl" not in {path for path, _ in cited(answer)}


def test_a_condition_that_changes_the_value_cannot_be_passed_over() -> None:
    late: list[Turn] = [
        ("IF CLM-DAYS-LATE > 30", "40 > 30"),
        ("DIVIDE 2 INTO LS-PAYOUT", "1000 / 2"),
    ]
    turns: list[Turn] = [*FIRE, (RISK, "1000 > 250"), *late, (RISK, "500 > 250")]
    turns += [(MINUS, "500 - 250"), "The payout is 250."]
    provider = ScriptedProvider(("payout", "MOVE CLM-DAMAGE TO LS-PAYOUT", ""), turns)
    answer = ask(provider, CLAIMS, "What is the payout for fire damage of 1000, 40 days late?")
    assert (answer.text or "").startswith("The payout is 250.")


@pytest.mark.parametrize(("metric", "words"), IN_TIME)
def test_another_field_is_not_given_when_the_project_has_no_such_value(
    metric: str, words: str
) -> None:
    turns: list[Turn] = [TAXED, "The payout is 1000."]
    # Its plain answer would be a guess, so it is not asked for.
    provider = ScriptedProvider((metric, TAX[0], ""), turns, same=False, reply="0.")
    assert ask(provider, PAYROLL, f"What is {words}?").status == "not_found"
    assert provider.turns == turns  # nothing was calculated
    assert any("Field LK-TAX" in text and metric in text for text in provider.heard)


@pytest.mark.parametrize("wrong", ["TRUE", "30 > 30"])
@pytest.mark.parametrize(
    ("value", "hint"),
    [
        (("reported in time", True, 0), "So CLM-DAYS-LATE is 0."),
        (("nothing", False, 0), None),
        (("30 days late", True, 30), None),  # the limit in the code; the question has no 30
    ],
)
def test_a_comparison_needs_the_number_of_the_question(
    wrong: str, value: tuple[str, bool, int], hint: str | None
) -> None:
    late = "IF CLM-DAYS-LATE > 30"
    turns: list[Turn] = [*FIRE, (late, wrong), (late, "0 > 30"), (RISK, "1000 > 250")]
    turns += [(MINUS, "1000 - 250"), "The payout is 750."]
    target = ("payout", "MOVE CLM-DAMAGE TO LS-PAYOUT", "1000")  # a MOVE has no parts
    provider = ScriptedProvider(target, turns, value=value)
    answer = ask(provider, CLAIMS, "What is the payout for fire damage of 1000 in time?")
    assert "0 > 30 is false" in (answer.text or "")
    said = [text for text in provider.heard if "So CLM-DAYS-LATE is" in text]
    assert (hint in said[0]) if hint else not said


def test_code_that_the_ai_made_up_means_not_found() -> None:
    made_up = ("order amount", "COMPUTE ORDER-AMOUNT = UNIT-PRICE * QUANTITY", "")
    answer = ask(ScriptedProvider(made_up), PAYROLL, "What is the order amount for 200 pieces?")
    assert answer.status == "not_found"


# --- Which programs take part ---


def test_the_program_and_its_dependencies_stay_apart() -> None:
    overtime = target_of(PAYROLL, "Overtime pay for 180?", "overtime pay", SPLIT, OVERTIME)
    assert files(overtime.context) == ["PAYROLL.cbl", "EMPREC.cpy"]
    net = target_of(PAYROLL, "Net pay for 180?", "net pay", NET[0], "")
    assert files(net.context) == ["PAYROLL.cbl", "EMPREC.cpy", "TAXCALC.cbl"]
    main, connected = net.context.text.split("Programs connected to it:")
    assert "PAYROLL.cbl" in main and "TAXCALC" not in main.split("CALL")[0]
    assert "TAXCALC.cbl" in connected
    vat = target_of(ENERGY, "VAT for 700 kWh?", "VAT", "COMPUTE LK-VAT = LK-NET * 0.19", "")
    assert files(vat.context) == ["ADDVAT.cbl", "BILL.cbl"]


def test_a_caller_takes_part_only_when_its_values_are_given() -> None:
    def programs(question: str) -> list[str]:
        return files(target_of(PAYROLL, question, "tax", TAX[0], "").context)

    assert programs("What is the tax when the gross pay is 7000?") == ["TAXCALC.cbl"]
    assert "PAYROLL.cbl" in programs("What is the tax for 180 hours at a rate of 20?")
    assert "PAYROLL.cbl" in programs("What is the tax on the gross pay for 180 hours?")
    assert "PAYROLL.cbl" in programs("What is the tax for 180?")  # not sure, so it stays


def test_a_called_program_that_can_change_the_value_takes_part() -> None:
    orders = sample("orders/src/DISCOUNT.cbl", "orders/src/ORDPRICE.cbl")
    line = "COMPUTE LK-AMOUNT = LK-QUANTITY * WS-PRICE"
    amount = target_of(orders, "Amount for 200 pieces?", "amount", line, "")
    assert files(amount.context) == ["ORDPRICE.cbl", "DISCOUNT.cbl"]
    changed = next(
        index
        for index, item in enumerate(amount.context.lines)
        if "LK-AMOUNT * 0.95" in item.original
    )
    assert amount.sets_it(changed)


def test_a_needed_program_cannot_be_left_out() -> None:
    shop = code(
        {
            "SHOP.cbl": """\
       PROGRAM-ID. SHOP.
       01  WS-PIECES               PIC 9(5).
       01  WS-PRICE                PIC 9(5).
       01  WS-AMOUNT               PIC 9(7)V99.
       PROCEDURE DIVISION.
       WORK.
           COMPUTE WS-AMOUNT = WS-PIECES * WS-PRICE
           IF WS-PIECES > 100
               CALL "REBATE" USING WS-AMOUNT
           END-IF
           GOBACK.""",
            "REBATE.cbl": """\
       PROGRAM-ID. REBATE.
       01  LK-SUM                  PIC 9(7)V99.
       PROCEDURE DIVISION USING LK-SUM.
       WORK.
           COMPUTE LK-SUM = LK-SUM * 0.95
           GOBACK.""",
        }
    )
    amount = "COMPUTE WS-AMOUNT = WS-PIECES * WS-PRICE"
    early = "The amount is 2000."
    start: list[Turn] = [(amount, "200 * 10"), ("IF WS-PIECES > 100", "200 > 100"), early]
    call = ('CALL "REBATE" USING WS-AMOUNT', "")
    rebate = ("COMPUTE LK-SUM = LK-SUM * 0.95", "2000 * 0.95")
    question = "What is the amount for 200 pieces with a price of 10?"
    provider = ScriptedProvider(
        ("amount", amount, ""), [*start, call, early, rebate, early, "The amount is 1900."]
    )
    answer = ask(provider, shop, question)
    assert (answer.text or "").startswith("The amount is 1900.")
    assert "Not finished" in provider.heard[4] and "REBATE" in provider.heard[4]
    assert "Not finished" in provider.heard[6] and "0.95" in provider.heard[6]
    stubborn = ScriptedProvider(("amount", amount, ""), [*start, call, *[early] * 4])
    assert ask(stubborn, shop, question).status == "unproven"


def test_no_answer_when_programs_call_each_other() -> None:
    orders = sample("orders/src/DISCOUNT.cbl", "orders/src/ORDPRICE.cbl")
    amount = "COMPUTE LK-AMOUNT = LK-QUANTITY * WS-PRICE"
    turns: list[Turn] = [(amount, "200 * 10"), ("IF LK-QUANTITY > 100", "200 > 100")]
    turns += [('CALL "DISCOUNT" USING LK-ITEM LK-AMOUNT', ""), "The amount is 2000."]
    provider = ScriptedProvider(("amount", amount, ""), turns)
    question = "What is the amount for 200 pieces of an item with a price of 10?"
    assert ask(provider, orders, question).status == "unproven"
    assert provider.turns == ["The amount is 2000."]


# --- Checks of the text ---


def test_a_value_must_stand_in_the_source() -> None:
    for line, part in ((SPLIT, "EMP-RATE * 2"), (LONG[0], "")):
        with pytest.raises(TargetError):
            target_of(PAYROLL, "Bonus for 5?", "bonus", line, part)
    provider = ScriptedProvider(("", "", ""))
    assert find_target(provider, PAYROLL, "Bonus for 5?") is None
    assert ask(provider, PAYROLL, "Bonus for 5?").status == "not_found"


def test_without_a_calculation_the_ai_cannot_add_its_own_number() -> None:
    question = "What does the code say about 180 hours?"
    own = ScriptedProvider(("", "", ""), reply="The bonus is 45.")
    assert ask(own, PAYROLL, question).status == "unproven"
    copied = ScriptedProvider(("", "", ""), reply="180 hours are more than 160.")
    assert ask(copied, PAYROLL, question).status == "answered"


def test_a_condition_is_not_a_part() -> None:
    claims = sample("claims/src/CLMPAY.cbl")
    line = "COMPUTE LS-PAYOUT = CLM-DAMAGE * 0.80"
    assert target_of(claims, "Payout for 5?", "payout", line, "WHEN CLM-WATER").part == ""


def test_a_part_without_a_name_is_not_called_the_total() -> None:
    target = target_of(PAYROLL, "Pay above 160 for 180?", "surplus", SPLIT, OVERTIME)
    assert target.metric == "requested part of WS-GROSS"


def test_a_part_must_have_a_value_of_its_own() -> None:
    def rejected(formula: str, part: str) -> bool:
        context = code({"A.cbl": f"           COMPUTE TOTAL-A = {formula}."})
        try:
            target_of(context, "Part for 1?", "part", f"COMPUTE TOTAL-A = {formula}", part)
        except TargetError:
            return True
        return False

    assert rejected("AA * BB + CC", "BB + CC")
    assert rejected("AA - BB + CC", "BB + CC")
    assert rejected("AA / BB * CC", "BB * CC")
    assert rejected("AA * (BB + CC)", "BB + CC)")
    assert not rejected("AA * (BB + CC)", "BB + CC")
    assert not rejected("AA + BB * CC", "BB * CC")


def test_the_numbers_must_follow_the_formula() -> None:
    target = target_of(PAYROLL, "Overtime pay for 180?", "overtime pay", SPLIT, OVERTIME)
    assert part_with_values(target, SUM[1]) == "( 180 - 160 ) * 20 * 1.5"
    assert part_with_values(target, "3200 + 600") is None
    assert part_with_values(target, "160 * 20 + (180 - 150) * 20 * 1.5") is None
    assert part_with_values(target, "160 * 20 + (180 - 160) * 25 * 1.5") is None


def test_fields_that_a_statement_sets() -> None:
    assert receivers("COMPUTE WS-A ROUNDED = WS-B * 2") == ["WS-A"]
    assert receivers("MOVE WS-B TO WS-A WS-C") == ["WS-A", "WS-C"]
    assert receivers("DIVIDE WS-B BY 2 GIVING WS-A") == ["WS-A"]
    assert receivers("SUBTRACT 5 FROM WS-A") == ["WS-A"]
    assert receivers("IF WS-A > 5") == []


def test_a_name_stands_for_one_number() -> None:
    assert adds_a_calculation("IF LK-GROSS <= 1000", "180 * 20 <= 1000")
    assert not adds_a_calculation("IF WS-A > -5", "3 > -5")
    assert not adds_a_calculation("MOVE WS-A TO WS-B", "2 * 5")
