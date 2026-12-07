CANalyst-II 指令工具 — Windows 便携版

运行方法
1. 将 ZIP 完整解压到可写目录，例如桌面、D 盘或 U 盘。
2. 双击 CANCommander.exe 启动。无需安装 Python 或下载依赖。
3. 请保留整个文件夹，包括 _internal、.runtime、can_tool、tools、sdk 和 data。
   不要直接在压缩包中运行，也不要只复制 EXE。

系统要求
Windows 10/11，64 位。程序和指令目录需要写入权限。
可以使用含中文或空格的路径。升级时请备份 data 文件夹。

指令数据
指令和连接设置自动保存到程序旁的 data\commands.json。
随包提供的指令表若存在，将作为首次使用时的指令表。
移动整个目录会同时带走指令数据。日志可在界面导出为 CSV。
也可以使用 --data-dir 参数指定其他保存目录。

连接 CANalyst-II
1. 目标电脑必须安装创芯科技 CANalyst-II 官方 USB 驱动。
   如果包中有 drivers 文件夹，可运行 drivers\dpinst64.exe 并按提示安装。
   若安装失败，请使用与设备、Windows 版本匹配的厂家最新驱动。
   复制本程序不会自动安装驱动。
2. 接上分析仪，关闭占用设备的厂家工具。
3. 界面选择 CANalyst-II、设备索引、CAN1/CAN2 和实际总线波特率。
4. 默认使用包内 sdk\ControlCAN.dll。32 位通信环境已附带，无需运行 setup_bridge32.cmd。
5. 确认指令、通道及协议后点击连接，再发送所需指令。

环境检查
可在终端运行以下命令生成检查报告：
CANCommander.exe --self-test check-report.json
检查界面模拟回显、指令保存、32 位进程模拟收发和 SDK 加载。
检查使用临时指令表，不改动 data 中的指令，不打开真实设备、不向 CAN 总线发送。
环境检查通过不等于实机通信已验证。

第三方组件
程序源码采用 MIT 许可，见 LICENSE。
随包 Python 运行环境的许可见 .runtime\python32\LICENSE.txt。
PySide6/Qt 采用其各自的开源许可：https://doc.qt.io/qtforpython-6/licenses.html
ControlCAN SDK、CANalyst-II USB 驱动及相关文件的版权归创芯科技所有，
使用和分发应遵守厂家许可。本工具与厂商无隶属关系。
