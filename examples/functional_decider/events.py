from __future__ import annotations

from eventsourcing.pydantic import Decision


class ProductItemAdded(Decision):
    cart_id: str
    product_id: str
    quantity: int


class ProductItemRemoved(Decision):
    cart_id: str
    product_id: str
    quantity: int


class ShoppingCartConfirmed(Decision):
    cart_id: str


type ShoppingCartEvent = ProductItemAdded | ProductItemRemoved | ShoppingCartConfirmed
