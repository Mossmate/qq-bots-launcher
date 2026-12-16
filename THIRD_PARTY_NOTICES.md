# 第三方组件与许可证

这个仓库不包含 AstrBot、SnowLuma 或 ComfyUI 的源代码。AstrBot 由桌面端在安装时从 PyPI 下载；SnowLuma 由用户自行下载并同意其许可协议。

## 随桌面端分发的组件

以下组件会进入 Windows 发布包。对应许可证文本放在 `desktop/resources/licenses/`，并随发布包一起分发。

| 组件 | 版本 | 许可证 | 随附文本 |
| --- | --- | --- | --- |
| Python | 3.13（打包时） | PSF License Agreement v2 | `Python-LICENSE.txt` |
| PySide6 / shiboken6 | 6.8.3 | LGPL-3.0（另有 GPL、商业许可选项） | `LGPL-3.0.txt`、`PySide6-LicenseRef-Qt-Commercial.txt`、`PySide6-METADATA.txt`、`shiboken6-METADATA.txt` |
| Qt | 6.8（由 PySide6 带入） | LGPL-3.0 / Qt 商业许可 | `LGPL-3.0.txt` |
| cryptography | 45.0.4 | Apache-2.0 或 BSD-3-Clause | `cryptography-LICENSE.txt`、`cryptography-LICENSE-BSD.txt`、`Apache-2.0.txt` |
| psutil | 7.0.0 | BSD-3-Clause | `psutil-LICENSE.txt` |
| Pillow | 11.2.1 | HPND（Pillow License） | `Pillow-LICENSE.txt` |
| qrcode | 8.2 | BSD-3-Clause | `qrcode-LICENSE.txt` |
| uv | 0.12.5 | MIT 或 Apache-2.0 | `uv-LICENSE-MIT.txt`、`uv-LICENSE-APACHE.txt`、`Apache-2.0.txt` |
| PyInstaller | 6.14.2 | GPL-2.0，带 bootloader 例外 | `PyInstaller-COPYING.txt` |

PyInstaller 还会把 Python 标准库和上述包的部分模块打进可执行文件，它们分别受对应项目许可证约束。

## 安装时下载的组件

| 组件 | 版本 | 许可证 | 说明 |
| --- | --- | --- | --- |
| AstrBot | 4.29.4 | AGPL-3.0-or-later | 安装器从 PyPI 下载固定 wheel，不随发布包分发。用户需遵守 AGPL。 |
| Python 3.12（uv 管理的独立运行时） | 3.12.x | PSF License Agreement | 安装 AstrBot 时下载到用户选择的目录。 |

SnowLuma 采用来源可见、非商业使用的许可证（SnowLuma Source-Available Non-Commercial License），其分发和安装条款由 SnowLuma 项目自行规定。本项目不下载、不打包、不代用户接受该协议。

## Android 客户端

APK 中包含以下开源库，均为 Apache-2.0 许可（法律文本见 `desktop/resources/licenses/Apache-2.0.txt`）：

- AndroidX Core、AppCompat、Lifecycle、Activity、Compose、Material 3、Material Icons
- Kotlin 标准库、协程（kotlinx.coroutines）
- OkHttp
- ZXing Core 与 zxing-android-embedded

Android 应用中没有包含本项目的发布签名私钥。

## 本项目自身

本仓库没有为项目自身附带许可证文件，作者可以根据课程或发布需要再添加。
