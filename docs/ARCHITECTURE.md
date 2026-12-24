# 架构说明

## 目标与边界

这个项目要解决的是流程问题：在一台没有配置过机器人环境的 Windows 电脑上，准备 AstrBot 和 SnowLuma，让两个服务跑起来，并且用手机查看和操作它们。

它不承担机器人内容管理。AstrBot 的人格、插件、模型配置，SnowLuma 的账号和 QQ 设置，都留在原程序自己的面板里。这样做的原因有两个：一是手机端权限面收得更小，泄露一个 token 不至于改到模型配置；二是避免把大量私人配置原样显示在另一个界面上。

## 模块

### 桌面端（`desktop/qqbl/`）

| 模块 | 职责 |
| --- | --- |
| `app_state.py` | 协调设置、服务、安装、连接配置、手机服务、配对和主题。界面与本地接口都调用这一层。 |
| `store.py` | 读写启动器自己的设置文件，并把密码类数据交给 DPAPI 加密保存。 |
| `security.py` | DPAPI 封装、随机凭据、TLS 证书生成与证书指纹计算。 |
| `installer.py` | 用 uv 安装托管的 Python 3.12，在隔离目录安装固定版本 AstrBot；识别已有的 AstrBot 和 SnowLuma 目录，读取 SnowLuma 自己记录的协议确认和改密状态。 |
| `connector.py` | 生成 OneBot 凭据，把 AstrBot 的 `aiocqhttp` 接入和 SnowLuma 的 WebSocket 客户端配置对应起来。写文件前停服务，失败时回滚。 |
| `services.py` | 启动子进程、健康检查、端口占用判断、PID/内存/运行时长和日志尾部。区分自己启动的进程和外部进程。 |
| `pairing.py` / `devices.py` | 一次性配对会话、二维码内容解析与生成、设备 token 校验、设备撤销。 |
| `server.py` / `limiter.py` | 手机访问用的 HTTPS 服务、认证、限速、下载 APK 和动作接口。 |
| `redaction.py` | 对错误消息和日志做动态脱敏，包括生成的凭据模式。 |
| `ui/` | PySide6 窗口、页面、通用控件和主题。主题包含浅色、深色和暗红。 |

### Android 客户端（`android/app/src/main/java/com/qqbots/launcher/`）

| 文件 | 职责 |
| --- | --- |
| `data/SecureStore.kt` | 用 Android Keystore 的 AES-GCM 密钥加密保存地址、token 和设备名。 |
| `data/QrPayload.kt` | 解析电脑端生成的 `qqbl://pair` 配对内容。 |
| `net/ApiClient.kt` | HTTPS 请求、公钥指纹校验、Bearer token、状态/动作/日志/下载接口。 |
| `data/UpdateApk.kt` | 下载安装包并检查包名、签名证书和版本号是否允许覆盖安装。 |
| `LauncherViewModel.kt` | 页面状态、轮询、配对、服务操作、日志、更新和错误提示。 |
| `ui/` | 服务、设置、指南页面和引导页。API 中没有配置编辑入口。 |

## 主要流程

### 安装 AstrBot

`AppState.install_astrbot` 调用 `AstrBotInstaller.install`：

1. 用随程序分发的 uv 在目标目录安装 Python 3.12 到 `python\`。
2. 在 `venv\` 创建独立环境。
3. 下载固定版本的 `astrbot-4.29.4-py3-none-any.whl` 并核对 SHA-256；依赖优先走清华 PyPI 镜像，失败后回退官方 PyPI，可用 `QQBOTS_LAUNCHER_PYPI_INDEX` 覆盖。
4. 用固定版本的 wheel 安装依赖，执行 `astrbot init -y`。
5. 随机生成面板密码，写入 AstrBot 配置的 PBKDF2 哈希，清掉“首次登录必须改密”标记，再把用户名和密码用 DPAPI 保存。

安装过程可以取消。未完成的目录会由安装器清理。

### SnowLuma 首次设置

SnowLuma 的协议确认不能由启动器代做，所以这里只做检测和引导，不下载、不解压、也不会替用户勾选同意。

- `inspect_snowluma` 检查目录里的 `node.exe` 和 `index.mjs`，再读取 SnowLuma 自己写入的 `config/consent.json` 与 `config/webui.json`。它不要求 `config/onebot.json` 存在：这个文件通常要等用户在 SnowLuma 面板里登录 QQ 后才生成。
- 根据这两个配置，首次设置分成“还没有同意协议”“已经同意但还需要改密码”“首次设置完成但尚未导入”“准备就绪”几个阶段。用户在启动器外面启动 SnowLuma 并完成一部分设置后，页面刷新也能读到最新结果。
- “启动 SnowLuma 并打开网页”用 `services.start("snowluma", setup_mode=True)` 启动。这个模式不会设置或继承 `SNOWLUMA_ACCEPT_EULA`、`SNOWLUMA_ACCEPT_PRIVACY`，协议只能在 SnowLuma 网页里由用户自己同意；普通启动仍要求启动器已确认协议。
- 如果检测到 SnowLuma 正在外部运行且尚未准备就绪，页面会在本次运行中打开一次它的网页。日志只在用户点击“打开日志文件夹”时由系统文件管理器打开，程序本身不读取日志内容。
- “完成并导入”只读取上述配置，不停止 SnowLuma，也不修改它。SnowLuma 停在运行中时同样可以导入。

### 连接配置

连接配置只做一件小事：让 AstrBot 等得到 SnowLuma 的消息，让 SnowLuma 知道该把消息送到哪里。

- AstrBot 的 `data/cmd_config.json` 中，找到或新增 type 为 `aiocqhttp` 的平台接入，设置回环监听、6199 端口和一个随机 token。
- SnowLuma 的 `config/onebot.json`、各账号的 `onebot_<uin>.json` 快照和覆盖文件中，找到或新增指向 AstrBot 的 WebSocket 客户端，使用同一个地址和 token。账号快照在没有全局文件时也会被处理；状态检测按 SnowLuma 的规则，优先看每个账号自己的快照。这个配置通常要在 SnowLuma 面板里登录 QQ 后才生成；缺少时连接配置会先提示这一步，而不会先停掉服务再报错。
- 写入前如果服务正在运行，程序先停掉服务；外部启动的进程需要用户确认。写入前保存旧内容，失败时恢复并重新启动原服务。成功后再启动服务。

### 手机连接

- 桌面端打开手机服务后监听 8765 端口并加载持久化的自签名证书。
- 生成配对时，程序生成随机配对码，把 `https://地址:端口`、证书公钥指纹和配对码编码到二维码，并设 5 分钟有效期。
- 手机扫码后先校验证书指纹，再 POST 配对码换取设备 token。token 只返回一次，桌面端只存它的 SHA-256 摘要。
- 后续请求用 Bearer token 认证。服务只接受局域网、回环和链路本地来源，认证失败和配对尝试都计入限速。

