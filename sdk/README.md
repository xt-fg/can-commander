将创芯科技 CANalyst-II 官方 SDK 的 ControlCAN.dll 及其依赖放在此目录，或在界面中选择 DLL 的实际路径。

请保留配套依赖的目录结构。界面使用 64 位 Python，32 位 ControlCAN.dll 自动交给独立的 32 位通信进程加载；先用项目 setup_bridge32.cmd 准备运行环境。

源码运行时也会检测厂家默认安装路径 `%ProgramFiles(x86)%\USB_CAN TOOL\ControlCAN.dll`。便携包优先使用 EXE 旁的 `sdk\ControlCAN.dll`。源码仓库不附带厂家驱动或 DLL；本地制作便携包时可以加入自行获取的配套 SDK 和驱动文件，使用与分发应遵守厂家许可。
