import pytest

from matching_engine.engine.codec import (
    CommandDecodeError,
    decode_command,
    encode_command,
    encode_event,
)
from matching_engine.engine.messages import (
    CancelOrder,
    NewOrder,
    OrderAccepted,
    OrderCancelled,
    OrderExpired,
    OrderRejected,
    TradeExecuted,
)
from matching_engine.order_book.order import OrderType, Side, TimeInForce
from matching_engine.order_book.trade import Trade


def new_order_payload(**overrides):
    payload = {
        "type": "new_order",
        "instrument": "PETR4",
        "order_id": "buy1",
        "client_order_id": "c-buy1",
        "side": "buy",
        "order_type": "limit",
        "quantity": 100,
        "price": 3250,
        "time_in_force": "ioc",
    }
    payload.update(overrides)
    return payload


def test_decode_new_order():
    assert decode_command(new_order_payload()) == NewOrder(
        instrument="PETR4",
        order_id="buy1",
        client_order_id="c-buy1",
        side=Side.BUY,
        order_type=OrderType.LIMIT,
        quantity=100,
        price=3250,
        time_in_force=TimeInForce.IOC,
    )


def test_decode_new_order_defaults_to_gtc_and_no_price():
    payload = new_order_payload(order_type="market")
    del payload["price"]
    del payload["time_in_force"]

    command = decode_command(payload)

    assert command.price is None
    assert command.time_in_force is TimeInForce.GTC


def test_decode_cancel_order():
    payload = {"type": "cancel_order", "instrument": "PETR4", "order_id": "buy1"}

    assert decode_command(payload) == CancelOrder(instrument="PETR4", order_id="buy1")


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        ([1, 2], "must be a JSON object"),
        ({"type": "replace_order"}, "unknown command type"),
        ({k: v for k, v in new_order_payload().items() if k != "quantity"}, "missing field"),
        (new_order_payload(quantity="100"), "quantity must be int"),
        (new_order_payload(quantity=True), "quantity must be int"),
        (new_order_payload(price=32.5), "price must be int"),
        (new_order_payload(side="hold"), "side must be one of: buy, sell"),
        (new_order_payload(time_in_force="day"), "time_in_force must be one of"),
    ],
)
def test_decode_rejects_malformed_payloads(payload, message):
    with pytest.raises(CommandDecodeError, match=message):
        decode_command(payload)


def test_business_rules_are_left_to_the_engine():
    assert decode_command(new_order_payload(quantity=0)).quantity == 0


@pytest.mark.parametrize(
    ("event", "expected"),
    [
        (
            OrderAccepted(instrument="PETR4", sequence=1, order_id="a"),
            {"type": "order_accepted", "instrument": "PETR4", "sequence": 1, "order_id": "a"},
        ),
        (
            OrderRejected(instrument="PETR4", sequence=2, order_id="a", reason="nope"),
            {
                "type": "order_rejected",
                "instrument": "PETR4",
                "sequence": 2,
                "order_id": "a",
                "reason": "nope",
            },
        ),
        (
            TradeExecuted(
                instrument="PETR4",
                sequence=3,
                trade=Trade(
                    trade_id=7,
                    instrument="PETR4",
                    buy_order_id="b",
                    sell_order_id="s",
                    price=3250,
                    quantity=10,
                ),
            ),
            {
                "type": "trade_executed",
                "instrument": "PETR4",
                "sequence": 3,
                "trade_id": 7,
                "buy_order_id": "b",
                "sell_order_id": "s",
                "price": 3250,
                "quantity": 10,
            },
        ),
        (
            OrderCancelled(instrument="PETR4", sequence=4, order_id="a", remaining_quantity=5),
            {
                "type": "order_cancelled",
                "instrument": "PETR4",
                "sequence": 4,
                "order_id": "a",
                "remaining_quantity": 5,
            },
        ),
        (
            OrderExpired(instrument="PETR4", sequence=5, order_id="a", remaining_quantity=5),
            {
                "type": "order_expired",
                "instrument": "PETR4",
                "sequence": 5,
                "order_id": "a",
                "remaining_quantity": 5,
            },
        ),
    ],
)
def test_encode_event(event, expected):
    assert encode_event(event) == expected


def test_encode_unknown_event_fails_loudly():
    with pytest.raises(TypeError):
        encode_event(object())


@pytest.mark.parametrize(
    "command",
    [
        NewOrder(
            instrument="PETR4",
            order_id="buy1",
            client_order_id="c-buy1",
            side=Side.BUY,
            order_type=OrderType.LIMIT,
            quantity=100,
            price=3250,
            time_in_force=TimeInForce.FOK,
        ),
        NewOrder(
            instrument="PETR4",
            order_id="sell1",
            client_order_id="c-sell1",
            side=Side.SELL,
            order_type=OrderType.MARKET,
            quantity=10,
            time_in_force=TimeInForce.IOC,
        ),
        CancelOrder(instrument="PETR4", order_id="buy1"),
    ],
)
def test_encoded_command_decodes_back_to_the_same_command(command):
    assert decode_command(encode_command(command)) == command


def test_encode_unknown_command_fails_loudly():
    with pytest.raises(TypeError):
        encode_command(object())
