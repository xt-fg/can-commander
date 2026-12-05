from dataclasses import asdict, dataclass
import re


@dataclass(frozen=True)
class Frame:
    can_id: int
    data: bytes
    extended: bool = False


@dataclass
class Command:
    name: str = "新指令"
    can_id: str = "100"
    data: str = "00"
    note: str = ""
    extended: bool = False
    enabled: bool = True
    period_ms: str = "1000"

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, value):
        if not isinstance(value, dict):
            raise ValueError("指令必须是 JSON 对象")
        defaults = cls().to_dict()
        for key, default in defaults.items():
            item = value.get(key, default)
            if type(item) is not type(default):
                raise ValueError(f"指令字段 {key} 的类型不正确")
            defaults[key] = item
        return cls(**defaults)

    def frame(self):
        text = self.can_id.strip()
        if text.lower().startswith("0x"):
            text = text[2:]
        if not re.fullmatch(r"[0-9a-fA-F]+", text):
            raise ValueError("CAN ID 应填写十六进制数，例如 100 或 0x100")
        can_id = int(text, 16)
        maximum = 0x1FFFFFFF if self.extended else 0x7FF
        if can_id > maximum:
            raise ValueError(f"CAN ID 超出{'扩展' if self.extended else '标准'}帧范围（最大 {maximum:X}）")
        # Accept either compact hex or whitespace-separated, complete bytes.
        data_text = self.data.strip()
        groups = data_text.split()
        if any(not re.fullmatch(r"(?:[0-9a-fA-F]{2})+", group) for group in groups):
            raise ValueError("数据应填写完整的 HEX 字节，例如 01 02 FF 或 0102FF")
        data = bytes.fromhex(data_text)
        if len(data) > 8:
            raise ValueError("CANalyst-II 的经典 CAN 数据帧最多为 8 字节")
        return Frame(can_id, data, self.extended)

    def interval(self):
        try:
            value = int(self.period_ms.strip())
        except ValueError:
            raise ValueError("发送周期应为整数毫秒") from None
        if value < 10 or value > 86_400_000:
            raise ValueError("发送周期应在 10～86400000 毫秒之间")
        return value
