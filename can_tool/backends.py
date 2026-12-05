"""Classic ControlCAN ABI; SDK calls are owned by a single worker thread."""
import ctypes
import os
from pathlib import Path

from .models import Frame

DWORD = ctypes.c_uint32
BYTE = ctypes.c_uint8
DEVICE_TYPE = 4  # VCI_USBCAN2 / CANalyst-II
TIMINGS = {125: (0x03, 0x1C), 250: (0x01, 0x1C), 500: (0x00, 0x1C), 1000: (0x00, 0x14)}


class InitConfig(ctypes.Structure):
    _fields_ = [("AccCode", DWORD), ("AccMask", DWORD), ("Reserved", DWORD),
                ("Filter", BYTE), ("Timing0", BYTE), ("Timing1", BYTE), ("Mode", BYTE)]


class CANObject(ctypes.Structure):
    _fields_ = [("ID", DWORD), ("TimeStamp", DWORD), ("TimeFlag", BYTE),
                ("SendType", BYTE), ("RemoteFlag", BYTE), ("ExternFlag", BYTE),
                ("DataLen", BYTE), ("Data", BYTE * 8), ("Reserved", BYTE * 3)]


class ControlCANBackend:
    def __init__(self, dll_loader=None):
        self._dll_loader = dll_loader
        self._dll = None
        self._dll_directory = None
        self._opened = False
        self.device_index = 0
        self.channel = 0

    def load_library(self, dll_path):
        path = Path(dll_path).expanduser().resolve()
        if self._dll_loader is None:
            if os.name != "nt":
                raise RuntimeError("ControlCAN.dll 后端只支持 Windows，请选择模拟设备")
            if not path.is_file():
                raise RuntimeError("请选择厂家 SDK 中的 ControlCAN.dll")
            self._dll_directory = os.add_dll_directory(str(path.parent))
        try:
            loader = self._dll_loader or ctypes.WinDLL
            self._dll = loader(str(path))
            signatures = {
                "VCI_OpenDevice": [DWORD, DWORD, DWORD],
                "VCI_CloseDevice": [DWORD, DWORD],
                "VCI_InitCAN": [DWORD, DWORD, DWORD, ctypes.POINTER(InitConfig)],
                "VCI_StartCAN": [DWORD, DWORD, DWORD],
                "VCI_Transmit": [DWORD, DWORD, DWORD, ctypes.POINTER(CANObject), DWORD],
                "VCI_Receive": [DWORD, DWORD, DWORD, ctypes.POINTER(CANObject), DWORD, ctypes.c_int32],
            }
            for name, args in signatures.items():
                function = getattr(self._dll, name)
                function.argtypes = args
                function.restype = DWORD
        except Exception as exc:
            self.close()
            if isinstance(exc, OSError) and getattr(exc, "winerror", None) == 193:
                raise RuntimeError("DLL 位数不匹配：Python 与 ControlCAN.dll 必须同为 32 位或 64 位") from exc
            raise

    def connect(self, options):
        self.device_index = int(options["device_index"])
        self.channel = int(options["channel"])
        baudrate = int(options["baudrate"])
        if baudrate not in TIMINGS:
            raise ValueError("不支持的波特率")
        if self.channel not in (0, 1) or not 0 <= self.device_index <= 31:
            raise ValueError("设备索引或通道超出范围")
        try:
            self.load_library(options["dll_path"])
            if self._dll.VCI_OpenDevice(DEVICE_TYPE, self.device_index, 0) != 1:
                raise RuntimeError("打开 CANalyst-II 失败，请检查驱动、设备索引及设备是否被占用")
            self._opened = True
            timing0, timing1 = TIMINGS[baudrate]
            config = InitConfig(0, 0xFFFFFFFF, 0, 1, timing0, timing1, 0)
            if self._dll.VCI_InitCAN(DEVICE_TYPE, self.device_index, self.channel, ctypes.byref(config)) != 1:
                raise RuntimeError("初始化 CAN 通道失败")
            if self._dll.VCI_StartCAN(DEVICE_TYPE, self.device_index, self.channel) != 1:
                raise RuntimeError("启动 CAN 通道失败")
        except Exception:
            self.close()
            raise

    def send(self, frame):
        if not self._opened:
            raise RuntimeError("设备尚未连接")
        obj = CANObject()
        obj.ID = frame.can_id
        obj.ExternFlag = int(frame.extended)
        obj.DataLen = len(frame.data)
        obj.SendType = 0  # normal transmission; controller handles arbitration/retry
        for index, byte in enumerate(frame.data):
            obj.Data[index] = byte
        result = self._dll.VCI_Transmit(DEVICE_TYPE, self.device_index, self.channel, ctypes.byref(obj), 1)
        if result != 1:
            raise RuntimeError("发送未被适配器接受，请检查 CAN 接线、波特率及总线状态")

    def receive(self):
        objects = (CANObject * 256)()
        count = self._dll.VCI_Receive(DEVICE_TYPE, self.device_index, self.channel, objects, 256, 0)
        if count == 0xFFFFFFFF:
            raise RuntimeError("读取 CAN 通道失败，设备可能已断开")
        if count > 256:
            raise RuntimeError("SDK 返回了异常的接收数量")
        return [(Frame(obj.ID, bytes(obj.Data[:min(obj.DataLen, 8)]), bool(obj.ExternFlag)),
                 bool(obj.RemoteFlag)) for obj in objects[:count]]

    def close(self):
        try:
            if self._opened and self._dll is not None:
                self._dll.VCI_CloseDevice(DEVICE_TYPE, self.device_index)
        finally:
            self._opened = False
            self._dll = None
            if self._dll_directory is not None:
                self._dll_directory.close()
                self._dll_directory = None


class SimulatedBackend:
    def __init__(self):
        self.pending = []

    def connect(self, options):
        self.pending.clear()

    def send(self, frame):
        self.pending.append((frame, False))

    def receive(self):
        frames, self.pending = self.pending, []
        return frames

    def close(self):
        self.pending.clear()


def create_backend(options):
    if options["backend"] == "simulation":
        return SimulatedBackend()
    if os.name != "nt":
        raise RuntimeError("ControlCAN.dll 后端只支持 Windows，请选择模拟设备")
    from .sdk_paths import dll_architecture
    try:
        bits = dll_architecture(options["dll_path"])
    except OSError as exc:
        raise RuntimeError("找不到厂家 DLL，请检查 SDK 路径") from exc
    if bits == 32 and ctypes.sizeof(ctypes.c_void_p) == 8:
        from .bridge import BridgeBackend
        return BridgeBackend()
    if bits != ctypes.sizeof(ctypes.c_void_p) * 8:
        raise RuntimeError("当前 Python 与 DLL 位数不兼容")
    return ControlCANBackend()
