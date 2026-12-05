将创芯科技 CANalyst-II 官方 SDK 的 ControlCAN.dll 及其依赖放在此目录，或在界面中选择 DLL 的实际路径。

请保留配套依赖的目录结构。界面使用 64 位 Python，32 位 ControlCAN.dll 自动交给独立的 32 位通信进程加载；先用项目 setup_bridge32.cmd 准备运行环境。

本机厂家 DLL 在 C:\Program Files (x86)\USB_CAN TOOL\ControlCAN.dll，程序会自动检测并填写该路径，无需复制文件。本项目不附带厂家驱动或 DLL。
