# CANalyst-II 指令工具

Windows 桌面工具，使用 Python、PySide6 和创芯科技 ControlCAN SDK。支持保存多条指令、独立名称与备注、标准/扩展帧、单条或勾选批量发送、按指令周期发送、接收日志及 JSON 导入导出。

## 启动

当前工作区已经准备好 Python 环境，可以直接双击 `start.cmd`。此启动方式将指令保存在项目的 `data` 目录。

界面需要 64 位 Python 3.10 或更新版本。当前工作区使用 64 位 Python 3.14 和 PySide6 6.12，另已准备独立的 32 位 Python 3.13.11 通信环境。

程序读取 DLL 的 PE 文件头，自动选择通信方式：64 位 DLL 在通信线程中加载；32 位 DLL 通过独立的 32 位 Python 进程加载。界面、指令保存和操作方式相同。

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

本机已经找到 `C:\Program Files (x86)\USB_CAN TOOL\ControlCAN.dll`（32 位，版本 9.1.2.1）。界面会优先使用项目 `sdk` 目录的 DLL，否则自动填写厂家安装路径；旧版本保存的默认路径不存在时，也会迁移到检测到的厂家路径。无需复制 DLL 或修改厂家安装目录。

连接成功后，32 位 DLL 对应的状态显示为“CANalyst-II / CAN1（32 位通信进程）”。点击断开或关闭窗口时回收通信进程。DLL 崩溃、进程退出或响应超过 5 秒时终止该进程，并报告错误；发送请求不会自动重试，重新连接需要点击“连接”。

本版使用经典 ControlCAN ABI：设备类型 `VCI_USBCAN2 = 4`、`VCI_OpenDevice`、`VCI_InitCAN`、`VCI_StartCAN`、`VCI_Transmit`、`VCI_Receive`、`VCI_CloseDevice`。初始化为正常模式，接收全部 ID。波特率采用常见 CANalyst-II SDK 的 Timing0/Timing1 表；如你的 SDK 头文件或官方样例不同，应以厂家资料为准并修改 `can_tool/backends.py`。

这是一款经典 CAN 工具，不支持 CAN FD。当前版本每次打开一台设备的一个通道。“已提交适配器”表示 SDK 接受发送请求，不能据此判断目标设备已执行指令；应查看设备协议的响应。

## 准备 32 位通信环境

当前工作区已经安装完成，直接使用 `start.cmd`。在其他电脑上使用 32 位厂家 DLL 时，先双击 `setup_bridge32.cmd`。该脚本从 Python 官方的 [pythonx86 NuGet 分发包](https://www.nuget.org/packages/pythonx86/3.13.11) 下载运行环境，仅放入项目 `.runtime/python32`，不修改系统 Python，也不需要给 32 位环境安装 PySide6。

下载安装包的版本、来源和 SHA-256 摘要记录在 `.runtime/python32/runtime.json`。运行环境与厂家 DLL 均不提交到 Git；安装脚本提交到 Git，便于在其他电脑重建。离线准备可用：

```powershell
.\.venv\Scripts\python.exe tools\setup_bridge32.py --archive C:\下载\pythonx86.3.13.11.nupkg
```

也可以设置 `CAN_PYTHON32` 环境变量指向已有的 32 位 Python 3.10 或以上版本。通信进程采用隔离模式运行，仅使用 Python 标准库和本项目的通信代码。

## 文件与日志

- 指令采用 UTF-8 JSON 存储，自动保存通过临时文件与原子替换完成。
- 导入会替换当前指令表，原表自动备份为 `commands.before-import.json`；连接设置保持当前值。
- 如果启动时原 JSON 损坏，保留原文件并暂停自动保存，避免用空表覆盖。
- 界面保留最近 1500 条日志，TX/RX 计数统计自上次清空起的所有帧；日志可导出 CSV。
- 界面请求经独立通信线程处理；32 位 SDK 调用全部在同一个子进程线程内串行执行。关闭窗口会停止周期发送并关闭设备。

## 验证

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe tools\check_sdk.py
```

测试覆盖指令校验、JSON 存储、SDK 结构布局与异常清理、实际子进程通信、32 位模拟收发、异常退出与超时清理，以及从界面到 32 位进程的发送/接收和周期停止流程。已安装厂家 DLL 时额外验证加载及必需接口绑定；未安装运行环境/厂家 DLL 时对应测试标记为跳过。

`check_sdk.py` 只加载 DLL 和绑定必需函数，不打开 CAN 设备、不发送报文。本机 32 位厂家 DLL 的检查已经通过。真实设备连接和总线收发仍需 CANalyst-II 实机验证。
