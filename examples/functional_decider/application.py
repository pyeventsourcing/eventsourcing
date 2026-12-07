from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast, get_args

from eventsourcing import Selector, Tagged
from eventsourcing.pydantic import DcbApplication
from examples.functional_decider.decider import decide, evolve, initial_state
from examples.functional_decider.events import ShoppingCartEvent

if TYPE_CHECKING:
    from examples.functional_decider.commands import ShoppingCartCommand
    from examples.functional_decider.states import ShoppingCart


class ShoppingCarts(DcbApplication):
    def _boundary(self, cart_id: str) -> Selector:
        return Selector(types=CART_EVENT_TYPES, tags=[cart_id])

    def handle(self, command: ShoppingCartCommand) -> int:
        cb = self._boundary(command.cart_id)
        response = self.events.read(cb)

        state = initial_state()
        for envelope in response:
            assert isinstance(envelope.decision, CART_EVENT_TYPES)
            state = evolve(state, cast(ShoppingCartEvent, envelope.decision))

        new_events = decide(command, state)
        envelopes = [
            Tagged(decision=event, tags=[command.cart_id]) for event in new_events
        ]
        return self.events.append(envelopes, cb=cb, after=response.head)

    def get_cart(self, cart_id: str) -> ShoppingCart:
        state = initial_state()
        for envelope in self.events.read(self._boundary(cart_id)):
            state = evolve(state, cast(ShoppingCartEvent, envelope.decision))
        return state


def get_union_types(alias: Any) -> tuple[type[Any], ...]:
    value = getattr(alias, "__value__", alias)
    return get_args(value) or (value,)


CART_EVENT_TYPES = get_union_types(ShoppingCartEvent)
