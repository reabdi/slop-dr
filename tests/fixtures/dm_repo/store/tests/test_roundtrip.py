from hypothesis import given, strategies as st

from store.models import Order


@given(st.integers(), st.integers(min_value=0))
def test_save_then_load(i, total):
    order = Order(i, total)
    assert Order.from_row(order.to_row()) == order
