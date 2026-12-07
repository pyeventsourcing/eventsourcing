from __future__ import annotations


class ShoppingCartError(Exception):
    pass


class CartAlreadyConfirmedError(ShoppingCartError):
    pass


class CartEmptyError(ShoppingCartError):
    pass


class InsufficientQuantityError(ShoppingCartError):
    pass
