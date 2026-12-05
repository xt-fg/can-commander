# CANalyst-II 指令工具

Windows 桌面工具，使用 Python、PySide6 和创芯科技 ControlCAN SDK。支持保存多条指令、独立名称与备注、标准/扩展帧、单条或勾选批量发送、按指令周期发送、接收日志及 JSON 导入导出。

## 启动

当前工作区已经准备好 Python 环境，可以直接双击 `start.cmd`。此启动方式将指令保存在项目的 `data` 目录。

需要 64 位 Python 3.10 或更新版本，并配合 64 位厂家 DLL。当前工作区使用 64 位 Python 3.14 和 PySide6 6.12。

如果 SDK 只有 32 位 DLL，本版不能直接加载。需要使用厂家提供的 64 位 SDK，或后续增加独立的 32 位通信进程；PySide6 官方 Windows 安装包不支持简单地切换为 32 位 Python。

```powershell
cd E:\xf\CAN
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

已经安装 uv 时，也可用 `uv pip install --python .venv\Scripts\python.exe -r requirements.txt` 安装依赖。

默认指令自动保存到 `%LOCALAPPDATA%\CANCommander\commands.json`。也可以指定便携式保存目录：

```powershell
.\.venv\Scripts\python.exe main.py --data-dir .\data
```

## 先试用模拟模式

首次启动默认选择“模拟设备”。点击“连接”，再点击每条指令旁的“发送”，日志会显示 TX 及模拟 RX 回显。模拟模式不访问真实 CAN 设备，也不会模拟设备协议响应。

双击名称、ID、数据、备注或周期单元格即可编辑。编辑内容自动保存，包括暂时未填完整的指令；发送时再校验格式。ID 始终按十六进制解析：`100` 就是 `0x100`。数据可填 `01 02 FF` 或 `0102FF`，最多 8 字节。

“勾选”决定批量/周期发送的指令；每行“发送”不受勾选状态影响。搜索只过滤显示，批量发送仍包含所有勾选项。启动周期发送后，修改指令表或断开连接会停止周期发送。周期调度使用桌面计时器，不保证硬实时精度；慢速 SDK 调用不会积累无限发送队列。

初始两条指令仅为界面示例，发送到真实设备前请按目标设备协议修改。

## 连接 CANalyst-II

1. 安装创芯科技 CANalyst-II 官方驱动，先用厂家工具确认设备能正常工作，并关闭占用设备的厂家工具。
2. 准备配套 SDK 的 `ControlCAN.dll` 及依赖，可放入 `sdk` 目录；界面支持直接选择其他路径的 DLL。
3. 选择“CANalyst-II”，指定设备索引（第一台一般为 0）、CAN1/CAN2 和与总线一致的波特率。
4. 选择 DLL 并点击“连接”。本版支持 125、250、500、1000 kbit/s。
5. 编辑实际协议指令，再进行发送。

本版使用经典 ControlCAN ABI：设备类型 `VCI_USBCAN2 = 4`、`VCI_OpenDevice`、`VCI_InitCAN`、`VCI_StartCAN`、`VCI_Transmit`、`VCI_Receive`、`VCI_CloseDevice`。初始化为正常模式，接收全部 ID。波特率采用常见 CANalyst-II SDK 的 Timing0/Timing1 表；如你的 SDK 头文件或官方样例不同，应以厂家资料为准并修改 `can_tool/backends.py`。

这是一款经典 CAN 工具，不支持 CAN FD。当前版本每次打开一台设备的一个通道。“已提交适配器”表示 SDK 接受发送请求，不能据此判断目标设备已执行指令；应查看设备协议的响应。

## 文件与日志

- 指令采用 UTF-8 JSON 存储，自动保存通过临时文件与原子替换完成。
- 导入会替换当前指令表，原表自动备份为 `commands.before-import.json`；连接设置保持当前值。
- 如果启动时原 JSON 损坏，保留原文件并暂停自动保存，避免用空表覆盖。
- 界面保留最近 1500 条日志，TX/RX 计数统计自上次清空起的所有帧；日志可导出 CSV。
- SDK 调用在独立线程内执行；关闭窗口会停止周期发送并关闭设备。

## 验证

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

测试覆盖指令校验、JSON 存储、SDK 结构布局与异常清理，以及模拟设备的界面发送/接收和周期停止流程。不附带厂家 DLL，真实设备通信还需要配套 SDK 与 CANalyst-II 实机验证。
