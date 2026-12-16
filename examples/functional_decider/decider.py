from __future__ import annotations

from eventsourcing.decider import Decider
from examples.functional_decider.commands import (
    AddProductItem,
    ConfirmShoppingCart,
    RemoveProductItem,
    ShoppingCartCommand,
)
from examples.functional_decider.errors import (
    CartAlreadyConfirmedError,
    CartEmptyError,
    InsufficientQuantityError,
)
from examples.functional_decider.events import (
    ProductItemAdded,
    ProductItemRemoved,
    ShoppingCartConfirmed,
    ShoppingCartEvent,
)
from examples.functional_decider.states import (
    ConfirmedShoppingCart,
    EmptyShoppingCart,
    OpenedShoppingCart,
    ShoppingCart,
)


def initial_state() -> ShoppingCart:
    return EmptyShoppingCart()


def evolve(state: ShoppingCart, event: ShoppingCartEvent) -> ShoppingCart:
    match state, event:
        case EmptyShoppingCart(), ProductItemAdded(
            cart_id=cart_id, product_id=product_id, quantity=quantity
        ):
            return OpenedShoppingCart(
                cart_id=cart_id,
                items={product_id: quantity},
            )

        case OpenedShoppingCart(cart_id=cart_id, items=items), ProductItemAdded(
            product_id=product_id, quantity=quantity
        ):
            updated = dict(items)
            updated[product_id] = updated.get(product_id, 0) + quantity
            return OpenedShoppingCart(cart_id=cart_id, items=updated)

        case OpenedShoppingCart(cart_id=cart_id, items=items), ProductItemRemoved(
            product_id=product_id, quantity=quantity
        ):
            updated = dict(items)
            remaining = updated.get(product_id, 0) - quantity
            if remaining <= 0:
                updated.pop(product_id, None)
            else:
                updated[product_id] = remaining
            return OpenedShoppingCart(cart_id=cart_id, items=updated)

        case OpenedShoppingCart(cart_id=cart_id, items=items), ShoppingCartConfirmed():
            return ConfirmedShoppingCart(cart_id=cart_id, items=dict(items))

        case _:
            return state


def decide(
    command: ShoppingCartCommand, state: ShoppingCart
) -> list[ShoppingCartEvent]:
    match command:
        case AddProductItem(cart_id=cart_id, product_id=product_id, quantity=quantity):
            if isinstance(state, ConfirmedShoppingCart):
                raise CartAlreadyConfirmedError(cart_id)
            if quantity <= 0:
                msg = "Quantity must be positive"
                raise ValueError(msg)
            return [
                ProductItemAdded(
                    cart_id=cart_id,
                    product_id=product_id,
                    quantity=quantity,
                )
            ]

        case RemoveProductItem(
            cart_id=cart_id, product_id=product_id, quantity=quantity
        ):
            if isinstance(state, ConfirmedShoppingCart):
                raise CartAlreadyConfirmedError(cart_id)
            if not isinstance(state, OpenedShoppingCart):
                raise InsufficientQuantityError(product_id)
            if state.items.get(product_id, 0) < quantity:
                raise InsufficientQuantityError(product_id)
            return [
                ProductItemRemoved(
                    cart_id=cart_id,
                    product_id=product_id,
                    quantity=quantity,
                )
            ]

        case ConfirmShoppingCart(cart_id=cart_id):
            if isinstance(state, ConfirmedShoppingCart):
                raise CartAlreadyConfirmedError(cart_id)
            if not isinstance(state, OpenedShoppingCart) or not state.items:
                raise CartEmptyError(cart_id)
            return [ShoppingCartConfirmed(cart_id=cart_id)]


cart_decider = Decider(
    initial_state=initial_state,
    evolve=evolve,
    decide=decide,
)
