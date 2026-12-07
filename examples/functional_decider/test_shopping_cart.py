from __future__ import annotations

from typing import TYPE_CHECKING, override
from unittest import TestCase

from umadb.testing import umadb_server_url

from eventsourcing import set_metadata
from eventsourcing.testing.decider import DeciderSpecification
from examples.functional_decider.application import ShoppingCarts
from examples.functional_decider.commands import (
    AddProductItem,
    ConfirmShoppingCart,
    RemoveProductItem,
)
from examples.functional_decider.decider import (
    decide,
    evolve,
    initial_state,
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
)
from examples.functional_decider.states import ConfirmedShoppingCart, OpenedShoppingCart

if TYPE_CHECKING:
    from collections.abc import Mapping


class TestShoppingCartDecider(TestCase):
    @override
    def setUp(self) -> None:
        self.spec = DeciderSpecification(
            decide=decide,
            evolve=evolve,
            initial_state=initial_state,
        )

    def test_add_item_to_empty_cart(self) -> None:
        self.spec.given().when(
            AddProductItem(cart_id="cart-1", product_id="shoes", quantity=2)
        ).then(ProductItemAdded(cart_id="cart-1", product_id="shoes", quantity=2))

    def test_remove_item_from_opened_cart(self) -> None:
        self.spec.given(
            ProductItemAdded(cart_id="cart-1", product_id="shoes", quantity=2)
        ).when(
            RemoveProductItem(cart_id="cart-1", product_id="shoes", quantity=1)
        ).then(
            ProductItemRemoved(cart_id="cart-1", product_id="shoes", quantity=1)
        )

    def test_cannot_remove_more_than_present(self) -> None:
        self.spec.given(
            ProductItemAdded(cart_id="cart-1", product_id="shoes", quantity=1)
        ).when(
            RemoveProductItem(cart_id="cart-1", product_id="shoes", quantity=2)
        ).then_raises(
            InsufficientQuantityError
        )

    def test_cannot_confirm_empty_cart(self) -> None:
        self.spec.given().when(ConfirmShoppingCart(cart_id="cart-1")).then_raises(
            CartEmptyError
        )

    def test_cannot_add_item_after_confirmation(self) -> None:
        self.spec.given(
            ProductItemAdded(cart_id="cart-1", product_id="shoes", quantity=1),
            ShoppingCartConfirmed(cart_id="cart-1"),
        ).when(
            AddProductItem(cart_id="cart-1", product_id="hat", quantity=1)
        ).then_raises(
            CartAlreadyConfirmedError
        )


class TestShoppingCartsApplication(TestCase):
    def test_shopping_cart_lifecycle(
        self, env: Mapping[str, str] | None = None
    ) -> None:
        with ShoppingCarts(env=env) as app:
            with set_metadata({"user_id": "user-42"}):
                app.handle(
                    AddProductItem(cart_id="cart-1", product_id="shoes", quantity=2)
                )
                app.handle(
                    RemoveProductItem(cart_id="cart-1", product_id="shoes", quantity=1)
                )

            opened = app.get_cart("cart-1")
            self.assertEqual(
                opened,
                OpenedShoppingCart(cart_id="cart-1", items={"shoes": 1}),
            )

            with set_metadata({"user_id": "user-42"}):
                app.handle(ConfirmShoppingCart(cart_id="cart-1"))

            confirmed = app.get_cart("cart-1")
            self.assertEqual(
                confirmed,
                ConfirmedShoppingCart(cart_id="cart-1", items={"shoes": 1}),
            )

            with self.assertRaises(CartAlreadyConfirmedError):
                app.handle(
                    AddProductItem(cart_id="cart-1", product_id="hat", quantity=1)
                )

            for envelope in app.events.read():
                self.assertIn("user_id", envelope.metadata)
                self.assertEqual("user-42", envelope.metadata["user_id"])

    def test_shopping_cart_lifecycle_with_umadb(self) -> None:
        with umadb_server_url() as url:
            self.test_shopping_cart_lifecycle(
                env={
                    "PERSISTENCE_MODULE": "eventsourcing_umadb",
                    "UMADB_URL": url,
                }
            )