## 手机 API

所有接口都走 HTTPS，并要求设备 token，配对接口除外。

| 方法与路径 | 用途 |
| --- | --- |
| `POST /api/v1/pair` | 使用一次性配对码换取设备 token |
| `GET /api/v1/info` | 主机名、版本等基本信息 |
| `GET /api/v1/services` | 两个服务的快照 |
| `POST /api/v1/services/{kind}/start\|stop\|restart` | 控制服务；外部进程需要额外确认参数 |
| `GET /api/v1/services/{kind}/logs?tail=N` | 最近日志 |
| `GET /api/v1/apk` | 下载电脑端配置的手机安装包 |

接口返回统一格式的 JSON 错误，不返回服务本机路径等内部信息。手机端没有配置编辑、文件浏览或任意命令执行接口。

## 安全设计与实现取舍

下面这些设计用于减少凭据泄露和误操作：

- 源码里不写默认凭据或固定路径；安装生成的 AstrBot 面板密码每次不同，并由 DPAPI 保存。
- 手机连接使用 HTTPS。证书绑定到二维码携带的公钥指纹，不依赖系统根证书，避免局域网中间人替换证书。
- 配对码有时效限制，只能成功使用一次；失败次数和请求频率都有限制。
- 设备 token 桌面端只保留摘要。Android 使用 Keystore 的 AES-GCM 存储，关闭 `allowBackup` 和明文流量。
- 手机端只暴露服务操作、状态、日志和安装包下载，不提供任意配置读写。
- 手机更新先核对 APK 签名证书与当前安装一致、版本号确实更高，再交给系统安装。
- 服务的外部进程和托管进程分开记录，停止或重启外部进程前要求确认，避免把用户自己开的程序当成启动器子进程处理。
- 安装包和下载内容都经过固定地址或哈希校验；网页链接在系统浏览器打开，不由程序抓取和解析。

## 界面刷新

服务状态需要检查端口和进程，本机上单次可能耗费数百毫秒。窗口不再在进入页面或每秒轮询时直接做这些检查，而是由 `ServicesPage` 和 `SetupPage` 把 `service_snapshot()`、`setup_overview()` 放进 `QThreadPool` 执行，结果回到 GUI 线程后再更新控件。两个页面各有 `_refreshing` 和 `_refresh_pending` 标记，同一时间最多一个后台刷新，刷新期间的触发会合并到下一次。状态徽章、提示条和说明文字只在内容变化时改属性、重新应用样式，避免每秒重复构造样式。窗口启动时判断初始页面以及自动启动服务时，也改成读取设置判断是否已就绪，再在后台执行操作。

实测中，一次包含端口探测的状态读取约 700ms；改成后台刷新后，在“启动管理”和“安装与配置”停留 2.4 秒，16ms 心跳定时器的最大间隔为 17.7ms，没有超过 100ms 的停顿。

## 测试范围

`desktop/tests/` 中的 40 个测试覆盖：

- 推送式配对码、二维码和一次性设备 token；
- AstrBot 依赖软件源的镜像优先和官方回退顺序；
- DPAPI 存储和 TLS 证书指纹；
- 错误信息与日志脱敏；
- 请求限速；
- SnowLuma 首次设置阶段检测、不依赖 onebot.json 的识别、目录切换、运行中的只读导入和 setup mode 启动参数；
- 连接配置写入、回滚，以及账号级快照（无全局 `onebot.json`）和 Overlay 文件处理；
- HTTPS 服务认证、接口权限和错误码。

Android 端在本地构建出 debug 包和未签名的 release 包，并用 `aapt` 检查了包名、权限、SDK 版本、导出 activity 和备份/明文流量设置；没有可用的真机或模拟器，因此未做设备端自动化测试。
