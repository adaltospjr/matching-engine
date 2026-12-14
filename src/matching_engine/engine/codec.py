from collections.abc import Mapping
from typing import Any

from matching_engine.engine.messages import (
    CancelOrder,
    Command,
    Event,
    NewOrder,
    OrderAccepted,
    OrderCancelled,
    OrderExpired,
    OrderRejected,
    TradeExecuted,
)
from matching_engine.order_book.order import OrderType, Side, TimeInForce


class CommandDecodeError(ValueError):
    pass


def decode_command(payload: Mapping[str, Any]) -> Command:
    if not isinstance(payload, Mapping):
        raise CommandDecodeError("command must be a JSON object")

    command_type = payload.get("type")
    if command_type == "new_order":
        return NewOrder(
            instrument=_require(payload, "instrument", str),
            order_id=_require(payload, "order_id", str),
            client_order_id=_require(payload, "client_order_id", str),
            side=_enum(payload, "side", Side),
            order_type=_enum(payload, "order_type", OrderType),
            quantity=_require(payload, "quantity", int),
            price=_optional_int(payload, "price"),
            time_in_force=_enum(payload, "time_in_force", TimeInForce, TimeInForce.GTC),
        )
    if command_type == "cancel_order":
        return CancelOrder(
            instrument=_require(payload, "instrument", str),
            order_id=_require(payload, "order_id", str),
        )
    raise CommandDecodeError(f"unknown command type: {command_type!r}")


def encode_command(command: Command) -> dict[str, Any]:
    match command:
        case NewOrder():
            return {
                "type": "new_order",
                "instrument": command.instrument,
                "order_id": command.order_id,
                "client_order_id": command.client_order_id,
                "side": command.side.value,
                "order_type": command.order_type.value,
                "quantity": command.quantity,
                "price": command.price,
                "time_in_force": command.time_in_force.value,
            }
        case CancelOrder():
            return {
                "type": "cancel_order",
                "instrument": command.instrument,
                "order_id": command.order_id,
            }
    raise TypeError(f"unsupported command: {command!r}")


def encode_event(event: Event) -> dict[str, Any]:
    match event:
        case OrderAccepted():
            return {
                "type": "order_accepted",
                "instrument": event.instrument,
                "sequence": event.sequence,
                "order_id": event.order_id,
            }
        case OrderRejected():
            return {
                "type": "order_rejected",
                "instrument": event.instrument,
                "sequence": event.sequence,
                "order_id": event.order_id,
                "reason": event.reason,
            }
        case TradeExecuted():
            return {
                "type": "trade_executed",
                "instrument": event.instrument,
                "sequence": event.sequence,
                "trade_id": event.trade.trade_id,
                "buy_order_id": event.trade.buy_order_id,
                "sell_order_id": event.trade.sell_order_id,
                "price": event.trade.price,
                "quantity": event.trade.quantity,
            }
        case OrderCancelled():
            return {
                "type": "order_cancelled",
                "instrument": event.instrument,
                "sequence": event.sequence,
                "order_id": event.order_id,
                "remaining_quantity": event.remaining_quantity,
            }
        case OrderExpired():
            return {
                "type": "order_expired",
                "instrument": event.instrument,
                "sequence": event.sequence,
                "order_id": event.order_id,
                "remaining_quantity": event.remaining_quantity,
            }
    raise TypeError(f"unsupported event: {event!r}")


def _require(payload: Mapping[str, Any], key: str, expected: type) -> Any:
    if key not in payload:
        raise CommandDecodeError(f"missing field: {key}")
    value = payload[key]
    if not isinstance(value, expected) or isinstance(value, bool):
        raise CommandDecodeError(f"field {key} must be {expected.__name__}")
    return value


def _optional_int(payload: Mapping[str, Any], key: str) -> int | None:
    if payload.get(key) is None:
        return None
    return _require(payload, key, int)


def _enum(payload: Mapping[str, Any], key: str, enum: type, default: Any = None) -> Any:
    if default is not None and payload.get(key) is None:
        return default
    raw = _require(payload, key, str)
    try:
        return enum(raw)
    except ValueError:
        allowed = ", ".join(member.value for member in enum)
        raise CommandDecodeError(f"field {key} must be one of: {allowed}") from None
