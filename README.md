# 超级精灵球自动兑换助手

这是一个通过 ADB 连接 Android 手机、按兑换码列表执行兑换操作的本地工具。账号登录、验证码与风控确认均由用户自行完成；脚本只在已打开的兑换页面上执行后续操作。

## 1. 真实运行结果

电脑端命令行截图：

![电脑端命令行截图](run_results/电脑端命令行截图.png)

手机端自动运行录屏：

[查看手机端自动运行录屏](run_results/手机端自动运行录屏.mp4)

## 2. 环境、安装与运行

### 环境要求

- Windows 10/11
- Python 3.10 或以上
- Android Platform-Tools（提供 `adb`）
- 已开启开发者选项和 USB 调试的 Android 手机

### 安装依赖

在项目根目录执行：

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

如果 PowerShell 不允许激活脚本，可以直接使用虚拟环境中的 Python：

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### 配置 ADB 并连接手机

安装 Android Platform-Tools，将包含 `adb.exe` 的目录加入系统 `PATH`，然后确认：

```powershell
adb version
```

连接手机，解锁屏幕并在手机上确认 USB 调试授权。检查连接状态：

```powershell
.\.venv\Scripts\python.exe main.py check
adb devices
```

设备状态显示为 `device` 后即可运行。出现 `unauthorized` 时，请在手机上重新确认授权；设备列表为空时，请检查数据线、驱动、USB 连接模式和调试开关。

多台设备同时连接时，先执行 `adb devices -l` 查看序列号，并在命令中追加 `--serial YOUR_DEVICE_SERIAL`。

### 常用命令

```powershell
# 采集当前页面的 XML、截图和可识别控件
.\.venv\Scripts\python.exe main.py inspect

# 查看兑换码读取、过滤和去重结果
.\.venv\Scripts\python.exe main.py list-codes

# 从已确认的截图区域裁剪模板
.\.venv\Scripts\python.exe main.py template-crop `
  --image artifacts\screen_设备序列号_时间戳.png `
  --name redeem_dialog `
  --rect X Y WIDTH HEIGHT

# 用本地截图检查模板和相对区域
.\.venv\Scripts\python.exe main.py visual-check `
  --image artifacts\screen_设备序列号_时间戳.png

# 仅输出处理顺序，不连接手机也不写记录
.\.venv\Scripts\python.exe main.py run --dry-run --account-tag account-01

# 执行兑换
.\.venv\Scripts\python.exe main.py run --account-tag account-01
```

兑换码从 `exchange_codes.txt` 读取；设备、路径、模板和等待参数在 `config.json` 中配置。页面 XML 和截图写入 `artifacts/`，日志写入 `logs/`。

## 3. 代码目录

```text
.
├── main.py                 # 命令行入口
├── config.json             # 运行参数、模板和相对区域配置
├── exchange_codes.txt      # 待处理兑换码，每行一个
├── requirements.txt        # Python 依赖
├── core/
│   ├── device.py           # ADB 与 uiautomator2 设备连接
│   ├── code_manager.py     # 兑换码加载、过滤与去重
│   ├── exchange_engine.py  # 兑换流程、页面等待与重试输入
│   ├── page_inspector.py   # XML、截图和控件信息采集
│   ├── result_manager.py   # CSV 结果记录与断点续兑
│   └── visual_locator.py   # 图像模板匹配与相对区域计算
├── assets/
│   └── templates/          # 人工确认的视觉模板
├── data/
│   └── results.csv         # 兑换历史记录
├── artifacts/              # 运行时截图与页面采集文件
├── logs/                   # 运行日志
└── tests/                  # 单元测试
```

## 4. 当前兑换结果处理

当前配置尚未编写任何结果模板：`automation.result_templates` 为空。代码不会识别“兑换成功”“已兑换”或“兑换失败”等具体页面提示，所有兑换结果统一记录为 `unknown`。

每条兑换码提交后固定等待 2 秒（`response_wait_seconds: 2`），再点击“重新输入”进入下一轮。网络连接不佳、截图失败、页面未恢复、模板未匹配或其他运行异常时，当前兑换码同样会记录为 `unknown`，然后继续处理下一条；不会把等待结束或异常误写成成功。

如需区分成功、已兑换或失败，需要先采集对应页面截图、制作稳定的结果模板，再在 `config.json` 的 `automation.result_templates` 中登记状态映射。

