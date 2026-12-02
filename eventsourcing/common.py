from __future__ import annotations

from typing import Any, ClassVar

from eventsourcing.utils import resolve_multi_generic_target


class WorksWithDecisions[TDecision]:
    works_with_decision_type: ClassVar[type[Any] | None] = None

    def __init_subclass__(cls, **kwargs: Any) -> None:
        """
        Initialises subclass by identifying which decision class it works with.
        """
        super().__init_subclass__(**kwargs)

        # Find the type arg for TDecision.
        if "works_with_decision_type" not in cls.__dict__:
            type_args = resolve_multi_generic_target(cls, WorksWithDecisions)
            assert len(type_args) == 1, type_args
            resolved_decision_type = type_args[0]
            cls.works_with_decision_type = resolved_decision_type

    @classmethod
    def check_decision_type(cls, decision_cls: Any) -> None:
        if cls.works_with_decision_type is None:
            msg = f"{cls} has no decision type argument"
            raise TypeError(msg)
        requirement = getattr(decision_cls, "works_with_decision_type", decision_cls)
        if requirement is None:
            msg = f"{decision_cls} has no decision type argument"
            raise TypeError(msg)

        if not issubclass(requirement, cls.works_with_decision_type):
            msg = f"{requirement} mismatches {cls.works_with_decision_type}"
            raise TypeError(msg)
