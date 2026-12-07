from dataclasses import asdict, dataclass
import re


def normalize_group_name(name):
    if not isinstance(name, str):
        raise ValueError("分组名称必须是字符串")
    name = name.strip()
    if not name or name in ("全部", "未分类"):
        raise ValueError("请填写分组名称，且不能使用“全部”或“未分类”")
    return name


@dataclass(frozen=True)
class Frame:
    can_id: int
    data: bytes
    extended: bool = False


@dataclass(frozen=True)
class ReplyRule:
    can_id: int | None
    extended: bool
    data: tuple[int | None, ...] | None

    def matches(self, frame, remote=False):
        if remote:
            return False
        if self.can_id is not None and (frame.can_id != self.can_id or frame.extended != self.extended):
            return False
        return self.data is None or (len(frame.data) == len(self.data) and all(
            expected is None or actual == expected for actual, expected in zip(frame.data, self.data)))

    def overlaps(self, other):
        if self.can_id is not None and other.can_id is not None:
            if (self.can_id, self.extended) != (other.can_id, other.extended):
                return False
        if self.data is None or other.data is None:
            return True
        return len(self.data) == len(other.data) and all(
            left is None or right is None or left == right for left, right in zip(self.data, other.data))


@dataclass(frozen=True)
class ReplyPolicy:
    rule: ReplyRule
    timeout_ms: int
    max_attempts: int  # 0 means unlimited; includes the first transmission.


@dataclass(frozen=True)
class SendRequest:
    name: str
    frame: Frame
    token: int = 0
    reply: ReplyPolicy | None = None


@dataclass
class Command:
    name: str = "新指令"
    can_id: str = "100"
    data: str = "00"
    note: str = ""
    extended: bool = False
    enabled: bool = True
    period_ms: str = "1000"
    group: str = ""
    reply_enabled: bool = False
    reply_id: str = ""
    reply_extended: bool = False
    reply_data: str = ""
    reply_timeout_ms: str = "1000"
    reply_max_attempts: str = "0"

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
        if defaults["group"]:
            defaults["group"] = normalize_group_name(defaults["group"])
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

    def reply_policy(self):
        if not self.reply_enabled:
            return None
        if self.reply_id.strip() == "*":
            can_id = None
        else:
            try:
                can_id = Command(can_id=self.reply_id, data="", extended=self.reply_extended).frame().can_id
            except ValueError as exc:
                raise ValueError(f"应答 ID：{exc}") from exc
        groups = self.reply_data.split()
        text = "".join(groups)
        if len(text) > 16 or any(not re.fullmatch(r"(?:[0-9a-fA-F]{2}|\?\?)+", group) for group in groups):
            raise ValueError("应答数据最多 8 字节，填写 HEX 或 ??，例如 01 ?? FF；留空匹配任意数据")
        data = tuple(None if text[index:index + 2] == "??" else int(text[index:index + 2], 16)
                     for index in range(0, len(text), 2)) if text else None
        try:
            timeout = int(self.reply_timeout_ms.strip())
            maximum = int(self.reply_max_attempts.strip())
        except ValueError:
            raise ValueError("应答等待时间和最大发送次数应为整数") from None
        if not 10 <= timeout <= 86_400_000:
            raise ValueError("应答等待时间应在 10～86400000 毫秒之间")
        if not 0 <= maximum <= 1_000_000:
            raise ValueError("最大发送次数应在 0～1000000 之间；0 表示无限重发")
        return ReplyPolicy(ReplyRule(can_id, self.reply_extended, data), timeout, maximum)
