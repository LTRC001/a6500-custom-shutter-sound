# A6500 自定义快门音

在索尼 **ILCE-6500（A6500）** 上，为机械快门和电子/静音快门播放自定义提示音。声音在真正拍摄时触发、连拍逐帧响起，换音效只需替换相机上的一个文件。

> **状态**：v3 可换音效版已在 ILCE-6500（固件 v1.06）真机验证：机械单张、电子/静音单张、连拍三项均通过。
>
> **性质**：面向逆向工程与个人设备互操作的研究项目；不是 Sony 官方固件，不包含 Sony 固件镜像、厂商音频或越狱工具。
>
> **仓库范围**：这里只分发可公开的源码、文档、安装/挂载脚本、构建/回归测试和音频转换工具，**不包含** Sony 固件与固件库、`libgcc_s.so.1` 构建模板、原厂/提取音频、已编译的 hook DSO，也**不包含 ADB/Telnet 部署脚本和逆向分析脚本**。要自行构建、复核或继续分析，请先用你自己的设备准备所需文件；详见[“未随仓库分发的文件与脚本”](#未随仓库分发的文件与脚本请先读)。
>
> **许可**：本项目原创代码与文档采用 [PolyForm Noncommercial License 1.0.0](LICENSE)，允许非商业用途的使用、修改和再分发，**禁止商业用途**；详见[“许可”](#许可)一节。该许可不是 OSI 定义的开源许可，Sony 相关素材不在授权范围内。

## 特性

- **逐帧触发**：使用拍摄管线的逐帧事件 `0x3100850b` 触发，不再使用 S2 全按事件 `0x15010032`（后者会在对焦/曝光前响，且一次连拍只触发一次）。
- **两种快门都支持**：机械快门与电子/静音快门均能播放自定义提示音。
- **单张、连拍都正确**：每次拍摄响一次；连拍时每帧响一次。
- **一个文件换音效**：v3 的 hook 不内嵌音频；只需替换 `/setting/sounds/custom_shutter.bin`，无需重建或重装 hook。
- **非破坏式**：原厂 `/usr/share/avsystemsound/` 文件从不被改写，使用 bind mount 覆盖；移除 preload、脚本和 `/setting/sounds` 后重启即可恢复原厂声音。

## 已知副作用与限制

- 自定义音通过 **WPS Push** 提示音槽播放，因此 **WPS Push 提示音会变成快门音**。WPS Connect、WPS PBC 保持原厂声音。
- 仅在 **ILCE-6500 固件 v1.06** 上验证。内部地址与事件 ID 都是版本相关的，**不要**直接用于其他机型或固件版本。
- 需要相机已具备修改 `/setting` 的 root/Telnet 环境（例如通过 OpenMemories-Tweak 启用 p 模式）；本项目不包含越狱或解锁步骤。
- 连拍的所有驱动模式与最高速度尚未做完整矩阵测试。当前已验证的连拍行为是“每实际拍摄一帧响一次”。
- 机内菜单切换音效、扫描 SD 卡选音等 UI 功能 **尚未实现**；当前换音效是在电脑上准备 `.bin` 后覆盖相机上的单个文件。
- 当前样本是 A1 Kasha 快门音（2,368 B / 74 帧，约 95.6 ms）；更长的音效会延长响应，连拍时相邻声音也会叠加。

## 版本演进

| 版本 | 触发方式 | 播放通道 | 换音效方式 | 状态 |
|---|---|---|---|---|
| v1 | `0x3100850b` 逐帧事件 | 公共 `beepPlay(0x33)` → 内部 `WPS_Connect (0x32)` | 音效内嵌在 hook 中，改音需重建/重装 | 历史回退版；WPS Connect 提示音会变成快门音 |
| v2 | `0x3100850b` | 尝试自定义 beeplist + 未使用的 `RING_CW` 槽 | 多文件、需自定义 beeplist | 实验版，**未采用**，不建议使用 |
| **v3（当前）** | `0x3100850b` 逐帧事件 | 公共 `beepPlay(0x35)` → 内部 `WPS_Push (0x34)` | 只替换 `/setting/sounds/custom_shutter.bin` | **已真机验收**；仅 WPS Push 提示音受影响 |

## 工作原理

### 1. 触发：从按键事件改为逐帧拍摄事件

早期版本在 `EventManager::push` 收到 S2 全按事件 `0x15010032` 时直接响铃。实测 trace 显示这只代表“按键已到底”，一次连拍中也只会出现一次。

改为监听 `0x3100850b`：它由静照记录模型 `ModelScalarStillRecPatch` 关注，在每次实际拍摄周期中恰好出现一次。以下是一份真机 trace 中两次单张、两次连拍（每次 3 帧）的数据（单位：秒，相对 trace 起点）：

| 操作 | S2 全按 `0x15010032` | 逐帧事件 `0x3100850b` 的时刻 | 相对 S2 |
|---|---|---|---|
| 单张 1 | 51.676 | 51.744 | +68 ms |
| 连拍 1（3 帧） | 57.477 | 57.553 / 57.893 / 58.233 | +76 / +416 / +756 ms |
| 单张 2 | 72.298 | 72.355 | +57 ms |
| 连拍 2（3 帧） | 96.160 | 96.293 / 96.633 / 97.013 | +133 / +473 / +853 ms |

两次单张加两次 3 帧连拍一共 8 帧，`0x3100850b` 正好出现 8 次。改用它作为触发点后，机主实测单张、静音快门、连拍时机均正常；后续事件 `0x31008612` 出现得更晚（约晚 20–50 ms），因此选择更早的 `0x3100850b`。

### 2. 声音通道：`beepPlay(0x35)` → `WPS_Push`

A6500 的 `AppWidgetBase::beepPlay(int)` 使用 1-based 的公共 ID。`ModelBeep` 会先把它减 1，再送入内部 `ObjSystemSound` 的 `SoundTable`：

```text
EventManager::push
  └─ event id == 0x3100850b
        └─ AppWidgetBase::beepPlay(0x35)
              └─ ModelBeep 映射：0x35 → 0x34
                    └─ SoundTable / BEEP_ID_SND_WPS_PUSH
                          └─ /usr/share/avsystemsound/Dslr_Emnt_WPS_Push.bin
                                      ↑ bind mount 覆盖
                            /setting/sounds/custom_shutter.bin
```

开发过程中确认过：旧方案传公共 `0x32` 时，实际播放的是内部 `0x31` 的 `Wifi_Toggle_Off`，而不是 `WPS_Connect`；传公共 `0x33` 才会播 `WPS_Connect`。在本机上经该 API 调用 PIN 快门通道（KA/SHA/KASHA）未发出声音，因此最终使用 APP 通道的 WPS Push 槽作为自定义音的载体。

### 3. Hook 的加载方式

运行时文件：

| 路径 | 作用 |
|---|---|
| `/setting/liba6500sound_hook.so` | 自行构建并追加了 `EventManager::push` 导出符号的 preload DSO |
| `/setting/early_mount.sh` | 将 `/setting/sounds/custom_shutter.bin` bind-mount 到 `Dslr_Emnt_WPS_Push.bin` |
| `/setting/sounds/custom_shutter.bin` | 唯一需要替换的声音文件 |
| `/setting/mode/dmode` | `3p` |
| `/setting/mode/preload` | `/setting/liba6500sound_hook.so$(/bin/sh /setting/early_mount.sh >/dev/null 2>&1)` |
| `/tmp/ssnd.log` | hook 的 init 写入 `loaded`，用于确认 preload 执行过 |

`preload` 中 `/setting/liba6500sound_hook.so$(...)` 的写法利用 bootin 对命令替换的解析：先执行 `early_mount.sh` 挂载声音，再把 `/setting/liba6500sound_hook.so` 作为库预加载。在 `libObj.so` 加载后，hook 从 `/proc/self/maps` 找到其基址并缓存，随后导出 `EventManager::push(Event*, bool)`：先转发原函数，再判断事件 ID 是否为 `0x3100850b`，是则调用 `AppWidgetBase::beepPlay(0x35)`。

v3 的 DSO 不内嵌音频，也不主动挂载多个声音槽；init 只写入 `/tmp/ssnd.log` 并调用模板原 init。

### 4. 关键地址（仅 ILCE-6500 / v1.06）

| 对象 | 地址/值 |
|---|---|
| `libObj.so` 中 `EventManager::push`（Thumb） | `0x831861` |
| `libObj.so` 中 `AppWidgetBase::beepPlay`（Thumb） | `0x3750e9` |
| 公共 ID `0x35` → 内部 ID | `0x34`（`WPS_Push`） |
| 逐帧捕获事件 | `0x3100850b` |
| S2 全按事件（不再使用） | `0x15010032` |

这些值随固件版本变化；在其他版本上使用前必须重新分析验证。

## 文件与校验值

v3 核心文件指纹：

| 文件 | 大小 | MD5 |
|---|---:|---|
| `liba6500sound_hook.so`（构建产物） | 278,892 B | `3C6FA4C9288B03B485A224063158921B` |
| `early_mount.sh` | 307 B | `CDFC6BF6FC78B7777888E1CFA743D093` |
| `install_v3.sh` | 1,349 B | `833BB44C305AE8CF5A230CBE1FD5E7E2` |
| A1 Kasha 样本 `custom_shutter.bin` | 2,368 B | `4EE006597480D3EAED1E888C556DCB4D` |

> **注意不要混用旧验收版校验值**：上表的 `install_v3.sh` 是**公开仓库版**（1,349 B，MD5 `833BB44C305AE8CF5A230CBE1FD5E7E2`），相对真机验收版增加了暂存文件预检和创建 `/setting/sounds`。`07_v3_可换音效版_已在相机上验证` 归档和早期压缩包里的原始验收版是 **1,123 B，MD5 `D6ABD312287099C709F558134EB59F48`**（纯 LF，不是换行符差异）；请不要拿旧版的哈希去核对公开仓库里的文件，反之亦然。当前公开目录及其压缩包内的文件与本表一致。
>
> 本仓库因版权原因**不包含**：Sony 固件镜像、`libgcc_s.so.1` 构建模板、原厂/提取的音效二进制，以及已编译的 hook DSO。表中哈希用于在自备合法素材构建后核对产物；A1 样本仅用于说明已验证音色。
>
> 本仓库也**没有集成**部署脚本和逆向分析脚本；源码、文档本身足以阅读和理解原理，如需自行构建或复核，请看下一节。
>
> 说明：其余文件与真机验收时一致；`install_v3.sh` 在验收版基础上仅增加了暂存文件预检和 `/setting/sounds` 目录创建（本地 shell mock 测试通过），尚未在相机上重新执行。

### 未随仓库分发的文件与脚本（请先读）

这份仓库按“可公开、可审查”的方式整理，没有把完整工具链全部塞进来。下面这些内容需要使用者用自己的设备或合法获取的官方固件自行准备。

**1. 没有集成的脚本**

- **PC 端部署脚本**：ADB 推送/拉取封装、Telnet 命令封装、等待相机重连、进程/内存读取（campeek）等辅助脚本未提供。
- **逆向分析脚本**：固件库反汇编、符号与字符串扫描、事件 ID 常量定位、运行时 vtable/内存转储、旧版事件 trace 分析等脚本未提供。
- 仓库只包含相机端 `install_v3.sh`、`early_mount.sh`，构建/测试脚本 `build_hook.py`、`build_template.py`、`test_hook_unicorn.py`，以及音频工具 `sds_codec.py`。安装章节已经给出所需的 `adb` 与 root Telnet 命令，可以手动执行或按自己的流程封装。

**2. 需要自备的 Sony 原版文件**

| 用途 | 需要自备的文件 | 说明 |
|---|---|---|
| 重新构建 hook | `libgcc_s.so.1` 模板 | 必须来自你自有的 ILCE-6500 **固件 v1.06**；本机验证用模板为 252,717 B、MD5 `515D5C5B793F61A0C60B6B9FBD3625DF`。缺少它时 `build_hook.py` 无法生成 DSO，仓库不提供替代模板。 |
| 复核静态分析 / 继续逆向 | `libObj.so`、`viewUnified2.so`、`libScalarDaemon.so`、`libmpr.so`、`libmprctrl.so` 等固件库 | 请从你自己合法获取的 A6500 v1.06 固件中提取。仓库不分发这些库，也不提供配套的反汇编脚本；README 中的地址、事件 ID 和调用链可作为独立验证的起点。 |
| 恢复原厂提示音 / 做听感对比 | 原厂 `avsystemsound` 音频 | 建议保留自己相机内的原始备份或从自己的固件中提取。仓库不附带原厂音频，也不附带 A1 相机的提取音频。 |
| 直接播放 / 做 A/B 对比 | 已编译的 `liba6500sound_hook.so` 和自定义 `custom_shutter.bin` | 编译好的 DSO 不随仓库分发；可按上文用模板自行构建并核对 MD5。自定义音频请使用你自己有权使用的声音，经 `tools/sds_codec.py` 转换。 |

**对“分析项目”的影响**：只阅读、审查设计或理解触发时机/声音通道，不受影响；源码、测试、校验值和文档已经足够。

**对“完整复现/直接使用”的影响**：会影响。缺少模板时无法原样重建 hook；缺少固件库时无法直接运行静态分析脚本/复核地址；缺少已编译 DSO 和音频时不能开箱即用。这是为了避免再分发 Sony 版权文件，同时让仓库保持可审查。

## 仓库结构

```text
.
├── README.md
├── LICENSE                   # PolyForm Noncommercial 1.0.0（非商业）
├── requirements.txt
├── .gitignore
├── payload/
│   ├── early_mount.sh       # v3 的单一 bind mount 脚本
│   └── install_v3.sh        # 相机端原子安装脚本
├── src/
│   ├── build_hook.py        # v3 构建脚本（触发 0x3100850b、beepPlay 0x35）
│   ├── build_template.py    # DSO 模板构建器
│   └── test_hook_unicorn.py # Unicorn 离线回归测试
└── tools/
    └── sds_codec.py         # Sony SDS ADPCM 编解码 / 检查工具
```

> 以上仅为仓库实际包含的文件。PC 端部署脚本与逆向分析脚本**未包含**，原因和需要自备的文件见上一节。

## 安装（需要已有 p 模式 root 环境）

> **警告**：以下操作面向已了解 OpenMemories-Tweak / bootin p 模式、愿意承担相机变砖与数据风险的用户。操作前备份好相机内的现有 hook 和声音文件；不要在相机正在被 `im.elf` 映射时原地覆盖 `.so`。重启前请确认已保留好备份。

### 1. 获取或构建三个成品文件

- 用 `src/build_hook.py` 构建 `liba6500sound_hook.so`，或从你信任的渠道获取已核对 MD5 的同一版本；
- 使用 `payload/early_mount.sh`；
- 准备一个合规的 `custom_shutter.bin`（见“自定义音效”一节；可先用你自己的提示音素材转换测试）。

构建 DSO 需要与测试环境一致的 `libgcc_s.so.1` 模板（本机验证用模板为 252,717 B，MD5 `515D5C5B793F61A0C60B6B9FBD3625DF`；不随仓库分发，需从你自有的 A6500 v1.06 固件中提取）。把它放到 `src/rootfsa7/lib/libgcc_s.so.1`，然后：

```bash
python -m pip install -r requirements.txt
python src/build_hook.py
python src/test_hook_unicorn.py
```

构建成功时会写出 `src/liba6500sound_hook.so` 和 `src/liba6500sound_hook.meta.json`，测试输出 `OK`，并断言 beep 参数为十进制 `53`（`0x35`）。构建时 `template` 字段会记录模板路径到 meta，但二进制内容不受影响。

### 2. 推送到相机

> 仓库没有附带 ADB/Telnet 封装脚本；下面用标准 `adb` 命令和 root Telnet 说明流程。若你不想手敲，可以按自己的习惯自行写一个小脚本，但仓库不维护这部分工具。

ADB（端口 5555）可以写入 `/data/local/tmp`，但它的 shell 位于另一套挂载命名空间，**看不到** `/setting` 和 `/tmp`。请用 ADB 只推送到暂存目录，然后用 root Telnet 执行安装：

```bash
adb connect <相机IP>:5555
adb push liba6500sound_hook.so /data/local/tmp/liba6500sound_hook_new.so
adb push early_mount.sh /data/local/tmp/early_mount_new.sh
adb push custom_shutter.bin /data/local/tmp/custom_shutter_new.bin
adb push payload/install_v3.sh /data/local/tmp/install_v3.sh
```

在相机 root Telnet（端口 23）中：

```sh
/bin/sh /data/local/tmp/install_v3.sh
# 应看到 INSTALL_V3_OK 与三个文件列表
sync; reboot
```

`install_v3.sh` 会先检查三个暂存文件是否存在并创建 `/setting/sounds`，然后备份旧的 hook、挂载脚本和自定义音到 `/tmp`，再用“写 `.new` → `chmod` → `mv`”的方式原子替换 `/setting/liba6500sound_hook.so`、`/setting/early_mount.sh` 与 `/setting/sounds/custom_shutter.bin`。

### 3. 确认 p 模式配置

安装脚本只负责替换文件；运行还要求以下配置已存在（由 OpenMemories-Tweak 的 p 模式 / bootin 环境提供）：

```sh
cat /setting/mode/dmode
# 3p
cat /setting/mode/preload
# /setting/liba6500sound_hook.so$(/bin/sh /setting/early_mount.sh >/dev/null 2>&1)
```

如果这两项不存在或格式不同，仅复制文件不会生效；请先了解所用 p 模式的具体配置方式。

### 4. 启动后核对

相机重启并重新联网后，在 root Telnet 中：

```sh
cat /proc/uptime
cat /tmp/ssnd.log                              # loaded
grep -l im.elf /proc/[0-9]*/comm               # 找到 im.elf 的 PID
grep liba6500sound /proc/<PID>/maps            # preload 已加载
grep Dslr_Emnt_WPS_Push /proc/<PID>/mountinfo  # custom_shutter.bin 已绑定
ls -l /setting/sounds/custom_shutter.bin
```

然后做三项测试：机械单张（关闭静音拍摄）、电子/静音单张（开启静音拍摄）、AF-C 连拍。声音应在实际拍摄时响起，连拍拍几张响几次。

## 自定义音效

### 文件格式

相机不识别普通 WAV/MP3；需要 Sony 的原始 **SDS ADPCM** 提示音格式，用于 `/usr/share/avsystemsound/*.bin`：

- 采样率 24 kHz、单声道；
- 32 字节/帧：1 字节头 + 31 个有符号 8-bit 残差；
- 头字节 `(mode << 4) | shift`：`mode=0` 预测为 0，`mode=1` 预测为 `前一采样 × 15 / 16`（整数截断）；`shift=0..8`，步长 `1 << shift`；
- 重构采样为 `clamp(预测 + (残差 << shift), -32768, 32767)`；
- 无额外文件头；总大小必须是 32 的整数倍。

因此 1 帧 = 31 个采样 = 32 B ≈ 1.292 ms；74 帧 = 2,368 B ≈ 95.6 ms；611 帧 = 19,552 B ≈ 789 ms。当前 WPS Push 载波槽的出厂文件是 18,560 B（580 帧 ≈ 749 ms），而真机实测 19,552 B 的片段也能正常播放。没有在读取代码中发现问题级别的固定上限；实际长度受相机声音资源分配与槽位限制影响，**更长的片段未经验证**，出于提示音体验建议保持较短（约 50–200 ms 通常足够）。

### 从 WAV / MP3 转换

先把音频规范化为 24 kHz、单声道、16-bit PCM WAV（例如用 ffmpeg；MP3 不能直接作为 `.bin` 使用）：

```bash
ffmpeg -i input.mp3 -ar 24000 -ac 1 -c:a pcm_s16le normalized.wav
```

然后用 `tools/sds_codec.py` 编码。`--frames N` 指定输出帧数（输出 32×N 字节）；不要用 `--slot`，它是为旧的原生 KA/SHA/KASHA 槽设计的：

```bash
# 例：260 帧 = 8,320 B ≈ 336 ms
python tools/sds_codec.py normalized.wav --frames 260 -o custom_shutter.bin
# 若音频比 --frames 允许的长度更长，会报错；可加 --truncate 强制截断
python tools/sds_codec.py custom_shutter.bin --inspect
python tools/sds_codec.py custom_shutter.bin --decode -o check.wav
```

编码器默认会修整开头静音（`--no-trim-lead` 可关闭）并加约 10 ms 尾部淡出（`--tail-fade-ms`）。输出后建议先听一遍 `check.wav`，再上机。

### 替换相机上的音效（无需重启、无需重装 hook）

先把新文件推到 `/data/local/tmp`，再在 root Telnet 中**原地覆盖**：

```sh
cat /data/local/tmp/custom_shutter_new.bin > /setting/sounds/custom_shutter.bin
sync
```

必须用 `cat ... >`（或 `dd`）写入**同一个 inode**，因为 `early_mount.sh` 的 bind mount 绑定的是 `custom_shutter.bin` 这个 inode，原地覆盖后长度和新内容立即对挂载点可见，无需重启。

- 如果改用 `mv` 替换文件，会产生新 inode，旧 bind 仍指向旧文件，需要重启才生效。
- 建议替换前备份当前文件：在 root Telnet 中 `cp /setting/sounds/custom_shutter.bin /data/local/tmp/custom_shutter_old.bin`，再用 ADB pull 到电脑（ADB 看不到 `/setting`，必须先拷到 `/data/local/tmp`）。
- BusyBox 没有 `md5sum`；要校验字节时，用 root Telnet 把文件复制到 `/data/local/tmp` 后拉回电脑计算 MD5。

### 声音在连拍时如何表现

每个 `0x3100850b` 帧事件都会调用一次 `beepPlay(0x35)`。如果音效本身较长，连拍时后一帧的声音会与前一次叠加；想要更干脆，请使用较短的提示音并在电脑上试听确认。

## 恢复原厂 / 卸载

原厂 `/usr/share/avsystemsound/` 文件从未被修改，只需停止加载 hook 并移除覆盖：

1. 在 root Telnet 中先备份想保留的 `custom_shutter.bin`（如有）。
2. 删除 preload 与项目文件：

   ```sh
   rm -f /setting/mode/preload
   rm -f /setting/liba6500sound_hook.so /setting/early_mount.sh
   rm -rf /setting/sounds
   rm -f /tmp/ssnd.log
   sync
   ```

   如需同时退出 p 模式，可先确认 `/usr/bin/change_mode.sh` 的用法，并按你此前启用 p 模式的方式恢复。

3. 告知使用者后重启相机。正常冷启动后 `/proc/<PID>/mountinfo` 中不再有 `/setting/sounds/` 到 `avsystemsound` 的绑定，`/setting/liba6500sound_hook.so` 也不存在，原厂快门音和 WPS 提示音恢复。

**关于 WBI 暖启动**：部分情况下普通重启可能沿用旧的 WBI 热启动环境，导致旧 preload/挂载看起来仍然生效。本项目早期资料记录过强制冷启动的方法（`/sys/power/image_mode`、`/sys/power/image_drop` 序列）；该操作属于底层流程，只有在你明确了解 WBI 机制、已做好备份并愿意承担风险时才考虑，不建议在未确认的情况下操作分区头。

## 排错清单

| 现象 | 排查方向 |
|---|---|
| 没有自定义声音，也没听见原厂声音 | 先看 `/tmp/ssnd.log` 是否为 `loaded`；确认 preload 配置；检查 `/setting/sounds/custom_shutter.bin` 是否存在且为有效 SDS `.bin` |
| 声音还是原厂 WPS/其他音 | 确认 `/proc/<PID>/mountinfo` 里有 `custom_shutter.bin` → `Dslr_Emnt_WPS_Push.bin`；确认安装的是 v3 DSO（调用 `beepPlay(0x35)`），不是旧版 |
| 换新音效后无声 | 多半是格式不对：检查大小是否为 32 的倍数、是否 24 kHz 单声道 SDS ADPCM；先用 `tools/sds_codec.py --inspect` 检查 |
| 换文件后仍播放旧声音 | 确认使用 `cat >` 原地覆盖，而不是 `mv`/重命名；检查新内容是否真的写入 `/setting/sounds/custom_shutter.bin` |
| 相机 telnet 连不上 | 相机休眠/自动关机时 Wi-Fi 会断；唤醒相机、按一下快门或重新开启 Tweak 网络后等十几秒再试 |
| 相机重启后要检查 map 却找不到 PID | `im.elf` 的 PID 每次启动可能变化，用 `grep -l im.elf /proc/[0-9]*/comm` 重新查 |
| 普通重启仍加载旧 hook | 可能是 WBI 热启动或 preload 未删除；确认 `/setting/mode/preload` 已删，再参考上文 WBI 提醒 |

相机体积精简：BusyBox 通常没有 `head`、`wc`、`md5sum`、`base64`、`xxd`、`od`，但通常有 `cat`、`grep`、`ls`、`dd`、`cp`、`mv`、`sync`。

## 安全与免责声明

- 本项目为个人研究/互操作项目，与 Sony Corporation 无关联，也未获其认可或授权。
- 修改相机启动配置和不稳定接口存在变砖、数据丢失、保修失效等风险；请自行备份并承担风险。
- 不要分发 Sony 的固件镜像、厂商库（包括构建模板 `libgcc_s.so.1`）及原厂/提取音频；请使用你有权使用的素材。
- 请仅用于你合法拥有的设备，并遵守所在地法律。

## 参考与致谢

- [OpenMemories-Tweak](https://github.com/ma1co/OpenMemories-Tweak)：用于 Sony 相机的研究与 tweak 环境；本项目的 p 模式/Telnet 使用方式建立在其生态之上。
- [A6400-Extra-Menu](https://github.com/PCIEARIA/A6400-Extra-Menu)：其公开的 `shutter_sound.c` 与原生菜单研究为快门音逆向提供了重要思路；本项目针对 A6500 的地址、事件与通道做了独立实现。
- [prism-research](https://github.com/AlphaPrism-dev/prism-research)：提供了 Sony 相机键盘/事件编码的实测资料，帮助解释了 `0x1501xxxx` 与 `0x1507xxxx` 事件。
- 以及 Sony 相机社区中所有公开逆向资料的贡献者。

## 许可

本项目的原创代码与文档采用 **[PolyForm Noncommercial License 1.0.0](LICENSE)**（许可证全文见 [LICENSE](LICENSE)，官方说明：<https://polyformproject.org/licenses/noncommercial/1.0.0>）。

- **允许**：为任何**非商业目的**使用、研究、复制、分发、修改本项目，以及基于本项目创作新作品；个人学习、研究、实验、爱好项目等都属于允许的用途。分发时须随附本许可证或指向它的 URL。
- **禁止**：将本项目或其衍生作品用于**商业用途**。如果希望获得商业使用授权，需要另行联系项目作者取得书面许可。
- 这是**源码可见（source-available）的非商业许可证**，不是 OSI 批准的开源许可证。它只覆盖本仓库作者有权许可的原创内容；Sony 固件、厂商库、原厂音频、Sony / Alpha / ILCE 等商标以及第三方项目内容不在本许可证授权范围内，且相关 Sony 文件未随本仓库分发。

以上只是便于理解的摘要；如与 [LICENSE](LICENSE) 正文有歧义，以许可证正文为准。
