"""Plain JSON messages shared by the Qt app and the stdlib-only helper."""
from .models import Command


def encode_frame(frame):
    return {"can_id": frame.can_id, "data": frame.data.hex(), "extended": frame.extended}


def decode_frame(value):
    if not isinstance(value, dict) or type(value.get("can_id")) is not int:
        raise ValueError("无效的通信帧：can_id 必须为整数")
    if type(value.get("extended")) is not bool or not isinstance(value.get("data"), str):
        raise ValueError("无效的通信帧字段")
    if value["can_id"] < 0:
        raise ValueError("CAN ID 不能为负数")
    return Command(can_id=f"{value['can_id']:X}", data=value["data"], extended=value["extended"]).frame()
