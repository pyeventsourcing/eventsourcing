from __future__ import annotations

from eventsourcing.pydantic import Immutable


class EmptyShoppingCart(Immutable):
    pass


class OpenedShoppingCart(Immutable):
    cart_id: str
    items: dict[str, int]


class ConfirmedShoppingCart(Immutable):
    cart_id: str
    items: dict[str, int]


type ShoppingCart = (EmptyShoppingCart | OpenedShoppingCart | ConfirmedShoppingCart)
