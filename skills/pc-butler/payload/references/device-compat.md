# PC-Butler · 设备类型适配（机型矩阵 + 跨平台边界）

> 本文件承载"适配不同机型"的明细：如何识别机型、各机型能力差异、跨平台（macOS/iPad）边界说明，以及**笔记本合盖保活**的设计与权衡。主文件 `SKILL.md` 只放速查结论。

## 1. 设备类型识别

PC-Butler 当前执行宿主是 **Windows**（Win32 API / PowerShell / Python-ctypes）。识别维度：

| 维度 | 识别方式（Windows） | 含义 |
|------|--------------------|------|
| 操作系统 | `sys.platform` → `win32`；非 Windows 直接提示跨平台命令 | 决定能否执行本技能脚本 |
| 形态（台式/笔记本） | `wmic path Win32_ComputerSystem get PCSystemType`（2=Mobile/笔记本） | 是否有电池、是否有盖子 |
| 是否有电池 | `wmic path Win32_Battery get BatteryStatus` 有返回即存在 | 笔记本/平板才有的能力（电量、节能策略） |
| 是否有盖子 | 形态=笔记本 且 有电池 | 合盖策略才有意义 |

识别脚本：`scripts/lid_keepalive.py detect`（只读，不改任何设置）。

> 注：本沙箱环境将 `wmic`/`powercfg` 列入程序黑名单，故在测试通道里 detect 会显示 `None`；**在真实 Windows 机器上由 PowerShell/Python 直接执行时正常**。脚本已对读取失败做降级（返回 None 而非崩溃）。

## 2. 能力矩阵（按机型）

| 能力模块 | Windows 台式机 | Windows 笔记本 | macOS（文档化） | iPad / iPadOS |
|----------|:---:|:---:|:---:|:---:|
| 音量 / 静音 | ✅ | ✅ | ✅（osascript / CoreAudio） | ⚠️ 仅 App 内，无系统级 |
| 亮度调节 | ❌ 无内置屏（不适用） | ✅ 仅内置屏 | ✅（brightness 工具 / osascript） | ❌ 无外部控制 |
| 锁屏 / 熄屏 | ✅ | ✅ | ✅（osascript / pmset） | ✅ 自动锁定策略 |
| 截屏 | ✅ | ✅ | ✅（screencapture） | ⚠️ 仅 App 内 |
| 电量 / 电池 | ❌ | ✅ | ✅ | ⚠️ 仅系统显示 |
| 关机 / 重启 / 注销 | ✅ | ✅ | ✅（osascript / shutdown） | ❌ |
| 休眠 / 睡眠 | ✅（无盖也适用） | ✅ | ✅（pmset） | ✅ 自动 |
| **合盖保活（最低功耗）** | ❌ 无盖 | ✅（核心新能力） | ⚠️ clamshell 受限 | ❌ 无盖 / 无 OS 级保活 |
| 网络 / WiFi / 蓝牙 | ✅ | ✅ | ✅ | ⚠️ 仅 App 内 |
| 媒体控制 | ✅ | ✅ | ✅ | ⚠️ 仅 App 内 |

**结论速记**
- 台式机：无电池、无盖子 → 亮度/电量/合盖保活均不适用，其余同笔记本。
- 笔记本：全集能力 + 合盖保活是本次重点。
- macOS：命令链不同（`caffeinate`/`pmset`/`osascript`），本技能 Windows 脚本**不能**直接执行，仅作文档化指引；若技能未来在 Mac 宿主运行，需另写 Mac 版脚本。
- iPad：系统封闭，无 OS 级进程保活，跨 App 的后台执行由 iOS 后台模式管控，**不适用**；仅能建议"自动锁定=永不 / 引导式访问"做展陈类场景。

## 3. 笔记本合盖保活（核心新能力）

### 3.1 用户诉求
> 合上笔记本盖子时，仍让**某一个指定程序**以**最低功耗**持续运行（如下载、同步代理、本地服务、长时构建）。

### 3.2 实现路径（Windows）
两层**定向**处理，不动整机性能：

