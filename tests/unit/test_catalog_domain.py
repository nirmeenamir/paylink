
from __future__ import annotations

import pytest

from src.biller_catalog.domain.catalog import (
    Biller,
    BillerService,
    FieldProblem,
    ServiceField,
    check_fields,
)
from src.shared.money import Money

pytestmark = pytest.mark.unit

PHONE_PATTERN = r"01[0125]\d{8}"


def service(**overrides) -> BillerService:
    values = {
        "name": "Electricity bill",
        "min_amount": Money("5.00"),
        "max_amount": Money("10000.00"),
    }
    values.update(overrides)
    return BillerService(**values)

def test_biller_accepts_a_valid_code_and_is_active_by_default():
    biller = Biller(code="ELECTROCO", name="ElectroCo", protocol="REST")

    assert biller.is_active is True

def test_a_new_biller_needs_no_code_change():
    """Hard case 8: a biller we have never heard of is just data."""
    biller = Biller(code="NEWCO_2027", name="NewCo", protocol="REST")

    assert biller.code == "NEWCO_2027"

@pytest.mark.parametrize(
    "code",
    ["", "electroco", "Electro Co", "1ELECTRO", "A", "X" * 33, "ELECTRO-CO"],
)
def test_biller_rejects_an_invalid_code(code):
    with pytest.raises(ValueError):
        Biller(code=code, name="Whatever", protocol="REST")

def test_biller_rejects_a_blank_name():
    with pytest.raises(ValueError):
        Biller(code="ELECTROCO", name="   ", protocol="REST")

@pytest.mark.parametrize("amount", ["5.00", "350.00", "10000.00"])
def test_service_accepts_amounts_inside_the_range_including_the_edges(amount):
    assert service().accepts(Money(amount)) is True

@pytest.mark.parametrize("amount", ["0.00", "4.99", "10000.01", "-1.00"])
def test_service_rejects_amounts_outside_the_range(amount):
    assert service().accepts(Money(amount)) is False

def test_service_rejects_a_range_where_min_is_above_max():
    with pytest.raises(ValueError):
        service(min_amount=Money("100.00"), max_amount=Money("50.00"))

def test_service_rejects_a_negative_minimum():
    with pytest.raises(ValueError):
        service(min_amount=Money("-1.00"))

def test_service_rejects_a_zero_maximum():
    with pytest.raises(ValueError):
        service(min_amount=Money("0.00"), max_amount=Money("0.00"))


def test_service_rejects_a_blank_name():
    with pytest.raises(ValueError):
        service(name="")

def test_service_is_payable_when_both_biller_and_service_are_active():
    biller = Biller(code="ELECTROCO", name="ElectroCo", protocol="REST")

    assert service().is_payable(biller) is True

def test_disabled_service_is_not_payable():
    biller = Biller(code="ELECTROCO", name="ElectroCo", protocol="REST")

    assert service(is_active=False).is_payable(biller) is False

def test_service_of_a_disabled_biller_is_not_payable():
    biller = Biller(code="ELECTROCO", name="ElectroCo", protocol="REST", is_active=False)

    assert service().is_payable(biller) is False

def test_service_has_a_bill_inquiry_by_default():
    assert service().has_inquiry is True

def test_top_up_service_has_no_bill_inquiry():
    assert service(name="Mobile top-up", has_inquiry=False).has_inquiry is False

@pytest.mark.parametrize("phone", ["01012345678", "01112345678", "01212345678", "01512345678"])
def test_phone_field_accepts_valid_numbers(phone):
    field = ServiceField("phone_number", "Phone number", validation_pattern=PHONE_PATTERN)

    assert field.validate(phone) is True

@pytest.mark.parametrize(
    "phone",
    [
        "12345",
        "01312345678",
        "0101234567",
        "010123456789",
        "0101234567a",
        "abc01012345678",
        "01012345678abc",
        " 01012345678",
        "",
    ],
)
def test_phone_field_rejects_invalid_numbers(phone):
    field = ServiceField("phone_number", "Phone number", validation_pattern=PHONE_PATTERN)

    assert field.validate(phone) is False

def test_field_without_a_pattern_accepts_any_non_blank_value():
    field = ServiceField("meter_number", "Meter number")
    assert field.validate("10000001") is True
    assert field.validate("") is False
    assert field.validate("   ") is False

def test_field_rejects_an_invalid_pattern_when_it_is_created():
    with pytest.raises(ValueError):
        ServiceField("meter_number", "Meter number", validation_pattern="([0-9")


def test_field_rejects_a_pattern_that_is_too_long():
    with pytest.raises(ValueError):
        ServiceField("meter_number", "Meter number", validation_pattern="a" * 201)


@pytest.mark.parametrize(("name", "label"), [("", "Label"), ("meter", " ")])
def test_field_rejects_a_blank_name_or_label(name, label):
    with pytest.raises(ValueError):
        ServiceField(name, label)

METER = ServiceField("meter_number", "Meter number", validation_pattern=r"\d{8}")
NOTE = ServiceField("note", "Note", is_required=False)

def test_check_fields_returns_nothing_when_everything_is_fine():
    assert check_fields([METER, NOTE], {"meter_number": "10000001", "note": "hi"}) == []


def test_check_fields_flags_a_missing_required_field():
    problems = check_fields([METER], {})

    assert problems == [FieldProblem("meter_number", "MISSING_FIELD")]

def test_check_fields_treats_a_blank_required_value_as_missing():
    problems = check_fields([METER], {"meter_number": "  "})

    assert problems == [FieldProblem("meter_number", "MISSING_FIELD")]

def test_check_fields_flags_an_invalid_value():
    problems = check_fields([METER], {"meter_number": "1234"})

    assert problems == [FieldProblem("meter_number", "INVALID_FIELD")]

def test_check_fields_does_not_require_optional_fields():
    assert check_fields([METER, NOTE], {"meter_number": "10000001"}) == []

def test_check_fields_still_validates_an_optional_field_when_given():
    strict_note = ServiceField("note", "Note", is_required=False, validation_pattern=r"[a-z]+")
    problems = check_fields([strict_note], {"note": "123"})
    assert problems == [FieldProblem("note", "INVALID_FIELD")]

def test_check_fields_reports_every_problem_in_field_order():
    phone = ServiceField("phone_number", "Phone", validation_pattern=PHONE_PATTERN)
    problems = check_fields([METER, phone], {"phone_number": "12345"})
    assert problems == [
        FieldProblem("meter_number", "MISSING_FIELD"),
        FieldProblem("phone_number", "INVALID_FIELD"),
    ]

def test_check_fields_ignores_fields_the_service_does_not_define():
    assert check_fields([METER], {"meter_number": "10000001", "extra": "x"}) == []
