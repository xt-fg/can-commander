<p align="center">
  <img src="assets/icon.png" width="112" alt="CANalyst-II 指令工具">
</p>

# CANalyst-II 指令工具

基于 Python + PySide6 的 Windows 桌面工具，通过创芯科技 ControlCAN SDK 驱动 CANalyst-II 分析仪。主要用于维护一份可复用的 CAN 指令表，按需单条发送或勾选批量、周期发送，并查看收发日志。

- 指令表支持名称、备注、标准帧/扩展帧、周期，双击单元格直接编辑
- 分组 Tab 支持新增、重命名、删除和拖动排序，可批量移动指令，分组与顺序自动保存
- 单条发送、勾选批量发送、按周期循环发送
- 每条指令可启用等待应答重发，按 ID / 帧格式 / 数据匹配后自动停止，支持字节通配、次数上限及单条 / 全部停止
- 收发日志（保留最近 1500 条），可导出 CSV，TX/RX 计数
- 指令表以 JSON 保存，支持导入导出
- 内置模拟设备，无硬件也能试用界面
- 自动识别 32/64 位 DLL，32 位厂家库通过独立进程通信

![界面截图](assets/preview.png)

## 环境要求

- Windows（依赖厂家 ControlCAN.dll，本工具不支持其他平台）
- 64 位 Python 3.10 或更新版本 + PySide6
- CANalyst-II 分析仪及配套的 ControlCAN SDK（仅连接真实设备时需要）

## 安装与运行

```powershell
git clone https://github.com/xt-fg/can-commander.git
cd can-commander
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

装好依赖后，也可以直接双击 `start.cmd` 启动，指令会保存在项目的 `data` 目录。

默认指令自动保存到 `%LOCALAPPDATA%\CANCommander\commands.json`。需要便携式使用（例如放 U 盘）时指定目录：

```powershell
.\.venv\Scripts\python.exe main.py --data-dir .\data
```

已安装 uv 时，可用 `uv pip install --python .venv\Scripts\python.exe -r requirements.txt` 安装依赖。

## Windows 便携包

便携版适用于 64 位 Windows 10/11。将压缩包完整解压后双击 `CANCommander.exe`，无需安装 Python。请保留整个目录，指令自动保存到 EXE 旁的 `data/commands.json`，随整个文件夹迁移。连接真实设备仍需要在目标电脑安装厂家 USB 驱动。

打包前，将厂家 32 位 `ControlCAN.dll` 及配套依赖放进 `sdk`，并用 `setup_bridge32.cmd` 准备运行环境。然后运行：

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.\.venv\Scripts\python.exe tools\build_portable.py --data-file data\commands.json
```

不指定 `--data-file` 时使用内置示例指令；指定 `--driver-dir 厂家驱动目录` 可附带驱动安装文件。输出为 `dist/CANCommander_Portable/`、同名 ZIP 和 SHA-256 校验文件。已有输出不会被覆盖，可用 `--name` 指定新名称。

打包脚本会将 GUI、图标、SDK、32 位 Python、通信脚本和所选指令表放进包内，清除指令文件中的本机 DLL 路径；随后将整包复制到含中文和空格的路径，以无项目 Python 环境变量、无项目 PATH 且不同工作目录的方式运行 EXE 自检，通过后才生成 ZIP。

便携版可运行 `CANCommander.exe --self-test check-report.json`，检查界面模拟收发、指令保存、32 位进程回显与退出以及厂家 DLL 加载。检查使用临时指令表，不打开真实 CAN 设备，不修改已有指令。实机连接及总线收发需另外验证。

## 先用模拟模式试一下

首次启动默认选择"模拟设备"。点击"连接"，再点某条指令旁的"发送"，日志会显示 TX 以及模拟 RX 回显。模拟模式不访问真实 CAN 设备，也不会模拟设备协议响应。

用法要点：

