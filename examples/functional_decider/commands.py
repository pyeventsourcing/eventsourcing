from __future__ import annotations

from eventsourcing.pydantic import Immutable


class AddProductItem(Immutable):
    cart_id: str
    product_id: str
    quantity: int


class RemoveProductItem(Immutable):
    cart_id: str
    product_id: str
    quantity: int


class ConfirmShoppingCart(Immutable):
    cart_id: str


type ShoppingCartCommand = AddProductItem | RemoveProductItem | ConfirmShoppingCart
