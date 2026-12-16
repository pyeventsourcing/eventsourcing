from __future__ import annotations

from typing import TYPE_CHECKING

from eventsourcing import Selector
from eventsourcing.decider import expand_types
from eventsourcing.pydantic import DcbApplication
from examples.functional_decider.decider import cart_decider
from examples.functional_decider.events import ShoppingCartEvent

if TYPE_CHECKING:

    from examples.functional_decider.commands import ShoppingCartCommand
    from examples.functional_decider.states import ShoppingCart


class ShoppingCarts(DcbApplication):
    def _boundary(self, cart_id: str) -> Selector:
        return Selector(types=expand_types(ShoppingCartEvent), tags=[cart_id])

    def handle(
        self,
        command: ShoppingCartCommand,
        expected_position: int | None = None,
    ) -> int | None:
        result = self.decide(
            cart_decider,
            command,
            cb=self._boundary(command.cart_id),
            tags=[command.cart_id],
            expected_position=expected_position,
        )
        return result.position

    def get_cart(self, cart_id: str) -> ShoppingCart:
        return self.repository.project(
            self._boundary(cart_id),
            initial_state=cart_decider.initial_state,
            evolve=cart_decider.evolve,
        ).state
