# QQ Bots Launcher

QQ Bots Launcher 由 Windows 桌面端和 Android 客户端组成。桌面端负责准备 AstrBot 和 SnowLuma、启动和停止它们，并处理两者之间的 OneBot 连接和手机配对。手机端连上电脑后，可以查看运行状态、启停服务、看日志，也可以下载新的手机端安装包。

这是课程作业项目，界面采用左侧导航加卡片的结构。仓库包含完整源码，不附带打包好的安装文件；拿到发布包之前，可以按下面的“从源码构建”生成桌面端和 Android 客户端。

![安装与配置页面](docs/screenshots/setup-light.png)

## 功能

- **安装与配置**：在空目录里安装 AstrBot，也支持导入已经装好的 AstrBot 或 SnowLuma。程序会把 OneBot 接入的两端指到同一个地址和凭据上。
- **启动管理**：启动、停止、重启 AstrBot 和 SnowLuma，查看端口、进程状态和最近日志，并打开各自的面板。
- **手机连接**：打开手机访问后生成配对二维码。手机扫码完成配对，电脑端可以查看已配对设备或移除设备。
- **设置**：切换界面主题，包括浅色、深色和暗红；管理开机启动、托盘、组件端口和程序目录。
- **使用指南**：电脑端和手机端都提供操作步骤，内容来自同一份 `shared/guide.zh.json`。
- **Android 客户端**：包含服务、设置、指南三个页面。支持扫码配对、服务开关、日志查看、更新安装包和断开连接。

![启动管理页面](docs/screenshots/services-light.png)

暗红色主题：

![暗红色主题](docs/screenshots/setup-darkred.png)

使用指南：

![使用指南页面](docs/screenshots/guide-light.png)

## 没有包含的内容

这个版本解决的是“把 AstrBot 和 SnowLuma 装好并运行起来”，不是又一个完整的机器人内容管理后台。

- 不再提供 AstrBot 人格、插件配置和原始 JSON 编辑页面，也不提供 SnowLuma 的账号配置页面。模型、人格、插件和 QQ 账号相关内容继续在它们自己的面板里修改。
- 没有 ComfyUI 的安装、启动和配置功能。
- SnowLuma 的许可协议要求由用户自己下载、解压并首次启动。因此桌面端不会替用户下载、解压或勾选同意协议，只负责识别已经准备好的目录，后续启动和 OneBot 连接由程序处理。
- 不提供 QQ 登录页面。QQ 账号登录仍在 SnowLuma 面板中完成。
- 不展示、不打包 AstrBot 的模型配置和会话内容。连接配置只修改 OneBot 和面板监听相关字段，其他设置原样保留。

## 运行环境

- Windows 10 / 11 64 位。
- Android 8.0 及以上。
- 手机和电脑连接在同一个局域网内。
- 首次安装 AstrBot 时需要联网下载 Python 3.12 运行时、AstrBot 4.29.4 和它的依赖。

## 第一次使用

1. 准备桌面端程序。已经拿到发布包的话，把它解压到有写入权限的目录；还没有的话，可以按下面的“从源码构建”生成，或者在源码目录直接运行 `desktop\main.py`。然后运行 `QQ Bots Launcher.exe`。
2. 进入“安装与配置”。AstrBot 可以直接点“安装 AstrBot”。SnowLuma 按页面步骤下载压缩包、解压、运行 `launcher.bat` 并完成首次启动和协议确认，然后回来选择解压目录并导入。
3. 前两步都显示“准备就绪”后，点“完成连接配置”。它会生成一套新的 OneBot 连接凭据，把 AstrBot 和 SnowLuma 的配置对应起来。
4. 到“启动管理”里启动服务。模型、人格、插件和 QQ 登录分别在 AstrBot、SnowLuma 的面板里操作。
5. 电脑端进入“手机连接”，允许局域网访问并生成二维码。手机打开 QQ Bots Launcher，点“扫描二维码”即可配对。
6. 更细的步骤和常见问题在应用的“使用指南”里。

各组件默认端口：AstrBot 面板 6185，SnowLuma 面板 5099，OneBot 连接 6199，手机访问 8765。端口可以在设置中修改。

## 从源码构建

### 桌面端

环境：Python 3.13，Windows。

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r desktop\requirements-dev.txt
.venv\Scripts\python -m pytest desktop\tests -q

.venv\Scripts\python -m PyInstaller --noconfirm --clean `
  --distpath dist --workpath .build\pyinstaller `
  desktop\qq-bots-launcher.spec