- 双击名称、ID、数据、备注、周期单元格即可编辑，编辑内容自动保存（包括还没填完整的指令），发送时才校验格式。
- ID 始终按十六进制解析：填 `100` 就是 `0x100`。
- 数据可写 `01 02 FF` 或 `0102FF`，最多 8 字节。
- 指令区上方的 Tab 按分组过滤；“全部”查看所有指令，“未分类”存放尚未分组的指令。旧版 JSON 导入后，原指令会进入“未分类”。
- 点击“＋ 分组”新增分组，通过“管理分组”或右键 Tab 重命名、删除；拖动分组 Tab 调整顺序。“全部”和“未分类”固定在两端，删除分组会将其中指令移至“未分类”。
- 在分组内新增指令会自动归入该组，复制保留原分组。选中表格行（Ctrl / Shift 可多选）后点击“移动到分组”，可批量归类。拖动整行只调整当前可见指令的顺序。
- “勾选”决定当前 Tab 的批量/周期发送范围；在“全部”中可跨组发送，每行的“发送”按钮不受勾选影响。按钮旁会显示当前范围与勾选数量。
- 搜索框只过滤当前 Tab 的显示，批量和周期发送仍包含该 Tab 的所有勾选项。
- 周期发送启动后保持启动时的指令集合，切换 Tab 不会停止或替换任务；右侧显示来源分组及指令数量，在任意 Tab 都能点击“停止周期发送”。修改指令、调整指令归属或断开连接会停止周期发送。周期调度基于桌面计时器，不保证硬实时精度；SDK 调用变慢时不会堆积无限发送队列。
- 初始两条指令仅为界面示例，发送到真实设备前请按目标设备协议改掉。

## 发送直到收到应答

在指令右侧的“应答重发”列点击“未启用 · 设置”，勾选启用并保存。之后点击该行“发送”或“发送勾选指令”，工具会立即发送一次；等待时间内没有收到匹配应答，就按同一间隔重发，直到收到匹配应答、达到次数上限或手动停止。

例如发送 ID `101`、数据 `01 00`，设备成功时返回 ID `201`、数据 `81 00`：

| 设置 | 示例 | 含义 |
| --- | --- | --- |
| 应答 CAN ID | `201` | 按十六进制匹配接收到的 ID |
| 应答帧格式 | 标准帧 | 独立于发送帧格式，标准帧和扩展帧分别匹配 |
| 应答数据 | `81 00` | 完整匹配；`81 ??` 忽略第二个字节；留空则只匹配 ID / 帧格式 |
| 等待 / 重发间隔 | `1000` ms | 每次成功提交适配器后等待 1 秒，无匹配应答再发送 |
| 最大发送次数 | `0` | 无限重发；例如填 `3` 则最多发送 3 次，包含首次，最后一次仍等待完整应答时间 |

应答 ID 填 `*` 时匹配任意 ID 和帧格式；同时将数据留空，就是“收到任意数据帧后停止”。远程帧不作为应答。应答数据非空时要求字节数完全一致，支持 `01 ?? FF` 和 `01??FF` 两种写法，最多 8 字节。

等待时，该行按钮显示“停止（已发送次数）”，可停止单条；“停止应答重发”按钮可停止所有任务。切换分组、搜索或清空日志不会停止任务；编辑指令、改变指令归属、导入、断开连接或关闭窗口会停止。日志会记录匹配成功、次数用尽或通信错误。设置随指令保存、复制和导入导出，重新启动不会自动发送。

批量发送可同时等待多个应答，每条指令分别完成。如果应答条件存在重叠，整批在发送前提示，请用不同的 ID 或数据区分，或逐条发送。启用应答重发的勾选指令不能启动持续周期发送；启动应答重发会先停止已有周期任务。

重发调度在通信线程中进行，每轮先处理接收报文再检查超时；启动前会读取并记录已有接收缓存，防止缓存中的旧报文立即结束新任务。桌面计时器与 SDK 调用耗时会影响实际间隔，不保证硬实时精度。停止操作会取消后续发送，已经提交适配器的帧无法撤回。设备协议如果提供序号或事务号，应将相应字节纳入匹配条件，以区分迟到的应答。这里的应答指接收到的协议数据帧，SDK 接受发送请求和 CAN 总线 ACK 不作为完成条件。

## 连接 CANalyst-II

1. 安装创芯科技 CANalyst-II 官方驱动，先用厂家工具确认设备正常工作，并关闭占用设备的厂家工具。
2. 把配套 SDK 的 `ControlCAN.dll` 及其依赖放进项目的 `sdk` 目录，或在界面上直接选择其他路径的 DLL。
3. 设备选"CANalyst-II"，指定设备索引（第一台一般为 0）、CAN1/CAN2 以及与总线一致的波特率。
4. 选择 DLL 后点击"连接"。当前支持 125、250、500、1000 kbit/s。
5. 编辑实际协议指令后再发送。

界面优先使用项目 `sdk` 目录下的 DLL，否则自动填入厂家默认安装路径（`%ProgramFiles(x86)%\USB_CAN TOOL\ControlCAN.dll`），无需手动复制文件。DLL 与 32 位运行环境都不提交到仓库，见 `.gitignore`。

连接成功后，若使用 32 位 DLL，状态栏会显示"CANalyst-II / CAN1（32 位通信进程）"。点击断开或关闭窗口会回收通信进程；DLL 崩溃、进程退出或响应超过 5 秒会终止该进程并报错，发送请求不自动重试，需重新点击"连接"。

