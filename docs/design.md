# PythonWin7 设计文档

> 本文记录架构与技术决策的依据。执行步骤见仓库 README，验证方法见 [testing.md](testing.md)。
> 机制考证的技术依据：Python 3.14.7 / 3.12.0 官方树（含 free-threaded 变体）的二进制导入表核对，
> 以及 VxKex NEXT 1.2.3.2462 源码（`KexDll/`、`01-Extended DLLs/`）的逐文件阅读。
> 0.2.0 又对两棵发布树（3.12.10、3.15.3，含它们的 `*.pyw7bak` 原件）重做了同样的核对，
> 结果在第 2 节；结论没有变化，但"缺口随版本变少"这个直觉被推翻了。

## 1. 统一路线：一条主路线，四层纵深

候选路线评估：

| 路线 | 做法 | 结论 |
|---|---|---|
| A. 目标机配套 | 目标机装 KB2999226 + 跑 KexSetup.exe | **出局**：违反"裸机、不打补丁、不装软件"约束；KexDll 进 system32 是全局改动 |
| B. 纯逐文件静态修补 | 树内补 DLL + 每个二进制 IAT 手术 | 可用但覆盖弱：新 wheel 要逐个重做；子进程场景依赖文件恰好落位 |
| **统一路线（采用）** | 静态文件层 + 引导 IAT + 树内运行时改写（注入+hook） + 门禁兜底 | 满足全部约束且对未来 wheel 有持续兜底 |
| C. 源码重编 | VC-LTL5 + YY-Thunks 重编 CPython | 工作量大；对 wheel 的预编译二进制毫无帮助；YY-Thunks 不覆盖 AddDllDirectory 仍需自写 thunk。维持备选 |

本方案收敛为一条主路线：运行时层默认安装，静态 IAT 从"主路线"降级为两个确定的小角色——

1. **引导（bootstrap）**：核心 DLL（python3XX.dll）的导入快照先于任何注入完成，其 Win8+ 静态导入必须离线修好，解释器进程才起得来、注入才发生得了。条数只能扫描确定，不能按版本猜（实测数字见下面第 2 节：3.14.x 2 条，3.12.10 8 处，3.15.3 10 处）。扫描驱动，按扫描出的缺口打，不多打。
2. **兜底（fallback）**：运行时层覆盖不了的形态——独立 .exe 的自有导入（子进程镜像的导入快照同样先于注入）、无 Kx 实现的函数——由门禁静态修。

加载期的主体覆盖交给**内存导入改写**（见 §5.3），wheel 的 pyd 不再逐文件动刀。

## 2. 核心 DLL 在 Win7 的实际缺失（逐棵树实测，不是按版本推断）

工具：`tools/scan_tree.py` / `pywin7gate.pe`（纯 stdlib PE 解析）+ 裸 Win7 SP1 API 基线（`assets/baseline/x64/6.1.7600.txt`，YY-Thunks 数据库）。下面是 0.1.0 在 3.14.7 树上做的整树扫描（核心 + 标准库 pyd + numpy 全部二进制）得到的缺失集合：

| # | 缺失 | 范围 | 处置 |
|---|---|---|---|
| 1 | `VCRUNTIME140[_1].dll`（13 符号） | 核心 + pyd | 树根已有（官方安装自带） |
| 2 | `api-ms-win-core-path-l1-1-0.dll!PathCchCombineEx/PathCchSkipRoot`（Win8.1+） | 仅核心 | 树根已有该 DLL |
| 3 | UCRT：`api-ms-win-crt-*` 12 套约 400 个符号位 | 核心 + pyd + numpy | KB2999226 私有部署（24 DLL 进树根） |
| 4 | `KERNEL32.dll!AddDllDirectory/RemoveDllDirectory`（Win8+ 真静态导入） | 仅 python314.dll / python314t.dll 各 2 处 | 引导 IAT 补丁 → KxBase.dll |