1. **合盖不睡眠**：把"关闭盖子"动作设为"不采取任何操作"
   - `powercfg /setacvalueindex SCHEME_CURRENT SUB_BUTTONS LIDACTION 0`
   - `powercfg /setdcvalueindex SCHEME_CURRENT SUB_BUTTONS LIDACTION 0`
   - `powercfg /setactive SCHEME_CURRENT`
   - `LIDACTION` 取值：0=不采取任何操作，1=睡眠，2=休眠，3=关机。脚本**自动备份原值**到 `lid_state.json`，`disable` 时还原。
2. **目标进程最低功耗**：
   - `SetPriorityClass(pid, IDLE_PRIORITY_CLASS)` → 最低调度优先级
   - `SetProcessAffinityMask(pid, 1)` → 绑定单核，限制其占用的 CPU 资源
   - 这两步**不需要 admin**，但需对目标进程有 `PROCESS_*_INFORMATION` 权限（自己的进程可改；系统进程可能拒绝，会如实报错）。

### 3.3 用法
```
<PY> <SKILL_DIR>\scripts\lid_keepalive.py detect            # 识别机型/电池/合盖当前值
<PY> <SKILL_DIR>\scripts\lid_keepalive.py list              # 列出进程供挑选
<PY> <SKILL_DIR>\scripts\lid_keepalive.py enable --name xxx.exe   # 合盖不睡 + 目标降功耗
<PY> <SKILL_DIR>\scripts\lid_keepalive.py enable --pid 1234
<PY> <SKILL_DIR>\scripts\lid_keepalive.py disable           # 还原合盖行为（重要）
<PY> <SKILL_DIR>\scripts\lid_keepalive.py status            # 查看当前合盖值/是否激活
```
- **权限**：改电源策略（`powercfg`）需**管理员** shell；若非管理员，`powercfg` 失败但进程降功耗仍会执行并提示。
- 改完务必 `disable` 还原，否则合盖永不睡眠（机器一直开机、可能发热/耗电）。

### 3.4 权衡（务必告知用户）
- 合盖=不睡眠 → 笔记本**持续开机**，即使插电也会发热、掉电比睡眠快。这是"保活"的必然代价。
- 进程降为 IDLE + 单核，是**单进程**最轻量做法；**不会**全局降频（全局节流需切"节能"电源计划，会影响整机，非本次诉求）。
- 若需更深节流：可手动切到"节能"电源计划（全局），但属整机行为，脚本不默认做。

## 4. 跨平台命令速查（非 Windows 宿主时使用）

**macOS**
- 防睡眠（指定进程存活期间）：`caffeinate -s -w <pid>`（`-i` 防空闲睡眠）
- 进程最低调度优先级：`renice 20 -p <pid>`
- 锁屏：`"/System/Library/CoreServices/Menu Extras/User.menu/Contents/Resources/CGSession" -suspend` 或 `osascript -e 'tell application "System Events" to keystroke "q" using {control down, command down}'`
- 截屏：`screencapture -x ~/Desktop/shot.png`
- 亮度：`brightness 0.5`（需第三方小工具）或 `osascript` 调 CoreGraphics
- ⚠️ macOS 合盖睡眠多为硬件行为（clamshell 模式需外接显示+供电），`caffeinate` 防的是空闲睡眠，未必能阻止合盖睡眠。

**iPad / iPadOS**
- 无盖子、无 OS 级后台进程保活；跨 App 长时间运行由 iOS 后台模式（音频/定位/VoIP 等）管控。
- 展陈/值守类场景可用：**设置 → 显示与亮度 → 自动锁定 = 永不** + **引导式访问（Guided Access）**锁住单 App。
- 本技能**不**提供 iPad 系统级控制。

## 5. 安全与边界
- 本技能所有电源/合盖操作都**留撤销路径**（`disable` 还原合盖原值；`power_helper.py cancel` 撤销关机）。
- 合盖保活是**持久性电源策略变更**，执行前必须提示用户"合盖将不再睡眠"，执行后提示记得 `disable`。
- 不碰任何删除类操作，不写用户个人路径（状态文件仅存于技能目录内）。
