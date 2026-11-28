from __future__ import annotations


class DebouncedFlag:
    """Debounce a flag using distinct, consecutive detector evaluations."""

    def __init__(
        self,
        enter_evaluations: int,
        exit_evaluations: int,
        initial: bool = False,
    ) -> None:
        for name, count in (("enter_evaluations", enter_evaluations), ("exit_evaluations", exit_evaluations)):
            if not isinstance(count, int) or isinstance(count, bool) or count < 1:
                raise ValueError(f"{name} must be an integer of at least 1")
        if not isinstance(initial, bool):
            raise ValueError("initial must be a bool")
        self._enter_evaluations = enter_evaluations
        self._exit_evaluations = exit_evaluations
        self._initial = initial
        self.reset()

    @property
    def value(self) -> bool:
        return self._value

    def reset(self) -> None:
        self._value = self._initial
        self._last_evaluation_id: int | None = None
        self._streak = 0

    def update(self, value: bool | None, evaluation_id: int | None) -> bool:
        if value is None or evaluation_id is None:
            return self._value
        if not isinstance(value, bool):
            raise ValueError("value must be a bool or None")
        if not isinstance(evaluation_id, int) or isinstance(evaluation_id, bool):
            raise ValueError("evaluation_id must be an integer or None")
        if evaluation_id == self._last_evaluation_id:
            return self._value

        self._last_evaluation_id = evaluation_id
        if value == self._value:
            self._streak = 0
        else:
            self._streak += 1
            threshold = self._exit_evaluations if self._value else self._enter_evaluations
            if self._streak >= threshold:
                self._value = value
                self._streak = 0
        return self._value