## 关于 32 位 SDK

厂家提供的 `ControlCAN.dll` 通常是 32 位，而 64 位 Python 无法加载它。程序读取 DLL 的 PE 文件头判断架构：64 位 DLL 直接在通信线程中加载，32 位 DLL 交给独立的 32 位 Python 子进程加载。两种方式下界面、指令保存和操作完全一致。

首次在本机使用 32 位 DLL 时，运行一次：

```powershell
setup_bridge32.cmd
```

脚本从 Python 官方的 [pythonx86 NuGet 分发包](https://www.nuget.org/packages/pythonx86/) 下载运行环境，只解压到项目内的 `.runtime/python32`，不改动系统 Python，也不需要给 32 位环境装 PySide6。下载包的版本、来源和 SHA-256 记录在 `.runtime/python32/runtime.json`。

离线环境可先下载 nupkg，再指定本地文件：

```powershell
.\.venv\Scripts\python.exe tools\setup_bridge32.py --archive C:\path\to\pythonx86.3.13.11.nupkg
```

也可以设置 `CAN_PYTHON32` 环境变量，指向已有的 32 位 Python 3.10+。通信进程以隔离模式运行，只用 Python 标准库和本项目的通信代码。

## 数据与日志

- 指令以 UTF-8 JSON 保存，自动保存通过临时文件 + 原子替换完成。
- 指令归属、分组顺序（含空分组）和当前 Tab 随 JSON 自动保存；没有分组字段的旧文件仍可读取。
- 导出菜单可选择当前分组或全部分组，搜索不会缩小导出范围。导入会替换全部指令与分组，原表自动备份为 `commands.before-import.json`；连接设置保持不变。
- 启动时若 JSON 已损坏，会保留原文件并暂停自动保存，避免用空表覆盖。
- 日志保留最近 1500 条；TX/RX 计数自上次清空起统计。
- 界面请求经独立通信线程处理，32 位 SDK 的调用全部在同一个子进程线程内串行执行，关闭窗口会停止周期发送并关闭设备。

## 协议实现

采用经典 ControlCAN ABI：设备类型 `VCI_USBCAN2 = 4`，使用 `VCI_OpenDevice`、`VCI_InitCAN`、`VCI_StartCAN`、`VCI_Transmit`、`VCI_Receive`、`VCI_CloseDevice`。初始化为正常模式，接收全部 ID。波特率使用常见 CANalyst-II SDK 的 Timing0/Timing1 表；如果你的 SDK 头文件或官方样例不同，以厂家资料为准并修改 `can_tool/backends.py`。

## 项目结构

```
main.py                 程序入口，创建窗口、处理 --data-dir
can_tool/
  backends.py           ControlCAN 绑定与 DLL 后端
  bridge.py             32 位通信子进程的管理与调起
  bridge_protocol.py    界面与子进程之间的消息协议
  models.py             指令模型与校验
  sdk_paths.py          DLL 查找、PE 架构识别
  storage.py            指令 JSON 读写与自动保存
  ui.py                 主窗口
  worker.py             通信线程
tools/
  check_sdk.py          只加载 DLL 并绑定必需函数，不做收发
  setup_bridge32.py     安装项目内 32 位 Python
  controlcan_server.py  32 位侧的服务端进程
  capture_preview.py    生成界面截图
tests/                  unittest 用例
assets/                 程序图标 can.ico / icon.png、界面截图 preview.png
sdk/                    放置厂家 DLL（不提交）
```

## 运行测试

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe tools\check_sdk.py
```

测试覆盖指令校验、JSON 存储、SDK 结构布局与异常清理、子进程通信、32 位模拟收发、异常退出与超时清理，以及从界面到 32 位进程的发送/接收和周期停止流程。已装厂家 DLL 时会额外验证加载与必需接口绑定；缺少运行环境或 DLL 时对应用例标记为跳过。

`check_sdk.py` 只加载 DLL 并绑定必需函数，不打开设备、不发送报文。

## 限制

- 经典 CAN 工具，不支持 CAN FD。
- 一次只打开一台设备的一个通道。
- 日志中"已提交适配器"表示 SDK 接受了发送请求，不代表目标设备已执行指令，实际结果要看设备协议的响应。
- 真实设备连接与总线收发需要在 CANalyst-II 实机上验证。

## 致谢

ControlCAN SDK、CANalyst-II 及 `ControlCAN.dll` 的版权归创芯科技所有。本仓库不包含厂家二进制文件，使用前请自行获取并遵守其许可。本项目与设备厂商无隶属关系。

## 许可

[MIT](LICENSE)
