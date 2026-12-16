"""A first property test: any valid order survives a dump and a load unchanged. Hypothesis generates the orders, and
a failure prints the smallest one it found ("Falsifying example").

Replace store.codec, dump_order, load_order and the strategy with the repo's own model and its rules: the strategy
draws only values the schema allows (the same bounds, the same nullability), so a failure is a real bug. Keep the
round trip. For a Django model saved to the test database, hypothesis.extra.django gives TestCase and from_model.
"""
import unittest

from hypothesis import given
from hypothesis import strategies as st

from store.codec import dump_order, load_order

orders = st.fixed_dictionaries({
    "id": st.integers(min_value=1, max_value=2**31 - 1),
    "email": st.emails(),
    "quantity": st.integers(min_value=1, max_value=10_000),
    "note": st.none() | st.text(max_size=200),
})


class OrderRoundTrip(unittest.TestCase):
    @given(orders)
    def test_dump_then_load_gives_the_same_order(self, order):
        self.assertEqual(load_order(dump_order(order)), order)


if __name__ == "__main__":
    unittest.main()
