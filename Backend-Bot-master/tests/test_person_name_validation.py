import pytest
from pydantic import ValidationError

from app.schemas.user import UserSchemaUpdateMe, UserSchemaValidated
from app.schemas.driver_profile import DriverProfileUpdateMe, DriverProfileValidated


@pytest.mark.parametrize("schema", [UserSchemaUpdateMe, DriverProfileUpdateMe, UserSchemaValidated, DriverProfileValidated])
@pytest.mark.parametrize("payload", [
    {"last_name": "Максутова"},
    {"first_name": "Анна"},
    {"first_name": "Анна", "last_name": None},
    {"first_name": "Анна", "last_name": "Максутова", "middle_name": ""},
    {"first_name": "Анна Мария", "last_name": "Максутова-Петрова"},
    {"first_name": "Ёлка", "last_name": "Я" * 100},
])
def test_names_can_be_registered_or_updated_independently(schema, payload):
    result = schema.model_validate(payload)
    for field, value in payload.items():
        assert getattr(result, field) == value
    if "first_name" not in payload:
        assert "first_name" not in result.model_dump(exclude_unset=True)


@pytest.mark.parametrize("schema", [UserSchemaUpdateMe, DriverProfileUpdateMe])
@pytest.mark.parametrize("name", ["А", "Я" * 101, "Максутова1", "Максутова!", "😀"])
def test_invalid_names_are_still_rejected(schema, name):
    with pytest.raises(ValidationError):
        schema(last_name=name)


def test_driver_can_register_with_zero_years_experience():
    assert DriverProfileUpdateMe(experience_years=0).experience_years == 0
