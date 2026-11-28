from __future__ import annotations

import pytest

from framework.contrib.detection import DebouncedFlag


def test_enter_and_exit_exact_thresholds() -> None:
    flag = DebouncedFlag(3, 2)
    assert flag.value is False
    assert flag.update(True, 1) is False
    assert flag.update(True, 2) is False
    assert flag.update(True, 3) is True
    assert flag.value is True
    assert flag.update(False, 4) is True
    assert flag.update(False, 5) is False
    assert flag.value is False


def test_single_evaluation_thresholds() -> None:
    flag = DebouncedFlag(1, 1)
    assert flag.update(True, 1) is True
    assert flag.update(False, 2) is False


def test_opposite_evaluation_resets_each_streak() -> None:
    flag = DebouncedFlag(2, 2)
    assert flag.update(True, 1) is False
    assert flag.update(False, 2) is False
    assert flag.update(True, 3) is False
    assert flag.update(True, 4) is True
    assert flag.update(False, 5) is True
    assert flag.update(True, 6) is True
    assert flag.update(False, 7) is True
    assert flag.update(False, 8) is False


def test_repeated_id_does_not_count_or_reset_streak() -> None:
    flag = DebouncedFlag(2, 2)
    assert flag.update(True, 1) is False
    assert flag.update(False, 1) is False
    assert flag.update(True, 1) is False
    assert flag.update(True, 2) is True
    assert flag.update(False, 3) is True
    assert flag.update(False, 3) is True
    assert flag.update(False, 4) is False


def test_none_inputs_do_not_count_or_change_last_id() -> None:
    flag = DebouncedFlag(2, 2)
    assert flag.update(True, 1) is False
    assert flag.update(None, 2) is False
    assert flag.update(False, None) is False
    assert flag.update(True, 2) is True
    assert flag.update(None, 3) is True
    assert flag.update(False, None) is True
    assert flag.update(False, 3) is True
    assert flag.update(False, 4) is False


def test_reset_restores_initial_value_and_clears_streak_and_id() -> None:
    flag = DebouncedFlag(2, 2, initial=True)
    assert flag.value is True
    assert flag.update(False, 1) is True
    assert flag.update(False, 2) is False
    assert flag.update(True, 3) is False
    flag.reset()
    assert flag.value is True
    assert flag.update(False, 3) is True
    assert flag.update(False, 4) is False


@pytest.mark.parametrize("field", ["enter_evaluations", "exit_evaluations"])
@pytest.mark.parametrize("invalid", [0, -1, True, 1.5, "2", None])
def test_invalid_thresholds(field: str, invalid: object) -> None:
    kwargs = {"enter_evaluations": 2, "exit_evaluations": 2}
    kwargs[field] = invalid
    with pytest.raises(ValueError, match=field):
        DebouncedFlag(**kwargs)


@pytest.mark.parametrize("initial", [0, 1, None, "true"])
def test_initial_must_be_boolean(initial: object) -> None:
    with pytest.raises(ValueError, match="initial"):
        DebouncedFlag(1, 1, initial)


@pytest.mark.parametrize(("value", "evaluation_id"), [(1, 1), ("true", 1), (True, True), (True, 1.5)])
def test_invalid_update_inputs(value: object, evaluation_id: object) -> None:
    flag = DebouncedFlag(1, 1)
    with pytest.raises(ValueError):
        flag.update(value, evaluation_id)
    assert flag.value is False