第三方依赖（libcrypto-3/libssl-3/libffi-8/libtommath/sqlite3/tcl90/tcl9tk90）全部已在树内 `DLLs\` 且对 Win7 基线**无独有缺失**。PE 头 OS/subsystem 版本 =6.0 ≤ 6.1，无 CPIW 拦截问题。

**这 4 类之外没有任何其他 Win8+ 独有静态导入**——这是"静态引导面积极小"的实证基础。注意"缺失面随版本单调变小"的直觉**不成立**。0.2.0 用同一份基线重测了两棵发布树的原件（`*.pyw7bak`）：

| 树 | `python3XX.dll` 原始未解析导入 | 内容 | 打完结果 |
|---|---|---|---|
| 3.12.10 | 8 处 | `KERNEL32` 的 AddDllDirectory / RemoveDllDirectory / CopyFile2 / PssCaptureSnapshot / PssQuerySnapshot / PssFreeSnapshot，加 `api-ms-win-core-path-l1-1-0.dll` 的 PathCchCombineEx / PathCchSkipRoot（3.12 树内不带这个 api-set 文件） | 0 处（一次整描述符换名 + 6 次函数级重定向） |
| 3.15.3 | 10 处 | 上面 8 处 + `GetSystemTimePreciseAsFileTime` + `GetCurrentThreadStackLimits` | 0 处（同一套扫描驱动代码，无版本分支） |

3.11 及以前官方就支持 Win7，本工具集的贡献是免 KB2999226 前提 + 面向未来 wheel 的运行时保险。

## 3. IAT 补丁技术（src/pywin7gate/iatpatch.py）

### 3.1 函数级重定向（redirect）

把一个 by-name 导入从源 DLL 迁移到目标 DLL，同时**不碰其他任何导入**：

1. **donor 交换**：源描述符中被迁移函数的 hint/name 记录**就地改写**为一个更短的、目标 OS 上源 DLL 真实存在的函数名（donor）。donor 由 `pick_donor()` 从内置候选表（`DONOR_CANDIDATES`，kernel32: `GetLastError`/`Sleep`/`Beep` 等，按长度自动选第一个放得下的）自动选取，也可显式指定——受害名太短放不下内置候选的情形确实存在（3.12.0 的 `CopyFile2` 仅 9 字符，放不下 `GetLastError` 的 12 字符，自动选取会落到 `Sleep`）。loader 会把 donor 的有效地址写进受害 IAT 槽——无害占位。其它导入完全不动。（为什么不能把 thunk 清零：loader 遇 NULL 即停扫，会断掉其后所有导入；为什么不能压缩/重排 IAT：代码用绝对地址引用 IAT 槽。）
2. **追加描述符 + last-writer-wins**：新增一节 `.pyw7i`，把导入描述符表整体复制过去，末尾追加目标 DLL 的新描述符，其 `FirstThunk` 指向**同一个旧 IAT 槽**、其 ILT 指向新节里的新名字记录。loader 按表序处理，目标 DLL 的地址**后写覆盖** donor 占位。调用点透明地得到新目标。
3. 导入目录指针改指新表；NumberOfSections/SizeOfImage 修正；checksum 清零（用户态 loader 不校验）。原件备份为 `<file>.pyw7bak`，`--restore` 可回滚。

### 3.2 整描述符 DLL 换名（retarget）

donor 技术救不了"目标 OS 上根本没有这个文件"的 DLL 名（例如裸 Win7 无文件的 `api-ms-win-*` 名字）。此时把**整个描述符的 DLL 名字串原地替换**为目标名（长度不增、原地改写、必要时 VirtualProtect 加节内空间），IAT/ILT 不动。redirect 与 retarget 可在同一次 commit 里混合；bound import 描述符（TimeDateStamp≠0）拒绝操作。

默认引导重定向：`python3XX.dll[/t]` 的 `KERNEL32!AddDllDirectory`、`KERNEL32!RemoveDllDirectory` → `KxBase.dll`。`--no-vxkex` 时改指 `PyKexShim.dll`（自研 PATH 追加式模拟）。

**自研实现优先（0.2.1 起）**：`fixers.OWN_IMPL_FUNCS` 里的函数一律先于 Kx*.dll 重定向到
`PyKexShim.dll`（两个模式都会把它拷进树根）。目前是 `PssCaptureSnapshot` /
`PssQuerySnapshot` / `PssFreeSnapshot`——CPython 3.12 的 `os.getppid()` 走这组 Win8.1+
API，而 VxKex 的 KxBase 版本是返回 `ERROR_NOT_SUPPORTED` 的桩（Win7 上表现为
`OSError [WinError 50]`，验收报告 W7-05）；我们的实现用
`NtQueryInformationProcess(ProcessBasicInformation)` 填 `PSS_PROCESS_INFORMATION`
（注意 `ProcessId`/`ParentProcessId` 是 DWORD，偏移 28/32，按 um/processsnapshot.h）。
CPython 3.15 自己改用 `NtQueryInformationProcess`，但 python315.dll 仍导入这三个函数。

## 4. UCRT 私有部署

- 文件来源：KB2999226（10.0.10240.16390，微软官方 Win7 目标构建），`tools/extract_kb2999226.py` 从 .msu 解出（expand.exe 两层 CAB，目标机不安装）。
- 清单：`ucrtbase.dll` + 15 个 `api-ms-win-crt-*-l1-1-0.dll`（CRT → ucrtbase 转发）+ 7 个 `api-ms-win-core-*`（Win7 官方转发，导出全部转发 kernel32）+ `api-ms-win-eventing-provider-l1-1-0.dll` = 24 个。
- 为什么不用 Win11 的 api-ms-win-core-* 文件：它们转发到 kernelbase.dll，Win7 没有。
- 符号覆盖：python314.dll/t + 67 pyd + numpy 23 二进制的 UCRT 符号并集对 10240 **零缺口**（唯一缺 `__uncaught_exceptions` 仅被 msvcp_win 引用 —— msvcp_win 在本方案中列为不支持，见 §7）。
- **`ucrtbase.dll` 单独换成 10.0.14393.2990**（`assets/ucrt-10.0.14393/`，取自真机 System32 的那一份；api-set 转发件仍用 KB2999226 原件）。原因是在真机上逐字符实测：10240 这份的 `_wenviron` 初始化走系统 ANSI 代码页（这台机器 cp936），凡是码页不能表示的字符都变成 `?`——`λόγος` 的 ό/ς、`🐉`、`ä`/`ö` 坏掉，而恰好能映射的 `λγo`、`é`、`ü`、`€` 完好，看起来像"随机坏字符"。同一进程里 `GetEnvironmentStringsW` 的原始环境块与 `GetEnvironmentVariableW` 都是完好的，`os.environ` 与 `_wgetenv` 的值逐字符等于 cp936 往返结果，所以损失发生在 UCRT 的环境初始化，不在启动器。换成 14393 那份后两棵树的 Unicode 环境变量探针完全一致，3.12 的 Emoji 路径 venv/ensurepip 也一并可用（W7-04 / W7-06）。
- **"取最新"在这里不成立**：本机 Windows SDK 的 10.0.19041 / 10.0.22621 / 10.0.26100 三份 redist 在真机上实测**都会**重现这个码页转换；其中 10.0.19041 那份与 VxKex 预构建的 10.0.19041.789 属同一版号线，实测结果一个坏一个干净。所以版本选择按真机实测结果定，不按版本号定。
- 备选：VxKex 预构建 ucrtbase 19041（Win10 目标构建），换文件即可切换，同样实测干净（第三方来源，未采用）。

## 5. 运行时层（统一路线的核心）

### 5.1 VxKex 机制考证（为什么必须自研等价物）

阅读 VxKex NEXT 1.2.3.2462 源码可确认两件事：

1. **导入改写子系统只在 IFEO verifier 加载时激活**。`KexInitializeDllRewrite` / `KexRewriteImageImportDirectory` / DLL 通知回调整条链路仅在 `DLL_PROCESS_VERIFIER`（IFEO/AppVerifier 渠道加载）时挂接；纯 LoadLibrary 注入时 KexDll 的 DllMain 几乎什么都不做。且这些函数 **不在 KexDll.dll 的导出表**（导出列表中无 KexInitializeDllRewrite/KexDllNotificationCallback/KexRewriteImageImportDirectory/Ext_NtMapViewOfSection）。→ 想"零系统足迹"地使用 VxKex 的改写能力，只能按同一原理自研。
2. **VxKex 的原理**（本方案复刻的就是它）：hook `NtMapViewOfSection`，在 DLL 映射后、导入解析前，按 `KexDll/redirects.h` 表在**内存中**改写导入描述符的 DLL 名（kernel32→kxbase 等）；kxbase 再导出/转发宿主 DLL的全部表面并补齐 Win8+ 实现。

### 5.2 组件与触发链

- **PyKexLdr**（启动器，顶替入口 exe）：通用解析——扫描同级 `python3*.dll` 得版本 stem（"39"…"314t"；排除 python3.dll/python3t.dll 稳定 ABI shim），按自身文件名尾 `t` 选 free-threaded 变体。找不到（≤3.12 复制式 venv 里启动器被复制到 Scripts\）则回退读上级 `pyvenv.cfg` 的 `home=` 行解析。3.13+ venv 是 redirector exe（build_pack 把它换成 PyKexLdr），链路天然闭合；3.12 及更早的官方重定向器（`Lib\venv\scripts\nt\python.exe`/`pythonw.exe`）只静态导入 VERSION.dll/KERNEL32.dll，经 Win7 基线扫描无缺失，build_pack 不做替换。**0.2.0 起在自己进程内跑解释器**：先清环境（见 §6b），再 `LoadLibraryExW(KexDll.dll)` → `LoadLibraryExW(PyKexBoot.dll)`（装好 CPIW 补丁与两个 hook）→ `LoadLibraryExW(python3XX.dll)`（它的导入由 hook 在映射时改写；`LOAD_WITH_ALTERED_SEARCH_PATH` 保证 venv Scripts 里的副本也能找到树根的 kx*/UCRT），最后 `GetProcAddress("Py_Main")` 并用 `CommandLineToArgvW(GetCommandLineW())` 得到 argc/argv 调它（shell32 运行时加载，静态导入表仍只有 kernel32）。原实现是"挂起创建 python3XX.exe → 远程注入 → 等子进程退出"：多一次进程创建与三轮远程注入，且 multiprocessing 认为它创建的是桩、真正跑代码的是孙子进程，进程池句柄复制失败（见下）。命令行**原样解析**（argv[0] 语义依赖这一点）；KexDll/PyKexBoot 缺失时照常加载解释器 DLL（静态层不依赖运行时层），只有解释器 DLL 或 `Py_Main` 找不到才退出 9009。
- **KexDll.dll**：仅作原语提供者（KexHkInstallBasicHook inline hook 引擎、KexNt* 直接 syscall 封装、KexPatchCpiwSubsystemVersionCheck）。
- **PyKexBoot.dll**：注入后挂两个 hook + CPIW 补丁：
  1. `NtCreateUserProcess` hook → 子进程强制挂起+放宽句柄 → watcher 线程轮询 Toolhelp 快照至 kernel32 映射后注入同套 DLL（递归任意深度，上限 3 秒，超时/失败降级为无 Kex 运行，绝不卡死子进程）。
  2. `NtMapViewOfSection` hook → 内存导入改写引擎（§5.3）。

与官方 VxKex 的差异（都为满足零系统足迹）：官方靠注册表 IFEO（全局、需管理员）触发与传播；本方案全部在进程内完成。

**注入的两半独立判定**（PyKexBoot 自身的子进程传播）：watcher 线程给孙进程注入时按两半分别判断——目标进程里已经有 KexDll（例如它是由官方 venv 重定向器、或一个已被注入过的父进程创建的）时只补 PyKexBoot，两个都不在才依次补两半。早期实现把"缺 PyKexBoot"当成"整个运行时都不缺"的反证，同一进程里重复注入 KexDll 会与第一份的 inline hook 撞车（0.2.0 修复的 P1）。判据在 `PykexChildModuleState` 的模块位图里，验收套件的 G2 组断言 `inject-kexdll-present` / `inject-boot-done` / `create-child-stub-skip` 三个计数。

**为什么入口要改成进程内**：旧结构里入口是桩、真解释器是它创建的同级 `python3XX.exe`，`sys.executable` 与 `sys._base_executable` 都指向桩。`mp.Pool` / `ProcessPoolExecutor` 会重新拉起 `sys.executable`（又一个桩），真正执行子进程代码的进程因此是创建管道句柄那个进程的**孙子**，跨这一层复制句柄被拒绝（`multiprocessing.reduction.duplicate` 报 WinError 5），池永远拿不到结果；3.12 的 `venv` 还会按 `sys._base_executable` 往 `<venv>\Scripts` 复制解释器副本。0.2.0 把启动器改成在**自己进程内**加载解释器 DLL （见 §5.2）：被创建的那个进程就是执行代码的进程，两个问题一起消失，sitecustomize 里曾为此加的 `_base_executable` 重定向与 `add_dll_directory` 补偿也随之删除。G3 组在桩入口与真解释器入口两条路径上分别断言池可用。

### 5.3 内存导入改写引擎（PyKexBoot）

- 数据源：`g_Redirects` 表 167 条，蒸馏自 VxKex `redirects.h`（同一映射），**剔除** api-ms-win-crt→ucrtbase 条目（树内有真 KB2999226 文件，直接解析更优）。`src/pywin7gate/fixers.py` 的 `RUNTIME_REDIRECT_PAIRS` 是它的 Python 镜像，验收套件 S 组强制两表一致。
- 归一化：小写、去 `.dll`、api-/ext- 名字去 `-lX-Y-Z` 7 字符后缀后查表。
- 双表走查：导入表 + 延迟导入表（ImgDelayDescr.Attributes bit0=RVA 才处理）；改写后清零 bound-import 目录（原 bound 地址在 DLL 替换后无效）。
- 策略豁免：路径含 `\windows\` 的 OS 文件不动；基名 `kx*`/`api-ms-win-*`/`vcruntime140*`/`msvcp140*`/`pykex*`/`kexdll*`/`ucrtbase` 不动；路径查询失败保守跳过。
- **内存安全（无 SEH 的 CRT-free 构建，全显式边界检查）**：改写前先用 `KexNtQueryVirtualMemory`（MemoryBasicInformation）探测——仅处理 `MEM_COMMIT + MEM_IMAGE + 可读` 的视图。必要性：watcher 依赖的 Toolhelp 进程快照在 Win10 内部会把 PSS 快照段映射进本进程，这类 MEM_MAPPED 视图首字节可读性不受控，不探测直接按 PE解析会把整个进程读崩（access violation）。其余护栏：描述符上限 512、名单上限 64 字节、一切 RVA 对 SizeOfImage 校验。
- 生效范围的界定（"Not covered by design"）：注入前已映射的映像（解释器核心——由静态文件层 + 引导补丁负责）与子进程镜像自身的静态导入（快照先于注入——由门禁静态修）。

### 5.4 Kx 覆盖度（对 assets/baseline/x64/6.1.7600.txt）

| Kx 模块 | 覆盖宿主 DLL 导出 | 缺口 |
|---|---|---|
| KxBase | kernel32 1378/1386 | 8 个 xstate 函数 |
| KxNt | ntdll 1981/1983 | 2 |
| KxUser/KxAdvapi/KxNet/KxCryp/KxCrt/KxCom | 100% | 0 |

**Kx 覆盖是语法级的**（导出表对齐），个别实现有上游缺陷：已知VxKex-NEXT 1.2.3.2462 `KxBase!GetThreadDescription` 实现有栈损坏 bug（给 NtQueryInformationThread 传 `&Description` 而非 `Description`，调用即栈损坏/访问违例）；该缺陷在 1.2.3.2466 的源码里仍然存在（`01-Extended DLLs/KxBase/thread.c`，见 `third_party/README.md` 的上游核对记录）。且 Get/SetThreadDescription 依赖的 `ThreadNameInformation` 原语 Win7 没有。验收探针 DLL（tests/testdll）因此选用三个实现自包含的 Win8+ API（GetSystemTimePreciseAsFileTime / GetCurrentThreadStackLimits / IsWow64Process2）。

## 6. 第三方 wheel 门禁（pywin7gate）

三层触发，同一份引擎（`gate.py`）：

1. **打包时**：`build_pack.py` 对已装包的 site-packages 全量过门禁；
2. **装包时**：`python -m pywin7gate pip install ...`（pip 成功后自动 fix-all）；
3. **import 时**：`Lib/sitecustomize.py` 装的 audit hook 兜住"绕过上两条"的 pyd（手工复制进树的、用裸 pip 装的），未过门禁现场修，修不了抛 ImportError 并给原因。

判读表（对每个无法解析的导入；runtime 模式 = 树内有 PyKexBoot.dll + KexDll.dll，可自动检测或由 build_pack 显式给出）：

| 缺口 | 动作 |
|---|---|
| 私有包文件覆盖（api-ms-win-crt-*/vcruntime140/msvcp140/Kx*/树根各 dll） | 放行；若是子目录里的 .exe 则把运行时包铺到其目录（stamp 防重） |
| 系统 DLL 的 Win8+ 新函数，有 Kx 实现 | **runtime 模式且非 .exe → runtime-cover，不动文件**；否则 IAT 重定向（备份 .pyw7bak） |
| 未知 DLL，名字在运行时重定向表 | 同上分流（runtime-cover 或整描述符 retarget） |
| 未知 DLL，site-packages 内有 vendored 副本 | 复制到每个引用它的 .pyd 旁（delvewheel `<pkg>.libs` 惯例） |
| msvcp_win / icuuc / dwrw10 / mfdevmgr / mshtmlmedia | **拒装**（裸 Win7 无解，Chromium 系依赖） |
| 以上都不行 | **拒装**，报告确切 blocker |
| distlib 启动器模板（w32/w64/t32/t64(-arm).exe） | 免检（不是直接加载的镜像） |

.exe 一律走静态修：子进程镜像的导入快照先于注入完成（§5.3 的边界）。所有修复写入 `Lib\site-packages\.pywin7-gate-manifest.json`（前后 SHA-256、动作、产物清单），`python -m pywin7gate verify` 校验、`restore` 回滚单文件。

**site-packages 的静态重定向（`build_pack` 第 6 步 `redirect_site_pe`）**：上表的 runtime-cover 判据对"加载器拉进来"的模块成立，对**包自己按绝对路径打开**的副本不成立——`sklearn/_distributor_init.py` 的 `WinDLL(<sklearn>\.libs\msvcp140.dll)` 就是这一类，那份 vendored CRT 静态导入 `CreateFile2`/`CopyFile2`/`GetSystemTimePreciseAsFileTime`，裸 Win7 上没有，加载器直接 127，任何 hook 都还没参与。所以这一遍把 site-packages 里的 PE 文件全扫一遍，把落在系统 DLL 上的 Win7 缺失导入就地修掉，按**导入描述符**分两组选手段：

| 源描述符 | 手段 | 为什么 |
|---|---|---|
| `api-ms-win-*` / `ext-ms-win-*`（Win7 上没有文件，或有文件但没这个函数） | **整描述符换名**：`fixers.find_kx_retarget` 找一个导出覆盖该描述符全部名字的 Kx dll，`IATPatcher.retarget_dll` 就地把 DLL 名换成它 | 加载器是在**找 DLL** 时失败，不是找函数，donor 技巧（就地改写函数名）无从下手；不需要新节，也不要求头里有空位 |
| 真系统 DLL（kernel32 / user32 / …） | **donor 交换**：把这一个导入改指到 Kx 实现（或 `fixers.OWN_IMPL_FUNCS` 的自研实现，优先于 KxBase），源描述符里的名字就地改写成一个更短的、目标 OS 上确实存在的名字 | 目标 OS 上该 DLL 存在，只是缺这个函数；`pick_donor` 的候选来自内置表，表里没有时取 `baseline[dll]`（Win7 上该 DLL 的真实导出）里最短且放得下的那个 |

幂等：修完的导入名指向确实导出该函数的 DLL，第二轮扫描没有可做项。两个已知缺口：`casadi` 的 `libcasadi.dll` / `std-e414687e…dll` 头里没有加节的空位（`commit()` 在写盘前抛 `PatchError`，文件不动），以及 `IATPatcher` 只扫普通导入表、不扫延迟导入表。

**delvewheel 摊平（flatten_vendored）的必要性**：KxBase 的 AddDllDirectory 模拟不改动真 loader 搜索路径，numpy 这类靠 `os.add_dll_directory(numpy.libs)` 加载vendored DLL 的包在 Win7 上会失败——门禁预先把 vendored DLL 复制到引用者旁边，让 loader 的"应用目录/同目录"规则天然命中。摊平产物记入`pywin7-pack-manifest.json`，`--restore` 可完整清退。

## 6b. 环境隔离层（隐士树）

目标：树所在机器即便装了其他 Python / Anaconda，本树的解释器、shim、`which()` 分发、子进程都互不干扰。两道闸门：

1. **启动期（C：PyKexLdr / PyKexExe，仅 `PYW7_HERMETIC=1`）**：清除 `PYTHONHOME`/`PYTHONPATH`/`PYTHONSTARTUP` 并置 `PYTHONNOUSERSITE=1`。这些变量在解释器初始化早期（getpath 阶段）就被消费，只有 C 层来得及；但默认不清——它们是调用者的配置（CPython 语义 + CPython 自带测试依赖），而且真正的污染源（外来安装的路径）由下一层的 sys.path/PATH 清洗精确剔除。2026-12-20 的真机验收报告（W7-03）指出无条件清除会破坏 `PYTHONPATH` 导入、`PYTHONSTARTUP` 脚本和大量 `test_cmd_line`/`test_site` 用例，故改为 opt-in。命令行保持逐字转发（argv[0] 承载 venv 检测）。
2. **进程内（`Lib/sitecustomize.py`，每次启动）**：
   - **PATH 消毒**：剔除"外来解释器目录"——含 `python.exe`/`pythonw.exe` 的目录、其父目录含 python.exe 的 `Scripts` 目录、路径含 `conda`/`\envs\` 的目录；白名单是本树（`base_prefix`/`prefix`/`exec_prefix` 及其 Scripts）与 `%LOCALAPPDATA%\Microsoft\WindowsApps`（应用别名目录，非解释器）。随后把本树根/Scripts 提到最前。效果：`shutil.which()`、jupyter_core 的子命令分发、`CreateProcess` 搜索、DLL 搜索路径都不再会命中外来安装；
   - **sys.path 清洗**：剔除落在外来安装内的条目（宿主 PYTHONPATH 漏入的 `<外来根>`、`<外来根>\Lib[\site-packages]`）；脚本目录与普通代码目录不动；
   - **user site 关闭**：`%APPDATA%\Python\PythonXY\site-packages` 是同版本所有安装共享的，从 sys.path 剔除并置 `site.ENABLE_USER_SITE=False`（`PYTHONNOUSERSITE=0` 可显式恢复）；
   - **身份变量清除**：`VIRTUAL_ENV`/`CONDA_*` 从环境删除，子进程不再继承其他环境的激活身份。

逃生门：`PYW7ISOLATE=0` 关闭进程内清洗；`PYW7_HERMETIC=1` 打开启动期清除（默认关，调用者的 PYTHON* 配置原样透传）。验收：`tests/test_isolation.py`（I1–I7b，伪造外来 Anaconda + 敌意 PYTHONHOME/PYTHONPATH 全链路断言）。

已知边界：直接双击运行负载 exe（`python3XX.exe`，绕过启动器）时启动期闸门不生效，仅靠 sitecustomize 的进程内一半（PYTHONHOME 劫持无法在此路径下防御）——分发文档始终引导用 `python.exe` 入口。

## 6c. 启动器的 PE 栈保留（必须不小于官方 python.exe）

官方 `python312.exe` 的 `SizeOfStackReserve` 是 2,000,000 字节，`python315.exe` 是
3,000,000；MSVC 的默认值是 1,048,576。启动器（`PyKexLdr.exe` / `PyKexLdrW.exe` /
`PyKexExe.exe`）是**进程入口**，它的 PE 头决定整个进程的栈保留，所以三个 build.bat
链接时都带 `/STACK:8388608`（8 MB）。取值经过两步：

1. 先取两版官方值的大者（3,000,000）解决 W7-01：1 MB 时深层 C 递归在保护触发前撞到
   保留区末尾。
2. 再抬到 8 MB 解决 W7-02，见 §6d 的第二步：3.15 的
   `test_threadstate_set_stack_protection` 用 `sp − 7,654,321` 造一个假栈，而 Windows 7 的
   加载器把线程栈放在紧贴低址映像的位置（3 MB 保留量下栈顶只有 `0x4C0000` ≈ 5 MB），
   减法越过地址 0 回绕，`_testinternalcapi.c` 的第三条断言为假。8 MB 把栈顶抬到 ~10 MB，
   越过回绕点。保留量只占地址空间，`SizeOfStackCommit` 仍是 4,096，不额外吃内存。

为什么在意：CPython 的 C 递归保护不是拍脑袋的常数，而是从
`GetCurrentThreadStackLimits` 返回的栈范围算出 `c_stack_soft_limit`；栈保留只有 1 MB 时
深层 C 递归（`test_call.TestRecursion.test_super_deep`、`test_descr`、`test_isinstance`，
以及 3.15 的 `test_threadstate_set_stack_protection`）会在保护触发前撞到保留区末尾，
于是 `STATUS_STACK_OVERFLOW`（0xC00000FD）或 CRT 断言。2026-12-20 的 Win7 真机验收报告
（W7-01/W7-02）就是这一条；在 Win11 上用 0.2.0 的 3.12 树同样能复现，换成 3 MB 启动器后
三项测试全部通过（W7-01）。**改动 build.bat 的栈设置后必须重编并重跑 build_pack**
（启动器副本会被复制进树的 `python.exe` / `pythonw.exe`）。

3.12 及更早的 venv 桩（`Lib/venv/scripts/nt/python.exe`，venv 会把它复制进每个新
venv）仍是官方的 1 MB 版本：2026-12-20 实测把它换成我们的启动器会让新 venv 的
`ensurepip` 失败（pip 的 platformdirs 在注册表查询处抛 FileNotFoundError，官方桩不会），
所以暂时保留官方桩。

## 6d. 栈区间的自实现（`GetCurrentThreadStackLimits`）

`PyKexLdr` 把栈保留抬到 3 MB 解决了 W7-01（递归撞保留区），但 3.15 的 W7-02 仍在真机上
中止。2026-12-21 在真机上量到了根因：KxBase 的 `GetCurrentThreadStackLimits`（`KxBase/thread.c`，
读 `TEB->DeallocationStack .. TEB->NtTib.StackBase`）报出的区间是 `0x160000..0x440000`，
而同一时刻主线程栈上一个局部变量的地址是 `0x1849998` —— **区间不包含当前栈指针**
（同一探针在 Win11 上走的是真 API，同一个调用通过）。CPython 的
`hardware_stack_limits()` 把这对值直接喂进递归上限算术，于是 `tstate_set_stack` 的
断言中止（`Fatal Python error: Aborted`，`_testinternalcapi.pyd` / `_test_capi`）。

修法与 `Pss*` 同机制：`PyKexShim.dll` 自实现 `GetCurrentThreadStackLimits`，`fixers.OWN_IMPL_FUNCS` 让它排在 KxBase 之前（`_classify` 与 `patch_core_dlls` 两条路径都优先自研实现）。不依赖任何 Win8 API，也不需要 CRT。

实现上量过两件事（都在这台 Win11 开发机上用真 API 做对照）：

- TEB 的 `StackLimit` 不是可用的下界——它是**已提交边缘**，新起的线程只有几十 KB（实测 `StackBase - StackLimit` = 40 KB），CPython 拿它当 base 会立刻判"unrecoverable stack overflow (used 5 kB)"。
- 真 API 报的 `low` 是 `StackBase − 取整后的栈保留量`：同一进程里 `StackBase = 0x...ECE0000`、`low = 0x...A00000`，差值正好是 3,014,656 字节（= 3,000,000 向上取整到页再加对齐余量）。所以实现改成读运行映像的 PE 头：`GetModuleHandleW(NULL)` → `e_lfanew` → `IMAGE_OPTIONAL_HEADER.SizeOfStackReserve`（PE32+ 在 +72 处 8 字节，PE32 在 +72 处 4 字节），取整到页后从 `StackBase` 往回减；再夹一次 `low <= 当前栈指针`，保证报出的区间一定包含调用线程。实测与真 API 差一个页对齐余量（2.863 vs 2.875 MiB），`_testinternalcapi` 的栈保护用例通过。
- 两个坑记在这里：`__readgsqword(0)` 读到的是 `NT_TIB.ExceptionList`（多数线程为 NULL），TEB 指针在 `NT_TIB.Self`（x64 偏移 0x30，即 `NtCurrentTeb()` 的写法）；另外 `unsigned short` 读出来的 `"MZ"` 是 `0x5A4D`，而字符常量 `'MZ'` 是 `0x4D5A`，两者比较恒为假——写成按字节比较。

已知取舍：工作线程自己的栈保留量在 TEB 里拿不到，实现按运行映像的保留量报，因而对工作线程可能报宽（比它自己的栈大）；代价是深 C 递归在子线程里可能撞到真实栈尾，而不是提前 `RecursionError`。主线程（CPython 启动期唯一会调用的那个）是精确的。

### 6d-bis. W7-02 的收尾：不是栈 API，是用例的算术

上面那步做完，3.15 的 `test_capi` 在真机上仍然 `rc=3`。这一步拿到的是 CRT 断言原文（`ucrtbase` 不导出 `_CrtSetReport*`，所以只能靠断言文本本身）：

```
Assertion failed: ts->c_stack_soft_limit < ts->c_stack_top,
file D:\a\1\s\Modules\_testinternalcapi.c, line 3108
```

出处是 `test_threadstate_set_stack_protection`：它用 `start = sp − size` 造一个假栈再交给 `PyUnstable_ThreadState_SetStackProtection`，而 `tstate_set_stack` 令 `c_stack_top = start + size`、`c_stack_soft_limit = start + 2 × _PyOS_STACK_MARGIN_BYTES`。于是第三条断言等价于 `2M < size`：

| | 常量 | `size = _PyOS_MIN_STACK_SIZE` | `2M` | 断言 |
|---|---|---|---|---|
| 任意构建 | `M = _PyOS_STACK_MARGIN × 8` | `3M` | `2M` | `2M < 3M` 恒成立 |

常量层面不可能失败，所以差异只能在运行期。逐字段实测（ctypes 直接调 `PyUnstable_ThreadState_SetStackProtection`，再按 `_PyThreadStateImpl` 的字段序读内存）：两台机器返回**完全相同**的正确值（`top = start + size`、`soft = start + 2M`、`hard = start + M`），三个偏移 `0x3D0 / 0x3D8 / 0x3E0` 一致。差别在 `_testinternalcapi` 自己算的 `start`：

- Win11：`sp = 0x80C88DF148`，`sp − 7,654,321` 仍是正数，三条断言全过。
- 这台 Win7：`sp = 0x4BEF58`，栈区是 `0x1E0000..0x4C0000`（3 MB 保留量下栈顶只有 5 MB），`sp − 7,654,321` **越过地址 0 回绕**成 `0xFFFFFFFFFFD7A3A7`，于是 `soft = 0xFFFFFFFFFFD7A3A7`、`top = 0x4BEF58`，`soft < top` 为假。前两条断言（`top == start + size`、`hard <= soft`）因为回绕是自洽的，所以恰好只有第三条坏——这与断言文本完全吻合。

也就是说：这是**用例的算术假设**（`size ≤ sp`）在低栈布局下不成立，不是栈区间实现的问题，也不是本包的运行时层——树里保留的官方原版入口 `python315.exe.pyw7orig` 直接跑同样 abort。

修法是抬高栈顶：四个启动器的 `/STACK` 提到 8 MB（§6c 第 2 步），真机上启动器与官方原版入口的 `test_capi` 都从 `rc=3` 变成 `Tests result: SUCCESS`（1,575 项、338 跳过）。

## 7. 明确不支持的项

- `msvcp_win.dll`（依赖 `ResolveDelayLoadedAPI`，Win7 无真实现；且 10240 ucrtbase缺其引用的 `__uncaught_exceptions`）——多数 wheel 不需要它。
- Chromium 系私有 DLL（dwrw10/icuuc/mfdevmgr/mshtmlmedia）。
- 32 位 Python / 32 位子进程注入（KB x86 文件集已备在 `assets/kb2999226/x86/`，如需可做对应的 32 位 PyKexBoot）。
- 调用方自求 CREATE_SUSPENDED 的子进程不注入（永远不恢复就永远不映射 kernel32；文档化的降级场景，实践中极少遇到）。

## 8. 与 VC-LTL5 / YY-Thunks 的关系

- 自研 C 组件全部 CRT-free（`/NODEFAULTLIB`，仅 kernel32.lib），**不需要** VC-LTL5。
- YY-Thunks 的 .obj/.lib 形态只对**链接期**有效，管不到预编译第三方 DLL；其**分析器数据库**（API 基线）是本方案门禁判据，其分析器 exe 可用于人工复核。
- 若未来遇到 Kx* 未覆盖且无法静态重定向的缺口，扩展方向是用 YY-Thunks 源码编一个兜底 DLL（"pythunk.dll" 思路）按同一 IAT 引擎接入；当前版本未包含这一组件。

## 9. 杀软/EDR 注意事项

入口进程不再被远程注入：PyKexLdr 在自己进程内 `LoadLibrary` KexDll/PyKexBoot（0.2.0 起）。运行时层**传播到非启动器子进程**（cmd.exe、python3XX.exe 等）时仍使用 VirtualAllocEx + WriteProcessMemory + CreateRemoteThread 做远程注入，这是杀软/EDR 的重点盯防行为。全部注入目标都是本进程树内的后代进程、载荷是随树分发的白文件，但**部署前务必在目标环境的杀软策略下实测**。纯静态回退路线（`--no-vxkex`）不用任何注入。

## 10. 这套结构的复杂度账（0.2.0 实测；这一轮列出的项目已全部处理）

架构本身只有四层（静态文件层 / 引导 IAT 补丁 / 第三方 wheel 门禁 / 运行时层），工具面只有一个入口
（`build_pack.py`）加一个门禁（`python -m pywin7gate`）。真正的复杂度成本在**同一件事被两处实现**，
这一轮把这些重复逐项消掉了（下表九项都是 0.2.0 里做完的）；剩下的只有外部资产（VxKex/YY-Thunks）的版本选择，不是代码重复：

| 项 | 状态 | 实测依据 |
|---|---|---|
| PE 解析两份实现（`tools/pe_scan.py` 与 `pywin7gate/pe.py`） | 已合并 | 改前后对同一批文件的输出逐字符一致；435 行 → 170 行 |
| 可选后端名单两份（`scan_tree.py` 与门禁） | 已合并 | 移入 `pywin7gate.gate`，两边共用 |
| 整树审计与安装门禁各自判读一遍 | 已合并 | `gate.classify_file()` 成为唯一判读；`scan_tree` 删掉自己的运行时覆盖模型；3.12 树全树 4971 个二进制 27 s，`missing=0` |
| 装包只需两条命令（PyPI + PyTorch CPU 索引） | 已合并 | PyPI 的 Windows torch wheel 就是 CPU 构建，一条 `uv pip install --exact` |
| 3.15 排除清单靠打包时手工记 | 已合并 | 变成 `requirements.txt` 里的 `# skip315` 标记，过滤是一条命令 |
| Scripts 可搬迁的两套做法（`.bat` 包装 / PyKexExe shim） | 已删其一 | `tools/make_stub_bats.py` 删除 |
| 三个 C 组件里重复的助手函数（字符串/路径/日志/CRT 替身） | **已做（0.2.0）** | 244 行重复（PyKexLdr 148 + PyKexExe 67 + PyKexBoot 29）收进 `runtime/pykex.h`，三个组件 `#include "../pykex.h"` 后重编译并复测两棵树 |
| 重定向表两份（C 的 `g_Redirects` 167 条 / Python 的 `RUNTIME_REDIRECT_PAIRS`） | **已做（0.2.0）** | `g_Redirects` 改为 `#include "redirects_gen.inc"`，该文件由 `tools/gen_redirects.py` 从 `fixers.RUNTIME_REDIRECT_PAIRS` 生成（`PyKexBoot/build.bat` 编译前刷新）；S 组检查改为 `gen_redirects.py --check`（生成物不过期） |
| 入口是"桩进程 + 被注入的解释器子进程"两级 | **已做（0.2.0）** | PyKexLdr 改为在自己进程内 `LoadLibrary(KexDll)` → `LoadLibrary(PyKexBoot)` → `LoadLibrary(python3XX.dll)` → 调 `Py_Main(argc, argv)`。少一次进程创建与三轮远程注入；被创建的进程就是执行代码的进程，`mp.Pool` 与 3.12 venv 的两处 sitecustomize 变通随之删除 |

关于"能不能只留静态层"：实测过（同一棵树，4881 个二进制）——运行时层开着时**不需要动任何文件**，
168 个导入靠内存改写；关掉运行时层则要做 74 个文件 / 168 个导入的静态手术。手术本身不贵，
但它随包版本漂移（每次装新包都要重新扫、重新修），而内存改写只有一张 167 行的表。
因此主路线仍然是"引导处静态、其余运行时"；`--no-launcher` 与 `--no-vxkex` 保留为杀软/合规
场景的退路，不是默认。
