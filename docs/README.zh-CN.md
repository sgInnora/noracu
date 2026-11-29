# noracu

**运行在本机的 MCP server，让 Claude Desktop、Claude Code、Cursor 或任意 stdio MCP 客户端操作 macOS 应用和浏览器。你在用键盘或鼠标时它不发送 Mac 输入，并报告每次输入是否送达。**

无需 API key，无遥测。iPhone 层为实验性，默认关闭。
需要 Node.js 20+；Mac 层需要 macOS 15+，浏览器层在 Playwright 能运行的系统上都能用。
在一台 macOS 27.2 的 Apple 芯片 Mac 上测试，另在 macOS 26.7.1 上做过安装和读取测试（[详情](known-issues.md#where-it-was-tested)）。

[English](../README.md) · 简体中文。除本页外，链接到的文档目前为英文。

[![npm](https://img.shields.io/npm/v/noracu.svg)](https://www.npmjs.com/package/noracu)
[![node](https://img.shields.io/badge/node-%3E%3D20-brightgreen.svg)](https://nodejs.org)
[![license](https://img.shields.io/badge/license-MIT-blue.svg)](../LICENSE)
[![sgInnora/noracu MCP server](https://glama.ai/mcp/servers/sgInnora/noracu/badges/score.svg)](https://glama.ai/mcp/servers/sgInnora/noracu)

![noracu 演示](https://github.com/sgInnora/noracu/releases/download/v0.3.3/noracu-demo.gif)

*在 noracu 独立的浏览器配置目录里，代理从本地演示页读出一个数字，输入到一个新的「文本编辑」文档；你移动鼠标时，Mac 输入返回 `user_active`，在你停下之前什么也不输入。*

## 它做什么

- **Mac：** 20 个 `mac_*` 工具通过 Accessibility API 读取和操作应用；需要真实指针或键盘的点击、拖拽和按键用 `cliclick` 发送。
- **浏览器：** 13 个 `browser_*` 工具用独立的浏览器配置目录驱动 Playwright；手动开启后也可以在你自己的 Chrome 里工作。
- **iPhone（实验性，默认关闭）：** 通过「iPhone 镜像」（`phone_*`），或手机上的 Xcode UI 测试 runner（`ios_*`），见 [iphone.md](iphone.md)。

先观察一个应用或页面，再按这次观察给出的 `element_index`（快照元素编号）操作元素。编号有效期 30 秒，操作前会再核对一次。
每次输入都报告 `delivered_verified`、`delivered_unverified`、`not_delivered` 或 `unknown`，以及 `retry=safe` 或 `retry=unsafe`。

## 快速开始

### 1. 安装

装在一个你会保留的目录里（noracu 不运行任何安装脚本）：

```bash
npm install noracu
brew install cliclick   # 需要真实指针或键盘的点击、拖拽和按键要用
npx noracu doctor       # 检查这台 Mac，并打印你的客户端配置
```

### 2. 配置 MCP 客户端

粘贴 `noracu doctor` 打印出的内容：Claude Code 用的是一条 `claude mcp add` 命令，Claude Desktop 或 Cursor 用的是一段 JSON，里面是这台 Mac 上的绝对路径。完全退出客户端（菜单栏图标也要退出）再重新打开。手写配置见 [troubleshooting.md](troubleshooting.md#configure-a-client-by-hand)。

### 3. 授予 macOS 权限

在「系统设置 → 隐私与安全」里打开 **辅助功能** 和 **录屏与系统录音**（macOS 27 上是 **Device Control and Data Access**），给实际运行 noracu 的程序：用 Claude Desktop 时是你配置里的 `node`（Claude Desktop 把每个 server 作为单独的进程启动）；用 Cursor 时是 Cursor；用 Claude Code 时是终端。然后退出并重新打开客户端。`mac_status` 会报告这两项权限，缺哪项时说明该给谁打开，也报告有没有找到 `cliclick`。

### 4. 试一下

试试这三句：

- 「调用 noracu 的 mac_status，告诉我还缺什么。」
- 「用 noracu 读取最前面的访达窗口，列出里面有什么。」
- 「用 noracu 在浏览器里打开 example.com，告诉我页面上写了什么。」第一次启动会下载 Chromium，可能返回 `browser_installing`；过一分钟再问。

## 它怎么做

- **过期的目标和被挡住的物理点击什么也不发。** 过期或变了的 `element_index` 返回 `element_no_longer_valid`；Mac 上对被挡住的目标做物理点击或拖拽返回 `occluded`。两种情况都什么也没发送。
- **重复调用前先看 `retry`。** `retry=safe` 表示重复这次调用是安全的；`retry=unsafe` 时，输入可能已经部分或全部发出，先重新观察。
- **Mac 前的人优先。** 如果最近 2 秒内用过键盘或鼠标，`mac_*` 输入（以及实验性、默认关闭的「iPhone 镜像」`phone_*` 输入）会再等这 2 秒一次；如果你还在用，就返回 `user_active`，什么也不发送。`browser_*` 和 `ios_*` 输入不等待。`NORACU_USER_IDLE_S=0` 关闭等待。
- **只读模式。** `NORACU_READ_ONLY=1` 拒绝所有输入、`browser_tabs`，以及剪贴板和通知的读取；独立浏览器的 `browser_launch` 和 `browser_navigate` 仍然可用，所以页面照样会加载。
- **停止文件。** 只要 `NORACU_STOP_FILE` 指定的文件存在，每个输入工具（包括浏览器的）都返回 `user_stopped`，什么也不发送；删掉这个文件即可恢复。
- **默认拒绝常见的终端和 IDE。** 发给它们（终端，以及内置终端的 IDE）的输入返回 `input_denied`；`NORACU_DENY_APPS` 改这个拒绝名单，`NORACU_APPROVAL_FILE` 增加 allow / ask / deny 规则（`approval_required`）。
- **页面脚本和 `file://` 默认关闭。** 没有 `NORACU_ENABLE_EVAL=1` 时，`browser_evaluate` 返回 `eval_disabled`；`file://` 页面需要 `NORACU_ALLOW_FILE_URL=1`。
- **一次读取可能设置一个标志。** `mac_ax_state` 和 `mac_find` 会尝试在 Electron 和 Chromium 应用上设置 `AXManualAccessibility`，让它们的页面出现在树里（Google Chrome 不接受）；`web_accessibility: false` 或只读模式下不设置。
- **本地运行，无遥测。** 运行时，noracu 自己不发起任何网络连接，只有 Playwright 一次性下载 Chromium 例外（`NORACU_DISABLE_AUTO_INSTALL=1` 关闭）。页面会发起它们自己的连接；你的 MCP 客户端会把工具结果（包括文字和截图）发给它的模型。

## 它防不住什么

- **欺骗性的内容。** 屏幕文字、辅助功能标签、OCR 和网页内容原样交给你的模型；noracu 不识别提示注入或伪造的对话框。先用 `NORACU_READ_ONLY=1`，并保持客户端的确认提示打开。
- **没有沙箱，不遮挡屏幕内容。** noracu 以你的 MCP 客户端的权限，在已登录的应用里操作；屏幕上可见的密码、验证码和通知横幅都会交给模型；macOS 的隐私授权和管理员对话框不会被识别；noracu 不限制宿主应用自己的 shell 或文件工具。
- **你可能看不到的操作。** Accessibility 动作和后台点击不移动指针（`NORACU_NO_BGPOST=1` 关闭后台点击）；Electron 和 Chromium 应用里的物理点击会移动真实指针，除非通过 `cdp_port` 驱动（[usage.md](usage.md#electron-over-devtools)）。
- **应用规则只管输入。** 拒绝名单和审批文件不阻止 `mac_app` 启动、激活或退出应用（`cdp_port` 启动除外），也不阻止 `mac_window` 移动窗口。
- **iPhone 层（实验性，默认关闭）。** 手机上显示的内容（通知、消息、验证码）会交给模型；有些 iOS 应用会把「iPhone 镜像」的每次截取当作截屏；XCUITest 需要手机处于解锁状态。见 [iphone.md](iphone.md)。

每个默认值和开关、[威胁模型](../SECURITY.md#threat-model)和私下报告漏洞的方式见 [SECURITY.md](../SECURITY.md)；已知限制见 [known-issues.md](known-issues.md)。

## 不做什么

- 不内置模型：noracu 观察和操作，决定由你的 MCP 客户端做。
- 没有 Windows 或 Linux 桌面层。
- 没有托管服务，不需要账号。
- 没有 shell 工具。

## 文档

- [usage.md](usage.md)：操作示例、环境变量、错误参考
- [tools.md](tools.md)：每个工具和参数，由 server 生成
- [troubleshooting.md](troubleshooting.md)：手写配置、升级、权限问题
- [iphone.md](iphone.md)：实验性、默认关闭的 iPhone 后端的设置与限制
- [known-issues.md](known-issues.md)：已知限制，以及尚未在真机上复测的改动
- [apps.md](apps.md)：noracu 跑过的应用，以及如何报告新的应用
- [architecture.md](architecture.md)：server、Mac 引擎和驱动如何组合
- [SECURITY.md](../SECURITY.md)：默认值、开关、威胁模型、私下报告漏洞

## 路线图

正在考虑的方向，不是承诺：

- 浏览器动作：`hover`、`set_value`、`wait_for`。
- 更小的 Mac 观察结果：按需返回元素位置，更短的动作列表。
- 不切换桌面就读取另一个桌面空间里的窗口。
- 当菜单栏时钟不对辅助功能开放时，也能打开通知中心的历史。
- 「iPhone 镜像」（实验性，默认关闭）：在 OCR 区域上提供 `element_index`，点击前再核对文字。

## 维护

一人维护，没有响应时限保证。有用的报告包含 `npx noracu doctor` 的摘要行、工具名和确切步骤：
[报告问题](https://github.com/sgInnora/noracu/issues/new?template=bug.yml) 或
[报告应用或网站](https://github.com/sgInnora/noracu/issues/new?template=app-report.yml)，不需要克隆仓库。
安全问题请私下报告（[方法](../SECURITY.md#reporting-a-vulnerability)）。

## 许可证

MIT，见 [LICENSE](../LICENSE)。