```

构建产物在 `dist\QQ Bots Launcher\`，直接运行其中的 `QQ Bots Launcher.exe`。打包时会带上 `desktop\resources\bin\uv.exe`，所以不需要目标电脑预先安装 Python 或 uv。

开发时可以直接运行：

```powershell
.venv\Scripts\python desktop\main.py
```

安装器会下载固定版本的 AstrBot 安装包并核对 SHA-256。AstrBot 的依赖优先从清华 PyPI 镜像安装，失败后回退到官方 PyPI；也可以用环境变量 `QQBOTS_LAUNCHER_PYPI_INDEX` 指定自己的镜像地址。改变指南内容时，修改 `shared\guide.zh.json`，把同一份文件复制到 `desktop\resources\guide.zh.json` 和 `android\app\src\main\assets\guide.zh.json`。

### Android 客户端

环境：JDK 17 或以上，Android SDK Platform 35、Build-Tools 35。SDK 路径写在 `android\local.properties`（`sdk.dir=...`）或通过 `ANDROID_HOME` 指定。

```powershell
cd android
.\gradlew.bat assembleDebug
```

APK 位于 `android\app\build\outputs\apk\debug\app-debug.apk`。Gradle Wrapper 固定使用官方 Gradle 8.9 分发包，并带有 SHA-256 校验。如果网络无法访问 `services.gradle.org`，可以改用本机 Gradle 8.9 执行相同的任务，不要关闭校验。

要构建已签名的 release 包，先在项目之外准备自己的发布签名密钥，再设置下面几个环境变量。程序不会内置签名密钥，也不使用调试证书冒充正式签名。

```powershell
$env:QQBL_KEYSTORE_FILE = "D:\path\to\your-release.keystore"
$env:QQBL_KEYSTORE_PASSWORD = "..."
$env:QQBL_KEY_ALIAS = "..."
$env:QQBL_KEY_PASSWORD = "..."
.\gradlew.bat assembleRelease
```

没有设置这些变量时，Gradle 生成的是 `app-release-unsigned.apk`，不能直接安装。

### Windows 首次启动的提示

桌面端是可运行的 PyInstaller 打包程序，没有购买或申请受信任的 Authenticode 代码签名证书（证书要从证书颁发机构购买或通过受信任的签名服务申请）。从网络下载后再运行，Windows SmartScreen 或文件属性里的“此文件来自其他计算机”会拦一下，提示“未知发布者”或“Windows 已保护你的电脑”。这不是程序在申请管理员权限，程序清单里的权限级别是普通用户。

确认压缩包来自可信来源并核对 `SHA256SUMS.txt` 后，可以先在压缩包属性里勾选“解除锁定”，再解压运行；如果看到 SmartScreen，点“更多信息”→“仍要运行”。如果要彻底去掉这类提示，需要用自己的代码签名证书给 `QQ Bots Launcher.exe` 做 Authenticode 签名；自签名证书仍然会被系统视为不可信，提示不会消失。

## 目录结构

```text
qq-bots-launcher/
├─ desktop/                      Windows 桌面端
│  ├─ qqbl/                      业务模块（安装、连接、服务、手机服务、界面）
│  ├─ resources/                 图标、指南、uv 与许可证文本
│  ├─ tests/                     桌面端测试
│  └─ qq-bots-launcher.spec      PyInstaller 打包配置
├─ android/                      Android 客户端（Kotlin + Jetpack Compose）
├─ shared/                       桌面端与手机端共用的指南和应用图标
├─ docs/                         截图和架构说明
└─ release/                      本地打包好的成品与校验和（不提交到 Git）
```

## 安全设计

- 桌面端密码和进层面板凭据用 Windows DPAPI 保存；手机连接 token 只在手机端保存，桌面端只保存它的 SHA-256 摘要。
- 手机访问使用 HTTPS。桌面端生成自签名证书并持久化，配对二维码里带证书公钥指纹和一次性配对码。手机端校验证书指纹后才建立连接，不信任系统里其他根证书。
- 配对码 5 分钟内有效，只能成功使用一次，失败次数有限制。认证失败和配对请求另有频率限制。
- 手机服务只接受局域网、回环地址和链路本地地址的请求，关闭“允许局域网访问”后不会自动对外监听。
- Android 客户端关闭了备份和明文网络流量；会话 token 用 Android Keystore 的 AES-GCM 密钥加密后保存。
- 手机端没有配置编辑接口。服务按钮、日志、APK 下载都需要配对后获得的 Bearer token；没有 token 的请求只能看到错误。
- 日志和界面错误提示统一经过脱敏，不会显示凭据或服务返回的原始数据。
- SnowLuma 的许可边界被写进代码和界面：程序不下载、不解压、不代签许可协议。
- 页面上的服务状态探测放在后台线程，避免端口和进程检查卡住界面；同一时间只保留一个刷新任务，重复触发会在前一次完成后合并执行。

更完整的模块划分、手机接口和界面刷新说明见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)。

## 测试

桌面端测试覆盖配对、设备 token、DPAPI 密钥存储、证书固定信息、请求限速、配置连接回滚和 HTTP 服务认证。运行：

```powershell
.venv\Scripts\python -m pytest desktop\tests -q
```

Android 端目前完成了编译构建和 APK 元数据检查，尚未包含自动化 UI 测试。

## 已知限制

- GitHub 等公开发布时，建议把 `release/` 里的压缩包和 APK 放到 Releases，不要把包含签名密钥的文件和本地数据目录提交进仓库。
- 从源码直接构建的 release 包默认未签名，正式分发前需要用自己的密钥签名；调试包使用 Android 调试证书，适合本地安装测试。
- Gradle Wrapper 使用 Gradle 官方下载地址和 SHA-256 校验，在部分网络环境下可能下载超时。

## 许可

本项目代码使用 MIT License，详见 [LICENSE](LICENSE)。

## 第三方组件

分发桌面端时附带 Python 运行时、PySide6、cryptography、psutil、Pillow、qrcode、uv 和 PyInstaller 等第三方组件。AstrBot 由安装器在用户电脑上下载，SnowLuma 由用户自行下载，它们都不随本项目分发。各组件的许可证和随附文本见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
