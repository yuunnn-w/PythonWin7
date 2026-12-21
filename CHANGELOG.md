# Changelog

本项目遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 的组织方式，
版本号遵循 [语义化版本](https://semver.org/lang/zh-CN/)。

## [0.2.2] - 2026-12-21

按真机复验报告收尾：把报告里剩下的缺陷修完，并把"上游在 Windows 上的失败"、
"测试跑器造成的假失败"和"本包的缺陷"分开记。同一轮里还做了：W7-02 闭环（四个启动器
的栈保留 3 MB → 8 MB）、site-packages 静态重定向从 164 / 161 条收敛到 **0**、
`_find_import` 的多描述符修正、`PyKexShim` 补 `Interlocked*`，以及真机上的完整回归、
第三方检查与性能基准。

### 修复

- **W7-02（阻断，3.15 `Fatal Python error: Aborted`）两步都修完。** 第一步是 `GetCurrentThreadStackLimits`：真机上实测 KxBase 版返回的区间是 `0x160000..0x440000`，而当时主线程栈上一个局部变量的地址是 `0x1849998` —— **区间根本不包含当前栈指针**（Win11 上用的是真 API，所以同一个调用通过）。改成 `PyKexShim.dll` 自实现：`high` 取调用线程 TEB 的 `StackBase`，`low` 按运行映像 PE 头的 `SizeOfStackReserve`（取整到页）回推——真 API 报的就是这个语义（同一进程里 `StackBase - low` 恰好等于取整后的保留量）；再夹一次保证区间包含当前栈指针。`fixers.OWN_IMPL_FUNCS` 让它排在 KxBase 之前（与 W7-05 的 `Pss*` 同一机制）。细节与两个踩到的坑见 `docs/design.md` §6d。
  第二步（本轮）拿到的是 CRT 断言原文，根因不在栈 API 而在**用例自己的算术**：

  ```
  Assertion failed: ts->c_stack_soft_limit < ts->c_stack_top,
  file D:\a\1\s\Modules\_testinternalcapi.c, line 3108
  ```

  出自 `test_threadstate_set_stack_protection`：它用 `sp − size` 造一个假栈（`size = _PyOS_MIN_STACK_SIZE` 与 `7,654,321`）。这台 Win7 的加载器把线程栈放在紧贴低址映像的位置（3 MB 保留量下栈顶只有 `0x4C0000` ≈ 5 MB，`sp = 0x4BEF58`），于是 `sp − 7,654,321` 越过地址 0 回绕，`soft` 变成 `0xFFFFFFFFFFD7A3A7`，`soft < top` 为假（`c_stack_top == start + size` 与 `hard <= soft` 两条都成立，正好只有第三条坏）。逐字段实测：同一个 `PyUnstable_ThreadState_SetStackProtection` 调用在两台机器上返回**完全相同**的正确值，Win11 上栈在高地址（`sp = 0x80C88DF148`）所以不回绕。用树里保留的官方原版入口 `python315.exe.pyw7orig` 直接跑同样 abort，所以不是本包的运行时层。
  修法：四个启动器（`PyKexLdr`/`PyKexLdrW`/`PyKexExe`/`PyKexExeW`）的 `/STACK` 从 3,000,000 提到 **8,388,608**——只占地址空间，commit 仍是 4,096——栈顶升到 ~10 MB，越过回绕点。真机实测：启动器与官方原版入口的 `test_capi` 都从 `rc=3` 变成 `Tests result: SUCCESS`（1,575 项、338 跳过）。
- **W7-04（高，环境变量里的 Unicode 变 `?`）根因是随包 UCRT 的环境初始化**。逐字符比对：原始环境块（`GetEnvironmentStringsW`）与 `GetEnvironmentVariableW` 完好，`os.environ` 与 `_wgetenv` 的值逐字符等于 **cp936 往返结果**（`λόγος` 的 ό/ς、`🐉`、`ä`/`ö` 坏，而恰好能映射的 `λγo`、`é`、`ü`、`€` 完好，所以看起来像随机坏字符）。随包的 10240 版 `_wenviron` 初始化走系统 ANSI 代码页，换成 14393 后两棵树都完全一致。
- **W7-06（中，3.12 路径 venv）**：希腊文路径在 0.2.1 已通过；剩下的**含 Emoji（代理对）路径**与 `\\?\` 目标路径两处失败都随 UCRT 更换消失（`venv create rc=0`，pip 装上）。
- **venv `activate.bat` 特殊字符（报告 §6.4）**：3.12 的模板里 `set _OLD_VIRTUAL_PROMPT=…` / `set PROMPT=__VENV_PROMPT__…` 未加引号，路径含 `&` 时每次激活都打印 `'b)' 不是内部或外部命令`（激活本身仍成功）。build_pack 第 9 步新增 `patch_venv_activate_quoting()`，按 CPython 3.13 的上游写法改成 `set "K=V"`。本机实测：含 `&` 的路径下 stock 模板报错、加引号后干净；3.15 的模板上游已加引号，不受影响。
- **`test_ctypes/test_dllist.py` 大小写（报告 §5.2）**：`ctypes.util.dllist()` 返回的是加载器记下的名字大小写——Win7 上是磁盘上的 `kernel32.dll`，而该用例找的是 `KERNEL32.DLL`，于是在没有故障的机器上判失败。新增 `patch_ctypes_dllist_case()` 改成不区分大小写比较（只有 3.15 树有这个用例；3.12 没有 `ctypes.util.dllist`）。本机对照：Win11 上宿主与本棵树都返回大写，确认不是我们改出来的。

### 随包件变化

- **UCRT**：`ucrtbase.dll` 换成 `10.0.14393.2990`（`assets/ucrt-10.0.14393/`，取自真机 System32 的那一份），23 个 api-set 转发件仍用 KB2999226 原件——这个组合就是真机验证通过的那一组。**"取最新"在这里不成立**：本机 Windows SDK 的 10.0.19041 / 10.0.22621 / 10.0.26100 三份 redist 在真机上实测都会重现码页转换（10.0.19041 那份与 VxKex 预构建的 10.0.19041.789 同属一个版号线，实测一个坏一个干净）。证据与来源记在 `assets/ucrt-10.0.14393/README.txt` 与 `docs/design.md §4`。
- **`PyKexShim.dll`**：新增 `GetCurrentThreadStackLimits` 导出（自实现，见上）；再新增 `InterlockedIncrement` / `InterlockedDecrement`（Win7 的 kernel32 两个都没有，Kx 也没补，vendored CRT 副本按名导入 → 加载器 127）。导出名用 `/EXPORT:` 别名，因为 MSVC 把这两个标识符留给内建函数（C2169）。
- **四个启动器**（`PyKexLdr`/`PyKexLdrW`/`PyKexExe`/`PyKexExeW`）：`/STACK` 3,000,000 → **8,388,608**（W7-02，见上）。
- **`pywin7gate.iatpatch`**：`_find_import()` 原来在第一个同名描述符里找不到就抛错，不再看后面的同名描述符 —— `pipdeptree\_rust.pyd`、`tokenizers\tokenizers.pyd` 各有两个 `KERNEL32.dll` 描述符，于是 `GetSystemTimePreciseAsFileTime` 被误判成"不在导入表里"。改成扫完所有同名描述符再报错（并保留"描述符不存在"与"函数不存在"两种提示）。
- 两棵发布树重新打包，清单哈希同步（`build_pack` 第 1 步与第 9 步）。

### 归入上游 / 测试跑器（不是本包的缺陷）

- **`test_external_inspection`（报告 §4 的"外部线程检查"）**：4 例 `test_empty_native_thread_stack`（30 秒 busy_retry 超时）+ 1 例 `test_future_waiter_has_empty_stack`（KeyError）。根因是该用例要求"外部视图恰好 2 个线程"，而 CPython 自己的测试跑器在 Windows 上会起第三个线程（`WindowsLoadTracker._update_load`）。证据：同一段代码在 `-m test` 下看到 3 个线程，在 `-m unittest` 下 2 个线程且**2 毫秒通过**；换成完全原生的 `python315.dll`（不带任何补丁、不注入引导层）再加 `-I`（不加载 site-packages）也一样失败。功能本身是好的：外部视图能正确认出"Python 栈为空的原生线程"（`status` 标志、帧数、栈顶函数都对），采样分析器/外部调试器这条能力对用户可用。
- **`test_math` / `test_ctypes` 随运行方式变化（报告 §5.1）**：3.12 树在真机上串行与 `-j2` 结论一致且都 SUCCESS；3.15 树仍需第二轮观察。
- **venv 路径含 `%` / `^`**：官方 CPython 同样失败，属 cmd 的限制。
- **`test_ctypes`（3.15 树，40 个 error）：`WinError 206`（`ERROR_FILENAME_EXCED_RANGE`）。** 出现在两个地方：`pywin32.pth` 的 `os.add_dll_directory()`，以及 `ctypes.CDLL(_ctypes_test.pyd)` / 子解释器里的 `import ctypes`（报 `DLL load failed while importing _ctypes`）。边界已查清，都不是本包的缺陷：
  - **官方原版入口同样失败**：`python315.exe.pyw7orig -m test test_ctypes` 也是 40 errors，与本包的启动器一模一样。
  - **3.12 树全过**：`python -m unittest test.test_ctypes` 在 3.12 上是 530 项 `OK`（`concurrent.interpreters` 是 3.14 才有的 API，这条用例本身只在 3.15 存在）。
  - **只有整包跑才复现**：单个子模块（`test_as_parameter` / `test_callbacks` / `test_loading` / `test_pointers` / `test_parameters` / `test_win32` / `test_random_things`）各自全过，单个用例全过，"16/32 个子解释器 × 4 轮"的最小复现也全过；把整个 `test.test_ctypes` 放进一个进程才失败。
  - 已排除的变量：解释器旗标（`-u`、`-W error`、`-bb`、`-E`、`-s` 及组合）、环境块大小（涨到 455 个变量无影响）、已加入的 DLL 目录数（300 个无影响）、当前目录（regrtest 的 worker 临时目录里照常成功）、次线程（`CDLL` 在次线程里正常）。
  错误码出自 VxKex 侧的 `AddDllDirectory` / `LoadLibrary` 路径（`kxbase.dll` 自己的 `Ext_AddDllDirectory` 只可能返回 267/8），需要 VxKex 那边的路径构造才能定位，本包这边只能记录。

### 包侧的两个发现（本轮新查出，都不在报告里）

- **`cv2` 整包缺失**：`opencv-python` 与 `opencv_python_headless` 的 RECORD 都列着 `cv2/…`（各 42 条），树里却只有两个 `.dist-info`，`Lib\site-packages\cv2` 根本不存在；`uv pip install` 于是判定"已安装"（`Checked 1 package`）而什么都不补。成因是这几个 opencv 发行包共享同一批路径，卸掉其中一个（§8 那轮删过 `opencv-contrib-python`）时把共享载荷一起带走了。修法：`uv pip install --reinstall`（两棵树各装那两个包），`import cv2` 恢复到 5.1.0，连带 6 个依赖 cv2 的包（albumentations / albucore / easyocr / camelot_py / pdf2docx / rapidocr_onnxruntime）。
- **WinError 127（`ERROR_PROC_NOT_FOUND`）家族**：`sklearn/_distributor_init.py` 用 `WinDLL(<sklearn>\.libs\msvcp140.dll)` 按**绝对路径**自己加载那份 vendored CRT；那一份（652 KB，较新的 VS 运行时）静态导入 `KERNEL32!CreateFile2`、`CopyFile2`、`GetSystemTimePreciseAsFileTime`，裸 Win7 没有 → 加载器直接 127，任何 hook 都还没参与。同类的文件在 3.12 树里共 **91 个**，涉及 37 个函数，出现最多的三组是 `WaitOnAddress` / `WakeByAddressSingle` / `WakeByAddressAll`（各 43–47 个文件）、`GetSystemTimePreciseAsFileTime`（28）、`CreateFile2`（20）。`kxbase.dll` 把这些全都实现了，所以修法就是门禁已有的静态重定向。真机实测：只改 `sklearn/.libs/msvcp140.dll` 一个文件，`import sklearn` 立刻通过（sklearn 1.10.0 + scipy 1.18.1）。`build_pack` 第 6 步新增 `redirect_site_pe()`：扫 site-packages 的 PE 文件，把落在系统 DLL 上的 Win7 缺失导入逐个指到 `kxbase.dll`（或 `fixers.OWN_IMPL_FUNCS` 的自研实现，优先于 KxBase），幂等——改完的导入名指向确实导出该函数的 DLL，第二轮扫描没有可做项。
  门禁原先把这些文件判为"运行时层覆盖"，这对**加载器拉进来**的模块成立；不成立的是上面这种"包自己按绝对路径打开"的副本，以及 vendored 副本里直接点名系统 Win8+ 函数的导入。
- **静态重定向改用"整描述符换名"优先（本轮）。** 第一版把每个缺失导入都做 donor 交换，结果 `api-ms-win-*` 那一批全都失败（164 / 161 条无目标导入）：这些名字在裸 Win7 上**没有文件**，加载器是在**找 DLL** 时就失败，而不是找函数，donor 技巧（就地改写函数名）无从下手；另外 `pick_donor` 的候选表只覆盖 kernel32/user32 等真系统 DLL，api-set 名字一条都匹配不上。改成按导入描述符分组、**优先整描述符换名**（`fixers.find_kx_retarget` + `IATPatcher.retarget_dll`：把描述符的 DLL 名就地换成 Kx 实现，要求目标导出覆盖该描述符里的每一个名字），只有真系统 DLL 才走 donor 交换，并把 `pick_donor` 的候选来源扩成"目标 OS 上源 DLL 真实导出的名字"（`baseline[dll]`，取最短且放得下的那个）。
  结果：第一版 **164 / 161** 条 → 换成整描述符优先后 **14 / 14**（实修 39 / 35 个文件）→ 再补 `InterlockedIncrement`/`InterlockedDecrement` 的自实现与 `_find_import` 的多描述符修正后 **0 / 0**。`scan_tree` 两棵树 `missing=0 errors=0`、`verify` 0 哈希问题。整描述符换名不需要新节，顺带绕开了"头里没有加节空位"这一类失败。
  剩下两条：casadi 的 `libcasadi.dll` 与 `std-e414687e…dll` 头里没有加节空位（`commit()` 在写盘前抛 `PatchError`，文件不动），真机 `import casadi` 3.8.2 正常，不阻塞。

### 真机复验（2026-12-21，AZUSA-PC：Win7 SP1 6.1.7601、i7-12700 20 逻辑核、64 GB、系统装有 VxKex）

传输：两棵树的压缩包在真机 `certutil -hashfile SHA256` 与构建机一致后才解压使用；0.2.2 的改动用**逐文件哈希差集**就地升级（今天这一轮是 669 / 960 个文件，各打一个 zip；上一轮是 143 / 304）。落地后两棵树的 `pywin7gate verify` 都是 0 hash problems（4446 / 3920 条），与构建机条数一致。

| 项 | 0.2.1 的真机结果 | 0.2.2 的真机结果 |
|---|---|---|
| 验收套件（G0-G5+S） | 13/13 全绿（`scan_tree` `missing=0 errors=0`、门禁 4436 条 0 哈希问题、G5 运行时改写与负对照符合预期） | **13/13 全绿**（两棵树） |
| W7-01 深 C 递归 | 已修并确认：桩的栈保留 3,000,000，`test_call`/`test_descr`/`test_isinstance` → `Tests result: SUCCESS` | 无变化 |
| W7-03 环境透传 | 已修并确认（含 `PYW7_HERMETIC=1` 开关） | 无变化 |
| W7-05 `os.getppid()` | 已修并确认（含两层嵌套的父 PID 核对） | 无变化 |
| W7-07 IDLE HiDPI | 已修并确认（无 `shcore` 时该用例 skip，`test_idle` SUCCESS） | 无变化 |
| W7-08 入口隔离 | 已修并确认 | 无变化 |
| §5.1 `test_math`/`test_ctypes`（3.12） | 串行与 `-j2` 一致且都 SUCCESS | 无变化 |
| **W7-04 环境变量 Unicode** | 逐字符定位到随包 UCRT | **PASS**（两棵树，无一处偏差） |
| **W7-06 Unicode 路径 venv** | Greek 通过；Emoji 与 `\\?\` 目标路径失败 | **四种路径 venv 全通过**（3.12 的 Emoji 也好了） |
| W7-02（3.15 栈保护） | `Fatal Python error: Aborted` | **PASS**：`_testinternalcapi` 探针与 `regrtest test_capi` 两条都过；官方原版入口同样通过 |
| `test_external_inspection` | 与 Win11 同因 | 归入上游/测试跑器（3.15 上是 harness control，`-m test` 与 `-m unittest` 都失败） |
| 探针 FAIL 计数 | 3.12 = 1、3.15 = 7 | **3.12 = 0、3.15 = 3**（剩下的是两条 harness control 与 `S5.1 test_ctypes`） |

**W7-02 已闭环（3.15，真机）。** 上面"修复"段的第二步是它的收尾：把四个启动器的栈保留提到 8 MB 后，真机上 `test_capi` 从 `rc=3`（`Fatal Python error: Aborted`）变成 `Tests result: SUCCESS`，而且**官方原版入口 `python315.exe.pyw7orig` 同样通过**——也就是说这条缺陷从头到尾在 CPython 自己的用例算术里，我们这边要做的是把栈顶抬到回绕点之上。此前排除过的变量（两种 UCRT、`-S -E`、`PYW7HOOK=0`）与三个内部读数（`get_stack_margin()=16384`、`get_recursion_depth()=1`、`get_c_recursion_remaining()=9000`）都保持不变，说明它们本来就不是原因。官方 `python-3.15.3-amd64.exe` 在 Win7 上被 launch condition 挡住（`exit=1`，日志里只有变量表、没有 MSI 计划）这条路没走通，但对照不需要它：树里保留的 `.pyw7orig` 就是官方入口本体。

**3.12 的 `test_capi`**：探针那次报过 `Windows fatal exception: access violation`（`importlib._bootstrap_external._fill_cache`）；单独连跑三次都是 `Tests result: SUCCESS`（4.4 秒 / 677 项），记为偶发，完整回归里再看。

**`activate.bat`**：本轮 site-patch 解决 `&`；真机上 `%`、`^` 路径仍然失败，官方 CPython 同样失败（cmd.exe 的限制），探针已把这两种记为基线事实而不是缺陷。
### 第三方与发行包检查（真机，本轮）

- **`pip check`**：两棵树 `No broken requirements found`。
- **功能冒烟（真调用）**：3.12 → 3 个 FAIL，全是**包自身 API 漂移**（`torchaudio.synchronous_data`、`casadi.opti`→`Opti`、`acoular` 的 trait 类型校验）；3.15 → 10 个 FAIL，除同样那 3 个之外是 7 个**没有 cp315 wheel** 的包（`open3d` / `faiss` / `ctranslate2` / `chromadb` / `cvxpy` / `onnxruntime` / `pyaudio`），属已记录的 3.15 缺口。
- **新增包导入**：3.12 = 39/40（`pyads` 缺 Beckhoff DLL）；3.15 = 37/40（另加 `cantera`、`roslibpy`）。
- **逐个导入每一个已安装发行包**：3.12 = **1029 个包 / 9 个有问题 / 0 卡住**（上一轮是 65 个），3.15 = **975 / 6 / 0**（上一轮是 36 个）。这 9 / 6 个里没有一个是 Win7 适配缺陷：7 个是跑器把带标签的模块文件名当成模块名（`pyodbc.cp312-win_amd64`、`ujson…` 之类），1 个是缺依赖（`adbc_driver_duckdb` 要 `adbc_driver_manager`），1 个是 POSIX 专用（`ptyprocess` 要 `fcntl`）。

### 完整标准库回归（真机，0.2.2：`python -I -m test -j2 --timeout=180 -w`）

| 树 | 测试数 | 失败 | 跳过 | 失败文件 | 报告附录 A 的同类基线 |
|---|---|---|---|---|---|
| 3.12 | 41,282 | 63 | 2,824 | **9** | 24 个文件 |
| 3.15 | 50,488 | 22 | 4,137 | **12** | 25 个文件 |

**3.12 从 24 降到 9。** 消失的：`test_call` / `test_descr` / `test_isinstance`（就是 W7-01 那三项）、`test_calendar`、`test_cmd_line`、`test_cmd_line_script`、`test_compileall`、`test_httpservers`、`test_import`、`test_io`、`test_logging`、`test_posix`、`test_ssl`、`test_strptime`、`test_time`、`test_warnings`、`test.test_pydoc.test_pydoc`。仍在的 9 个：`test_bz2`、`test_importlib`、`test_ntpath`、`test_os`、`test_shutil`、`test_site`、`test_venv`、`test_winconsoleio`、`test_zoneinfo`（其中 `test_bz2`、`test_shutil` 是外部命令缺件，见下）。

**3.15 从 25 降到 12。** 这一轮消失的：`test_capi`（= W7-02，见上）、`test_inspect.test_inspect`、`test_math`、`test_pydoc.test_pydoc`、`test_warnings`，以及更早那轮的 `test_argparse`、`test_cmd_line`、`test_cmd_line_script`、`test_compileall`、`test_idle`（W7-07 的 IDLE 一项）、`test_import`、`test_logging`、`test_repl`、`test_runpy`、`test_subprocess`。仍在的 12 个：`test_bz2`、`test_ctypes`（= 上面那条 `WinError 206`）、`test_external_inspection`、`test_importlib`、`test_io.test_winconsoleio`、`test_locale`、`test_ntpath`、`test_os.test_windows`、`test_profiling`、`test_shutil`、`test_site`、`test_venv`。

两个"新增"的失败文件都不是缺陷：

- `test_platform.test_architecture_via_symlink` 与 `test_sysconfig.test_symlink`：把启动器复制到临时目录再与原件逐字节比 stdout/stderr，差的那一行是 `PyKexLdr: runtime layer not loaded; continuing without it`。本轮把这条提示改成**只在交互控制台上打印、在管道/重定向流里只在 `PYW7DEBUG=1` 时打印**（`PykexLog` 的新规则；解释退出码的那几条仍无条件输出，走 `PykexLogForce`）。改后两棵树复测都通过，3.12 的整轮失败数也从 10 降到 9。
- `test_shutil.test_unzip_zipfile` 与 `test_bz2`（12 个 error）：真机上没有外部 `unzip` / `bunzip2`，两个用例就是调它们，属环境缺件；3.12 与 3.15 表现相同。

`test_subprocess` 在第一轮里报过 1 error/4 failures，重跑那一批 8 个用例全过 —— 记为 `-j2` 下的偶发。

### 真机复验工具

- `tests/win7_probes.py`：按报告编号逐条取证（W7-01…W7-08、§5.1 串并行稳定性、§5.2 基线事实、`dynapi` 动态查询覆盖度）。子进程一律无缓冲输出——被 `abort()` 打死的探针否则会把已经打印的证据一起丢掉（W7-02 第一次就是这样丢掉的）。表头同时打印 `RtlGetVersion`（真实系统）与 `sys.getwindowsversion()`（进程视角）：本树进程在 VxKex 下会把视角报成 **6.2.9200**（`KxBase/verspoof.c` 的 `WinVerSpoof` 默认值，可按程序用 IFEO `KEX_WinVerSpoof` 调整），真机 3.12/3.15 树上实测报的是真实的 6.1.7601，所以那个 9200 只出现在开发机（Win11）一侧。
- `tools/win7_check.bat <树>`：真机一条命令跑完 探针 + 隔离套件 + 验收套件，报告统一落 `logs/`；驱动解释器按 `%PYW7_TEST_PY%` → `py -3` → 姊妹树 的顺序选，不会用被测树自己。
- 一次性诊断脚本（`_work/remote/`，不进发布包）：`envdiag.py`/`envread.py`/`envfix_probe.py`（环境块）、`stackprobe.py`（栈区间与栈指针实测）、`assertprobe.py`（把 CRT 断言引到 stderr）、`emoji_probe.py`（Unicode 路径 venv 分段取证）、`w704_matrix.py`（各启动模式矩阵）、`unwind_probe2.py`（外部视图线程计数）。

## [0.2.1] - 2026-12-20

包清单对齐到今天的最新版；修掉这轮实测暴露的两个缺陷；按 2026-12-20 的 Win7 真机验收
报告改掉启动器的环境策略（W7-03）。

### 包清单（3.12 954 个 / 3.15 904 个，`uv pip freeze` 与锁定一致）

- 升级 **3.12 树 125 项、3.15 树 111 项，0 项降级**（0.2.0 的锁定是 2026-12-15 的快照；
  用同一份 requirements 在 2026-12-20 重解析：torch 2.15→2.16、pymupdf 2.2→2.3、
  cvxpy 1.9.4→1.10、wxpython 4.3.2→4.4、gmsh 4.15→5.0、mypy 2.4→2.5 …）。
- 新增 **asyncssh 2.25.0**（两棵树）。paramiko 已有（5.1.0，即最新）。
- 3.15 补回 **grpcio-tools 1.86.1**：grpcio 1.86 起发 cp315 wheel，而 1.71.2 的 sdist 在本机编不过。
- 删除 **pyautogen / autogen-agentchat / autogen-core / autogen-ext**：它把 protobuf 钉在
  `<6`，挡住 protobuf 7.37 / onnx 1.24 / tensorboard 2.22 / google-api-core 2.46 /
  proto-plus 1.29 / grpcio-tools 1.86（改完 7 个核心包一起到最新）。
- 删除 **acoustics**：0.2.6（2022-07）用 `scipy.special.sph_harm`，SciPy 已删，两棵树
  import 必炸；顺带解锁 scikit-posthocs 0.19→0.20。
- 3.15 删除 **chromadb 0.3.23** 及 `clickhouse-connect` / `hnswlib`：1.x 要 onnxruntime
  （wheel 只到 cp314），能装上的 0.3.23 与 pydantic 2.14 不兼容，import 即失败。
- 去掉 `cachetools<8` 上限（实测 mlflow/pymc 自带同等上界，去掉后锁定不变）；新增
  `protobuf>=7.37.1` 下界（不写时解析器会退回 protobuf 5.x 分支并拖旧 4 个包）。
- 锁定生成命令统一加 `--refresh`：实测热 uv 缓存会给出更旧的非最大解（onnx 1.22 /
  tensorboard 2.20 vs 1.24 / 2.22），两份独立干净缓存结果一致。
- 仍不在最新的 29 项逐条给了原因与代价，见 `docs/packages.md` 附录 B（硬冲突 7 项，
  "单独可升但会让主包后退" 22 项）。

### 包清单第二轮：按验收报告 §8.2/§8.3/§8.5 增删（2026-12-20）

- **新增（两棵树）**：`distributed`、`pytest-timeout`、`tox`、`twine`、`setuptools-scm`、
  `hatchling`、`flit-core`、`poetry-core`、`pip-audit`、`cyclonedx-bom`、`meson`、
  `meson-python`、`scikit-build-core`、`cmake`、`pybind11`、`psycopg[binary]`、
  `djangorestframework`、`django-cors-headers`、`django-filter`、`scrapy`、`ldap3`、
  `pywinrm`、`python-lsp-server`、`jupyterlab-lsp`、`jupyterlab-git`、`myst-parser`、
  `pythonnet`、`pyusb`、`canopen`、`pycomm3`、`python-snap7`、`rasterio`、`rioxarray`、
  `folium`、`thermo`、`scikit-rf`、`asv`（+ 它们的传递依赖，3.12 净增 76 个、3.15 净增 72 个）。
- **3.15 上新增但标 skip315 的**：`cantera`（无 cp315 wheel，sdist 的 CMake 配置失败）、
  `roslibpy`（依赖 autobahn，无 cp315 wheel 且 CFFI 构建失败）。
- **删除（7 个直接依赖 + 连带）**：`opencv-contrib-python`（报告 §8.5：三变体同装 42 个共享
  路径；`opencv-python` 由 ultralytics 带入、`opencv-python-headless` 由 albumentations/OCR
  链带入，两棵树各留这两个）、`screen_brightness_control`（连带旧 shim `pypiwin32`）、
  `mysql-connector-python`（§8.5：MySQL 默认 PyMySQL）、`mpi4py`（两棵树都没有 MPI 运行时，
  import 失败，§8.7）、`weasyprint`（缺 GObject 原生库，import 失败）、`mcp-use`（与 mcp 2.x
  不兼容，import 失败）。
- **`pyads` 试装后移除**：`import pyads` 就要 Beckhoff 的 `TcAdsDll.dll`（TwinCAT 厂商 DLL），
  没有 TwinCAT 的机器装上也是 import 失败——按"装了也用不了就不装"处理。
- **`cmake-gui.exe`**：cmake 轮子带的 GUI 前端依赖 Win10 的 `icuuc.dll`（UCNV_*），门禁拒绝；
  `build_pack` 新增 `prune_unusable` 步骤把它从树里删掉（`cmake.exe` CLI 不受影响）。
  `cmake*.exe` 的 PE 版本号是 6.2（Win8），扫描里报 `version-warn`（由 KxBase 的 CPIW
  bypass 处理，属已知可接受）。
- 两棵树最终数量：**3.12 = 1029 个、3.15 = 975 个**（`uv pip freeze` 与锁定逐条一致，
  本轮两次加包均 0 降级）。
- 报告 §8.5 其余"按 profile 拆分"（Web UI 多套、Agent 框架多套、云 SDK、mlflow 三件套等）
  属产品决策，未动；`pycryptodome`/`pycryptodomex` 各有主包依赖（minio / py7zr），保留。

### 修复

- **升级后陈旧的 vendored 副本（本轮新发现）**：`torch 2.16` 装好后两棵树都
  `ImportError: cannot import name '_stop_profiler_collection'`——`torch/` 根下还留着
  0.2.0 时摊平的 torch 2.15 `torch_python.dll` / `torch_cpu.dll`，加载器先撞到旧的。
  修法：`fixers.refresh_copied_dlls()`（按发行包的 RECORD 认出"不是任何 wheel 的东西"，
  用同包最新的副本覆盖；实测刷新 153 / 101 个）+ `GateContext.vendored_dll()` 选候选时
  优先包自带的 bundle 而不是包目录里的摊平副本。重打包后 `torch 2.16.0+cpu` 实测可用。
- **启动器环境策略（Win7 验收报告 W7-03）**：不再无条件清除 `PYTHONHOME` /
  `PYTHONPATH` / `PYTHONSTARTUP`（`PyKexLdr`、`PyKexExe` 与 `sitecustomize` 三处），
  默认按 CPython 语义透传；`PYW7_HERMETIC=1` 恢复旧的清除行为。外来安装的防护仍在：
  `sitecustomize` 的 PATH 清洗与外来 `sys.path` 条目剔除不变。
  `tests/test_isolation.py` 相应更新（I6/I6b/I7/I7b），现 13 项全过。
- `tests/test_win7_tree.py` 临时目录清理缺 `import shutil`（退出时 NameError），已补。

### 2026-12-20 真机验收报告（Win7 SP1）处理情况

报告：`Win7_Python312_315_验收报告.md`（0.2.0 产物，2026-12-20 在真实 Win7 上测出）。

| 编号 | 状态 | 说明 |
|---|---|---|
| W7-01（阻断，3.12 栈溢出） | **已修，Win11 可复现已闭环** | 根因：启动器 PE 头的栈保留是 MSVC 默认的 **1,048,576 字节**，而官方 `python312.exe` 声明 2,000,000、`python315.exe` 3,000,000。CPython 的 C 递归保护按栈界算 soft limit，1 MB 下深层 C 递归直接撞到保留区末尾 → `STATUS_STACK_OVERFLOW`。修法：`PyKexLdr`/`PyKexLdrW`/`PyKexExe` 链接加 `/STACK:3000000`（取两版官方值的大者），全树重打包。**在本机 Win11 上 0.2.0 的 3.12 树同样复现 `test_call` / `test_descr` / `test_isinstance` 三项崩溃，换成 3 MB 启动器后三项 `Tests result: SUCCESS`。** |
| W7-02（阻断，3.15 `test_capi` 断言） | 待真机复验 | 本机 Win11 用同一棵树跑 `_testinternalcapi.test_threadstate_set_stack_protection()` 通过；该路径的栈范围来自 `GetCurrentThreadStackLimits`（本树经 KxBase：`DeallocationStack..StackBase`，与 Windows 语义一致）。1 MB→3 MB 的栈修复同时把 `hardware_stack_limits` 的范围改成 3 MB，很可能一并消除 Win7 上的断言；若仍复现，下一处要看 KxBase 的 `SetThreadStackGuarantee` 返回值。 |
| W7-03（高，启动器删 PYTHONPATH/PYTHONHOME/PYTHONSTARTUP） | **已修** | `PyKexLdr.c`、`PyKexExe.c`、`sitecustomize.py` 三处不再无条件清除，默认按 CPython 语义透传；`PYW7_HERMETIC=1` 恢复旧行为。`tests/test_isolation.py` 的 I6/I6b/I7/I7b 相应改写，两棵树 13/13 通过。 |
| W7-04（高，环境变量 Unicode 变 `?`） | 待真机定位（探针已就位） | 本机不可复现：经 `python.exe`→子进程链路，emoji/希腊文在 `os.environ` 与子进程里都完整保留。KxBase 的 `GetEnvironmentStringsW` 只是 forward 到 `kernel32`，不是它。新增的 `tests/win7_probes.py` w704 会在同一个进程里并列打印 `os.environ`、`GetEnvironmentVariableW`、CRT `_wgetenv` 与原始环境块（`GetEnvironmentStringsW` 整段），并打印进程实际加载的 `ucrtbase.dll` 与 `python3XX.dll` 路径——Win11 上三者一致且用的是 System32 的 ucrtbase。真机上若只有 `os.environ`/`_wgetenv` 损坏而原始块完好，方向就是报告 §5.1 提到的两种 ucrtbase（包内 vs 系统 VxKex/KxCrt 模拟）之争，而不是启动器。 |
| W7-05（中，3.12 `os.getppid()` WinError 50） | **已修** | CPython 3.12 的 `win32_getppid` 用 `PssCaptureSnapshot`/`PssQuerySnapshot`/`PssFreeSnapshot`（Win8.1+），本树原先把 `KERNEL32.dll!Pss*` 静态重定向到 `kxbase.dll`，而 VxKex 这三个是返回 `ERROR_NOT_SUPPORTED` 的桩 → WinError 50（3.15 改用 `NtQueryInformationProcess` 所以正常）。修法：`runtime/PyKexShim/PyKexShim.c` 实现这三个函数（`NtQueryInformationProcess(ProcessBasicInformation)` 填 `PSS_PROCESS_INFORMATION` 的 `ProcessId`@28 / `ParentProcessId`@32，字段是 DWORD 不是 ULONG_PTR，按 um/processsnapshot.h 对齐），`fixers.OWN_IMPL_FUNCS` 让门禁优先把这三个函数重定向到 `pykexshim.dll`（两个模式都把它拷进树根）；`python312.dll`/`python315.dll` 从 `.pyw7bak` 还原后重新打补丁。**Win11 实测 `os.getppid()` 返回正确父 PID。** |
| W7-06（中，3.12 Unicode 路径 venv 失败） | 部分处理 | 与 W7-04 同源（venv 子进程）。本轮试过把 3.12 的 `Lib/venv/scripts/nt/python.exe` 也换成我们的启动器以统一 3 MB 栈，但实测会让新 venv 的 `ensurepip` 失败（`platformdirs` 的注册表查询抛 `FileNotFoundError`，官方 stub 不会），已回退——3.12 继续用官方 stub（其栈仍是 1 MB，venv 里的深层递归暂不保证）。 |
| W7-07（中，3.15 外部检查/采样/idle DPI） | 部分修复 | `shcore` 在本树重定向表里映射到 `kxuser`（KxUser 实现了 `GetProcessDpiAwareness`）；idle 的 HiDPI 测试直接 `ctypes.OleDLL('shcore')`，Win7 没有这个文件 → build_pack 新增第 9 步的 site-patch，让该测试在 shcore 缺失时 `skipTest`（3.15 已打；3.12 的 idlelib 没有这个测试）。外部线程检查超时、CPU 采样未命中 `cpu_active_worker` 仍待真机调试。 |
| W7-08（中，原版 `python3XX.exe` 崩溃） | **已处理** | build_pack 第 7 步把树根的 `python3XX.exe`/`pythonw3XX.exe` 原地改名为 `*.exe.pyw7orig`（保持在 `python3XX.dll` 旁边——早先移到 `Lib\pyw7bak\` 会让它找不到同目录的 DLL 而报 0xC0000135），对外只承诺启动器入口；`tests/test_win7_tree.py` 的 "real entry" 诊断改去 `.pyw7orig` 找，默认 `--entries stub`，readme.rst 同步说明。 |
| §6.5.1 readme.rst | **已修** | 两棵树根目录的 `readme.rst` 原本是第三方 WMI 包的说明，已替换为 PythonWin7 自身的入口/开关/校验说明。 |
| §6.5.2 3.12 清单 actions 为空 | 说明 | `pywin7-pack-manifest.json` 的 `actions` 两棵树分别是 486 / 418 条（每条带 SHA-256）；报告看到的空 `actions` 是 site-packages 门禁清单里"本来就没问题、无需动作"的条目（`actions: []` 属正常）。 |
| §8 包审计 | 部分处理 | 见上面"包清单"：删 autogen 族 / acoustics / 3.15 的 chromadb 及其依赖，补 asyncssh、3.15 的 grpcio-tools；报告 §8.3 的 35 个候选中**一个都没有加**，已整理进 `docs/packages.md` 的"0.2.1 候选"一节等审阅。报告点名的 `mcp_use 1.7.0`（与 mcp 2.x 不兼容，import 失败）、`weasyprint`（缺 GObject）、`mpi4py`（缺 MPI 运行时）属"装上但不可用/缺原生组件"，需要决定删还是补原生运行时。 |

### 真机复验第一轮（2026-12-21，AZUSA-PC：Win7 SP1 6.1.7601、i7-12700 20 逻辑核、64 GB、系统装有 VxKex）

传输：两棵树的压缩包在真机 `certutil -hashfile SHA256` 与构建机完全一致后才解压使用。

| 项 | 真机结果 |
|---|---|
| 验收套件（G0-G5+S） | **13/13 全绿**：`scan_tree` `missing=0 errors=0`、门禁 `verify` 4436 条 0 哈希问题、G5 运行时改写与负对照都符合预期 |
| W7-01 深 C 递归 | **已修并在真机确认**：桩的 PE 栈保留 3,000,000；`-m test -q test_call test_descr test_isinstance` → `Tests result: SUCCESS`（报告附录 A 的 3.12 24 项里有这三项） |
| W7-03 环境变量透传 | **已修并在真机确认**（含 `PYW7_HERMETIC=1` 开关） |
| W7-05 `os.getppid()` | **已修并在真机确认**（含两层嵌套进程的父 PID 核对） |
| W7-07 IDLE HiDPI | **已修并在真机确认**：`test_idle` 在无 `shcore` 时 SUCCESS（该用例改为 skip） |
| W7-08 入口隔离 | **已修并在真机确认**：只有 `python.exe`/`pythonw.exe` 是入口，`.pyw7orig` 只作诊断 |
| §5.1 `test_math` / `test_ctypes` | 真机上串行与 `-j2` 结论一致且都 SUCCESS —— 报告里"随运行方式变化"的这两项在 0.2.1 上不再复现 |
| W7-06 Unicode 路径 venv | **部分修复**：希腊文路径的 venv 在真机已通过（报告里是失败项）；含 Emoji（代理对）的路径仍失败，`ensurepip` 报 `OSError: [Errno 22] Invalid argument`。已加 `emoji_probe.py` 做完整取证（见下） |
| W7-04 环境变量 Unicode | **根因已定位**（见下） |

**W7-04 根因**：树里带的 `ucrtbase.dll` 是 `10.0.10240.16390`（KB2999226 时代的通用 CRT）。它在初始化 `_wenviron` 时按系统 ANSI 代码页（这台机器是 cp936）转码，不能映射的字符变成 `?`：`λόγος` 的 ό/ς、`🐉`、`ä`/`ö` 都坏，而 `λγo`、`é`、`ü`、`€` 恰好能映射所以看着像"随机坏掉"。同一个进程里 `GetEnvironmentStringsW` 的原始环境块与 `GetEnvironmentVariableW` 都是完好的，且 `os.environ` 的值与 UCRT 的 `_wgetenv` 逐字符相同 —— 损坏发生在 UCRT 的环境初始化，不在我们的启动器（启动器全程用 W 系 API）。把树里的 `ucrtbase.dll` 临时换成系统里较新的 UCRT（这台机器 System32 有一份，VxKex 也带 `10.0.19041.789`），同一探针立刻不再有任何偏差。修法：随包发布新版 UCRT，第一轮先在真机验证（`stage2.bat`）。

**未复现的疑点**：第一轮里 3.12 树的 `test_capi` 在探针下 900 秒超时；单独重跑 `-m test -v -u all --timeout=120 test_capi` 是 677 项 10 秒 SUCCESS。等第二轮看是否复现。

### 真机复验工具（本轮新增）

- `tests/win7_probes.py`：按报告的编号逐条做"取证"探针（W7-01…W7-08 + §5.1 串并行稳定性 + §5.2 基线事实）。
  与验收套件的分工不同：套件判"这棵树好不好"，探针回答"报告里那条在真机上到底发生了什么"——
  打印 PE 栈保留值、进程实际可用的栈区间、原始环境块与 `os.environ`/`GetEnvironmentVariableW`/`_wgetenv`
  的并列结果、venv 在希腊文/Emoji/Shell 元字符路径下的分段失败点（创建 / `--without-pip` / `ensurepip -v`）、
  以及 `test_idle` / `test_external_inspection` / `test_profiling` 的原始 regrtest 输出。
  只用标准库，开发机与真机同一份脚本；`--report` 输出 UTF-8 文件（Win7 控制台是 cp936）。
- `tools/win7_check.bat <树>`：真机上一条命令跑完 探针 + 隔离套件 + 验收套件，报告统一落到 `logs/`；
  驱动解释器按 `%PYW7_TEST_PY%` → `py -3` 选择，不会用被测树自己。

### 验收（开发机，Win11 26300）

- `build_pack.py` 两棵树 RC=0，门禁 `rejected=0 error=0`；`scan_tree.py` `missing=0 errors=0`；
  `pywin7gate verify` 0 hash problems；验收套件两棵树都是 22 passed / 0 failed / 1 skipped；
  隔离 13/13。
- 全量 import 体检（逐个发行包真导入，子进程超时隔离）：3.12 的 954 个里真实失败只有
  `mcp_use 1.7.0`（与 mcp 2.x 不兼容，`RequestContext` 被移走）、`weasyprint`（缺
  GObject 原生库）、`duckdb` 的 `adbc_driver_duckdb` 子模块（可选依赖未装）。
- 功能冒烟（29 项真实调用）：numpy/pandas/scipy/sklearn/torch/torchvision/torchaudio/
  numba/opencv/pyvista/open3d/faiss/casadi/tables/netCDF4/geopandas/librosa/acoular/
  grpc/cvxpy/onnxruntime/paramiko/asyncssh/PyQt5/wxPython/pyaudio 全通过。

## [0.2.0] - 2026-12-15

针对 `python312-win7-issue-report.md`（裸 Win7 SP1 实机排查报告 v3）的修复，
加上一次完整的发布构建（Python 3.12.10 与 3.15.3 两棵树）与包清单重做。

### 修复

- **运行时层（P1 的根因路径）**：报告里"第二层及更深的 `python.exe` 子进程在退出阶段崩
  `0xC0000005`"来自对**已经由启动器注入过的 stub 子进程再做一次 watcher 注入**：第二次注入
  可能正好落在该子进程正在退出时（`LoadLibrary` 在 `LdrShutdownProcess` 里执行会以访问违例结束
  进程，父进程读到 `0xC0000005`）。修法三道：watcher 注入前先判目标进程是否仍在运行
  （`GetExitCodeProcess`）、是否已经带 `KexDll.dll`（一次 Toolhelp 快照同时判定 kernel32 与
  kexdll，`inject-skip-exiting` / `inject-kexdll-present` / `inject-boot-done` 计数进
  `PYW7DEBUG=1` 日志）；子进程本身是启动器 stub 的（`PykexChildIsLauncher`，按点号命名的
  `python*.exe`）不再调度注入——它自己会在进程内加载运行时层（见下面的 PyKexLdr 改动）。
- **venv 的可搬迁缺口（报告 §4）**：`pywin7gate shims` 与 `pywin7gate pip install`
  在 venv 内也能工作了——PyKexExe stub 从 venv 的来源树取（`sys.prefix` → base
  prefix → `pyvenv.cfg` 的 `home`）；`Lib\sitecustomize.py` 的搬迁兜底网扩展到活动
  venv 的 `Scripts`（独立 `.pyw7loc` 戳记，只在搬家后触发一次）。
- **门禁可判定性（报告 P3/P7）**：每条修不了的缺口现在写入结构化 `blockers`
  （kind / dll / funcs / 原因）；`status` 按包分组打印原因与 blocker 类型统计，并把
  "靠运行时层改写、不需要动文件"的文件数单独列出；`verify` 与 `status` 统一口径；
  新增 `status --detail` 与 `rejected [substr]` 看完整明细。
- **验收套件判据（报告 P3/P6/§1）**：判据从"返回码为 0"改为语义标记，`CRASHED`
  （带 NT 状态名）、`NO-VERDICT`（探针没给出结论）与 `FAIL` 分列；存在性探测改用
  `importlib.metadata`；G0–G5 对每个入口（`python.exe` 与 `python3XX.exe`）分别跑并
  标注，避免"测的是工具不是树"；G3 增加 `Pool` / `ProcessPoolExecutor` / `Manager`；
  G4 增加 venv 搬家后的解释器与 `Scripts` shim 回归；G5 使用未打磁盘补丁的探针副本
  并显式报告"该文件已被静态修过"；harness 不再用管道捕获会派生孙进程的探针（改为
  写文件 + 超时后 `taskkill /T` 杀整棵子树——报告 §3 的坑）；新增 `--report <file>`
  以 UTF-8 落盘。
- **`test_isolation.py`（报告 P6）**：探针进程崩溃、无输出、断言失败三类结果分开
  报告，不再出现 `probe failed:` 后面什么都没有。
- **门禁复检判据（本轮新发现的缺陷）**：修完之后再扫一遍时，旧代码用的是"只要还有
  未解析的导入就拒"，而不是决策时那套"包内自带 / 运行时层覆盖 / 可重定向"判据，
  于是大量本来靠运行时层就够了的文件被误判为"装不了"。现在决策与复检共用同一个
  `_classify()`。抽样复判 25 个旧版拒装文件：15 个是误判（包括 bcrypt / dulwich /
  caio / chromadb / CoolProp / cryptography / fastuuid 这一整类 Rust 轮子里常见的
  `api-ms-win-core-synch!WaitOnAddress` 缺口），10 个是真缺口。
- **可选后端不算失败**：MPI / MATLAB / 商业求解器 SDK（casadi 的 snopt、knitro、
  ma27…）/ 调试 CRT（`ucrtbased.dll`）/ PyQt5 未附带的 Qt5 3D·WebEngine 模块这类
  "在原生 Windows 上同样不存在"的提供方 DLL，改为标注 `optional-absent` 而不拒装。
  这份名单原先只在 `tools/scan_tree.py` 里，现移到 `pywin7gate.gate` 供两边共用。
- **门禁复杂度**：旧实现对每个二进制重新构造一次"树根 + DLLs + 该文件所在目录"的
  导出索引，并对每个未知 DLL 重新 `os.walk` 整个 site-packages —— 一棵 4881 个二进制
  的树因此要跑 20 分钟以上。改为按目录缓存索引 + 一次性建 site-packages 的 DLL 名单
  索引后，实测同一棵树 **577 ms/文件 → 6 ms/文件**，全树扫描 21 s。
- **整条描述符换名优先于逐函数重定向**（`fixers.find_kx_retarget` +
  `iatpatch.retarget_dll`）：当某个 `Kx*.dll` 覆盖了对应系统 DLL 在 Win7 上的全部导出
  并补上缺的函数时，直接把整条导入描述符指向它。原先只有"把函数名改写成一个 Win7
  上确实存在的捐赠名、再追加一条描述符"这一种做法，而它要求捐赠名不比原函数名长：
  `bcryptprimitives.dll!ProcessPrng`（marimo 自带的 `rg.exe`）和
  `dxgi.dll!CreateDXGIFactory2`（winpty 的 `OpenConsole.exe`）因此报
  `no built-in donor ... short enough to fit`。已核对 `KxCryp` / `KxDx` 的实测导出表
  （KxCryp 有 bcryptprimitives 在 Win7 上的全部 6 个导出 + ProcessPrng，
  KxDx 有 CreateDXGIFactory1/2）。
- **重定向目标必须真的提供那个函数**：`api-ms-win-core-winrt-* → kxcom` 这类名字级
  换表过去只检查目标在不在树里，不检查它是否导出被导入的函数。KxCom 实现的是
  `RoInitialize` / `RoUninitialize`，而 `RoRegisterForApartmentShutdown` /
  `RoUnregisterForApartmentShutdown` / `RoGetApartmentIdentifier` 是 Win8+ 的 WinRT
  函数，Win7 与 VxKex 都没有 —— "名字能换"不等于"能加载"。现在按导出表判定并写进
  blocker（与 `tools/scan_tree.py` 同一口径）。
- **包内兄弟扩展模块**：`axdebug.pyd` 静态导入 `axscript.pyd`（pywin32 的另一目录）
  过去被判 `DLL not found`，因为 site-packages 的提供方索引只收 `.dll`。现在也收
  `.pyd`，与处理包内自带的第三方 DLL 一样私有部署一份。
- **重打包前先清门禁 manifest 的陈旧条目**（`build_pack.py` 第 6 步）：包换版本之后，
  上一次 gate 记下哈希的文件已经不在树里，`verify` 会把它们报成一堆假的"哈希不一致"
  （实测 5617 条里 460 条）。
- **验收套件自己的两个 bug**（这轮跑出来的，不是树的问题）：
  1. `run_py(vpy, "-m pywin7gate shims", script=True)` 把三个参数当成一个 argv 交给
     解释器，Python 解析成 `-m` 带一个空模块名，于是 G4 的"在 venv 里跑
     `pywin7gate shims`"永远失败，输出 `No module named  pywin7gate shims`。现在按列表传。
  2. `real_interpreter()` 用主版本的小号拼候选名（`3.15` → `python15.exe`），找不到
     就只跑 stub 入口 —— 也就是说之前每次"两个入口分别测"实际只测了 `python.exe`，
     真正的 `python3XX.exe` 入口从没被驱动过。现在直接按 `python3\d+\.exe` 找，
     3.12 / 3.15 两棵树的 G0/G1 在 `stub` 与 `real` 两个入口下都通过。
- **G4 的 venv shim 检查现在会记录结论**：以前"已经转换过"这条路径直接往下走，不写
  任何一行结果，验收报告里看不到它到底成没成。
- **`--report <file>` 以前一直是空文件**：`main()` 里定义了收集输出的 `Tee`，却没有把它
  装到 `sys.stdout` 上，报告文件只有一个换行。现在 `Tee` 真正转发并留一份副本，
  验收报告能完整落盘（带去 Win7 目标机的就是这份）。
- **`mp.Pool` / `ProcessPoolExecutor` 在本树里永远拿不到结果（新发现的缺陷，不是报告里的）**：
  旧结构的入口是 PyKexLdr 桩、真解释器是它创建的同级 `python3XX.exe`，`sys.executable` 与
  `sys._base_executable` 都指向桩；multiprocessing 重新拉起 `sys.executable` 之后，真正执行子进程代码的
  进程是创建管道句柄那个进程的**孙子**，跨这一层复制句柄被拒绝（`multiprocessing.reduction.duplicate`
  → `_winapi.DuplicateHandle` → `PermissionError: [WinError 5]`），池无限重生。`mp.Process`（显式
  `Pipe`）、`mp.Manager`、`subprocess` 都不受影响，所以现象看起来像"某些多进程能用、池不能用"。
  一度在 sitecustomize 里用 `sys._base_executable` 重定向绕过，但那又牵出 3.12 venv 复制解释器副本、
  找不到私有 CRT 的回归 —— 两处变通都撤掉了，改成从根上修：**PyKexLdr 改为在自己进程内加载解释器
  DLL 并调 `Py_Main`**（见下一条），被创建的进程就是执行代码的进程，池与 venv 都回到自然行为。
- **PyKexLdr 从"桩 + 被注入的子进程"改成进程内加载（"值得做但没做"里最重的一条，这轮做了）**：
  启动器现在 `LoadLibraryExW(KexDll.dll)` → `LoadLibraryExW(PyKexBoot.dll)` → `LoadLibraryExW(python3XX.dll)`
  → `GetProcAddress("Py_Main")`，用 `CommandLineToArgvW(GetCommandLineW())` 得到 argc/argv 调它并以其返回码退出
  （原来的 `python3XX.exe` 做的全部事情就是调这一个导出）。好处：入口进程不再被远程注入、少一次进程创建
  与三轮注入往返、multiprocessing 的子进程模型恢复正常、3.12 venv 不再复制解释器副本；`PyKexBoot` 的传播
  hook 现在由启动器进程自己安装（它本身就是解释器），其 launcher 子进程仍由 `PykexChildIsLauncher` 跳过注入
  （子进程自己会加载）。`LOAD_WITH_ALTERED_SEARCH_PATH` 保证 venv Scripts 里的启动器副本也能找到树根私有
  DLL。两棵树的 G0–G5+S 与隔离套件在改动后重跑通过（数字见"验证记录"）。
- **`PykexChildIsLauncher` 的进程参数结构体偏移错了 8 字节（间歇性 `0xC0000005` 的根因）**：
  PyKexBoot 判断"子进程是不是启动器 stub"时读的是 `RTL_USER_PROCESS_PARAMETERS.ImagePathName`，
  但结构体里多写了一个不存在的 `HANDLE SystemRoot` 字段，于是按 0x68 去读——那其实是
  `CommandLine`（`"python.exe -c ..."` 带参数，永远不像一个 exe 文件名），函数永远返回 FALSE。
  结果每个由解释器拉起的 `python.exe` 子进程都被 watcher 当成普通子进程再注入一次；0.2.0 起
  启动器子进程自己会在进程内加载 KexDll/PyKexBoot，两边同时 LoadLibrary 偶发撞车（实测约每
  3~25 次探针崩一次，`_work/g3p_crash.log` 的 `create-child` 而不是 `create-child-stub-skip` 是证据）。
  用活进程的 PEB 读了一遍真实偏移（0x60，Win11 26300 与 Win7 一致），去掉那个字段并把静态断言
  改成 0x60；重编译后 25/25 次池探针稳定通过。
- **已打包树里的运行时二进制"存在即最新"的毛病**（`build_pack.py` 第 7/8 步）：旧代码只在
  树里没有文件时才复制，而启动器 exe 早就有"哈希不同就换新的"逻辑。结果是重编译之后两棵树里
  仍然带着上一版 PyKexBoot（3.12 树实测如此）和上一版 PyKexExe stub（3.15 树实测如此）——
  运行时层的修复悄悄没有生效，而且一切照常启动。现在 `PyKexBoot.dll` 与 `copy_set()` 的
  PyKexExe/PyKexExeW 都按 SHA-256 比对，不同就换并写 `refreshed: stale build`，随后 411 个
  Scripts shim 的前缀随之刷新。
- **jupyterlab 升到 4.7.0 后 node 探测补丁不再施加**：`build_pack` 第 9 步的补丁是往
  `_node_check` / `_yarn_config` 的函数体里插 `try/finally`，靠四段上游代码原文当锚点；
  4.7.0 给这两个函数加了类型标注，锚点失配，工具只打印"layout drifted"就跳过了 ——
  真机上那个"node.exe 无法定位入口"的模态框会回来。现在改为在模块**末尾**重绑这两个名字
  （调用点都是运行时按模块名解析），不再依赖任何上游函数体文本，升级不会再把补丁弄丢。
  实测两棵树的 `jupyterlab/commands.py` 补丁施加成功，`_yarn_config()` 经包装层返回
  `{'yarn config': …, 'npm config': …}` 原契约不变。做法写进了 `docs/playbook.md` §4b。
- **两套套件不再在系统临时目录里留一堆垃圾**：`test_win7_tree.py` / `test_isolation.py`
  用 `tempfile.mkdtemp` 建探针目录、venv、伪造的外来 Anaconda，然后就地不管了
  （实测一次完整验收后 `%TEMP%` 里留下 `pyw7venv_*` / `pyw7probe_*` / `pyw7pool_*` 好几份）。
  现在统一经 `_mktmp()` 登记、退出时 `shutil.rmtree(..., ignore_errors=True)` 清掉；
  要留着看失败现场就设 `PYW7_KEEP_TMP=1`。
- **两棵树的 Qt5 可选模块口径统一**：`Qt53DRender.dll` / `Qt53DInput.dll`（Qt 3D 与
  QML Scene3D 插件）要 `Qt5Concurrent.dll` / `Qt5Gamepad.dll`，而 `pyqt5-qt5` 的 wheel
  从来不附带这两个模块 —— 任何 Windows 上的 pip PyQt5 都加载不了它们。3.12 树之所以"没有
  这个问题"，是因为更早的打包过程曾把 `qt5-applications` 里的副本摊平过来；那个包在 0.2.0
  被移除后，这些副本成了没有来源的残留（7 个文件），已删除，两个提供方名字进入
  `OPTIONAL_PROVIDERS`，于是两棵树对同一组文件的判定一致（都是 `optional-absent`）。

### 合并与移除的重复实现

- `tools/pe_scan.py` 原本自带一份 PE 解析器（`PEFile`/`ExtraDllIndex`/`scan_file`），
  与 `src/pywin7gate/pe.py` 是逐字重复的第二份，文件里还写着"改动时要保持同步"。
  现在它直接 import `pywin7gate.pe`，只保留自己独有的部分（读 YY-Thunks 原始
  `Config/<arch>/<build>.txt` 基线 + CLI）：435 行 → 170 行。改前后对同一批文件
  （python312.dll、_ssl.pyd、bcrypt 的 pyd、python315.dll）的输出逐字符一致。
- 可选后端名单（见上）从 `tools/scan_tree.py` 移入 `pywin7gate.gate`，两边共用。
- **整树审计与安装门禁现在共用同一次判读**：新增 `gate.classify_file(path, ctx)`
  （扫描 + `_classify` 的决策 + 该树实际采用的运行时/静态口径），`gate_file()` 用它做修复前的
  判读和修复后的复检，`tools/scan_tree.py` 用它做全树审计。`scan_tree.py` 自己那份
  "运行时是否覆盖"的判断（`runtime_cover_checker` + 直接读 `RUNTIME_REDIRECT_PAIRS` + 自己查
  Kx 导出表）删除；`_classify` 另外产出一个机器可读的 `covers` 列表（kind = `pack-covered` /
  `runtime-cover` / `retarget-static` / `redirect-static` / `vendored-copy` / `optional-absent`），
  报告按 kind 分桶，不再靠解析提示字符串。原来两个工具对同一个文件可能给出不同结论
  （0.1.x 里这类"口径漂移"修过两次），现在不可能。实测 3.12 树全树 4971 个二进制 27 s，
  `missing=0`；`--static-only` 现在给的是"静态层单独要改多少处"这个有用的数字，而不是把
  运行时层能覆盖的导入一律算成失败。
- `Lib\sitecustomize.py` 的两段搬迁兜底网（树根 / 活动 venv）原来各自读写一遍
  `Scripts\.pyw7loc`，现在共用 `_pyw7_stamp_check()` / `_pyw7_stamp_write()`；两段仍然各自
  一个 `try` —— 一边出错不能把另一边带下去。
- 删除 `tools/make_stub_bats.py`（140 行）：它给 `Scripts\*.exe` 生成相对路径的 `.bat`
  包装，是 `pywin7gate.shims` 之前的另一套做法；`shims.py` 直接把 shim 换成 PyKexExe 布局
  （不产生第二层文件），仓库里没有别处用到它，两棵树里也没有它生成的文件。
- 3.15 树的"哪些包不能装"从打包时的手工操作变成清单里的机器可读标记：
  `examples/requirements.txt` 里这些行带 `# skip315 <原因>`，生成 3.15 锁定就是
  `findstr /V skip315` 一条过滤 + 一次 `uv pip compile`。原因写在被排除的那一行旁边，
  不再需要在文档里维护第二份列表（`docs/packages.md` 的表是它的解释版）。
- **C 侧重复助手函数收进 `runtime/pykex.h`**：`memset`/`memcpy`、宽字符/ANSI 字符串助手、`PykexDirNameW`、
  `PykexFileExists`、`PykexBaseNameW`、`PykexLog` 等原来在 PyKexLdr / PyKexExe / PyKexBoot 三个文件里各写一遍
  （实测 244 行重复），现在只在一处；三个组件都 `#include "../pykex.h"` 后重新编译。
- **重定向表只剩一个来源**：`PyKexBoot.c` 里 167 行的 `g_Redirects[]` 改为 `#include "redirects_gen.inc"`，
  该文件由新脚本 `tools/gen_redirects.py` 从 `pywin7gate.fixers.RUNTIME_REDIRECT_PAIRS` 生成
  （`PyKexBoot/build.bat` 每次编译前刷新）；S 组那条用正则解析 C 源码的同步测试改成 `gen_redirects.py --check`
  （只检查生成物是否过期）。改前先确认原表与 Python 列表逐条一致（167/167）。
- 版本标识统一到一处：`pywin7gate.__version__ = "0.2.0"`，`build_pack.py` 把它写进
  每棵树的 `pywin7-pack-manifest.json`（新增 `toolkit` 字段），`pywin7gate status`
  也打印它 —— 一棵发布树用的是哪一版工具链从此可以查。

### 包清单

选版规则改成可复现的一条：**核心栈必须最新；其余每个包也逐个尝试到自己的最新；
挡住核心包的包直接不装。**这一轮的实现方式是：生成锁定 → 把清单里的主要包逐个与
PyPI 当时的最新稳定版比对 → 对不在最新的每一个用 `--constraint 包==最新` 强制试一遍 →
解析得过就采纳、过不去就把解析器给的原因逐条记下（`docs/packages.md` 附录 B）。
结果：抽查的 91 个主要包里，3.12 树 **4 个**不在最新、3.15 树 **5 个**；抽查没覆盖到的
那些不在最新的包（protobuf/tensorboard/typer/importlib-metadata/…）逐条列在
`docs/packages.md` 附录 B，每一条都有解析器给出的原因；
核心栈（numpy 2.5.5 / scipy 1.18.1 / pandas 3.1.2 / matplotlib 3.11.2 /
scikit-learn 1.10.0 / numba 0.68.1 / polars 2.2.0 / duckdb 2.0.1 / opencv 5.1.0.95 /
Pillow 13.0.0 / torch 2.15.0 + torchvision 0.29.2 + torchaudio 2.11.1）两棵树一致且都是最新。

- 移除（各自挡住一个核心包，或本身已到不了可用版本）：`ydata-profiling`
  （numpy<2.4、pandas<3）、`sktime`（最新与 scikit-learn 1.10 不兼容，能装的
  0.8.0 又没有 wheel 且 sdist 构建失败）、`lifelines`（pandas<3）、
  `statsforecast`（pandas<3）、`pygwalker`（duckdb<2）、`moviepy`（pillow<12）、
  `rpaframework`（pywin32<=311）。`sfepy`（sdist 构建失败）与 `ansys-mapdl-core`
  （依赖的 `ansys-api-mapdl-v0` 的 `python_requires` 非法且无 wheel）不是被选掉的，
  是装不上。理由都写进了 `examples/requirements.txt` 与 `docs/packages.md`。
- 新增两份完全锁定的清单：`lock_cp312.txt`（958 条）与 `lock_cp315.txt`（910 条），
  作为发布的事实来源；两份都由 `examples/requirements.txt`（417 个顶层条目，3.15 用其中
  399 个）直接生成，命令写在每个锁定文件的头部；`docs/packages.md` 的离线分发步骤改为
  直接对着锁定文件下载。
- **锁定改为重新生成，不再手工删条目**。上一版的锁定是在解析结果上手工摘掉若干包的，
  结果留下 11 个没有任何东西依赖的孤儿（`pyvistaqt`、`qtpy`、`pybind11`、`cons`、`etuples`、
  `logical-unification`、`minikanren`、`multipledispatch`、`databricks-cli`、
  `prometheus-flask-exporter`、`querystring-parser` —— 它们其实属于早已去掉的 `sdynpy`
  和 `mlflow` 1.x）。重新生成后它们自然消失，顺带把该轮所有能提升的版本一起提升。
- 去掉 PyTorch 的 CPU 专用索引这条特例。旧文档说"PyPI 无纯 CPU 版 torch"，实测不成立：
  PyPI 上 `torch-2.15.0-cp312-cp312-win_amd64.whl`（126.7 MB）解开后 `torch/lib` 里只有
  `torch_cpu.dll` / `torch_python.dll` / `c10.dll` 这些，没有任何 cuDNN/cuBLAS/cudart，
  依赖列表里也没有 `nvidia-*`，而 wheel 自带的版本号本身就写着 `2.15.0+cpu`。
  因此 `examples/requirements-torch-cpu.txt`（单独一个索引源 + 本地版本号）删除，
  torch / torchvision / torchaudio 直接进 `examples/requirements.txt`；安装命令退化成
  一条 `uv pip install --python <树>\python.exe -r <lock> --exact`。附带的好处是
  装出来的东西与锁定文件逐条一致：3.12 树 958 条、3.15 树 910 条，`uv pip freeze`
  与锁定 diff 为空（之前因为 `+cpu` 本地版本号，这两份永远对不上）。
  三件套在两个版本上实测导入并跑通线性层前向、`transforms.Normalize`、
  `torchaudio.transforms.Resample` 与 `DataLoader`。
- 3.15 树的缺口逐条查过上游文件列表（2026-12-15），根因是**一类**而不是十几个：
  `onnxruntime` 的 Windows wheel 只到 `cp314`，而 `open3d`（自身也没有 cp315 轮子）、
  `faster-whisper`、`rapidocr-onnxruntime`、`langchain-chroma`、新版 `chromadb`、
  新版 `markitdown`（经 `magika`）、`pymupdf>=2.2` 都要它。另外这些包本身没有 cp315 的
  `win_amd64` wheel 且 sdist 在本机构建失败：`h5py`、`catboost`、`faiss-cpu`、`gensim`、
  `grpcio-tools`、`kornia`（无任何 Windows wheel）、`pyamg`、`pyaudio`、`pyLife`、
  `sdynpy`、`fasttext-wheel`、`cadquery`（经 `cadquery-ocp`，只到 cp314）。
  它们现在在 `examples/requirements.txt` 里带 `# skip315 <原因>` 标记，生成 3.15 锁定时
  一条 `findstr /V skip315` 就过滤掉，`lock_cp315.txt` 本身能一条命令装通。
- 这一轮把几处本来不必要的压制解开了（两棵树都到了最新）：`jupyterlab` 4.6.7→4.7.0、
  `notebook` 7.6.6→7.7.0、`python-dateutil` 2.9.0.post0→4.0.0、`boto3`/`botocore`、
  `holidays`、`grpcio`、`cantools` 45.4→46.0、`cytriangle` 2.0→3.0.2、`anthropic`、
  `fastapi`、`google-auth`、`librosa`、`s3transfer`、`safehttpx`、`posthog`、
  `py-key-value-aio`；3.15 树里另有 `mlflow` 1.27.0→3.18.1、`pymc` 5.27.1→6.5.0、
  `pytensor` 2.37.0→3.4.1、`sphinx` 9.1.1→9.2.0、`pyema`/`sdypy-ema`、`pyuff`。
  做法是把两个"顶层列表里的旧版"换成一处有意的钉住：`cachetools<8`（`mlflow-skinny>=3`
  与 `pymc>=6` 都要 `cachetools<8`，不钉住就三件一起退到旧版）。
- 三处有意的钉住写进了清单本身：`pyinstaller<6`（Win7 目标机硬性要求）、
  `cadquery==2.8.0`（保住 CAD 栈最新：`cadquery-ocp 7.9.3.1` + trame 查看器；代价是
  3.12 树的 `vtk` 被它的 `vtk==9.6.2` 精确锁定，3.15 树没有 cadquery 所以那里的 vtk
  是 9.7.2）、`cachetools<8`（见上）。其余压制（protobuf/onnx/tensorboard/typer/
  importlib-metadata/langchain-mcp-adapters/mcp-use/uncertainties/mpmath/sphinx/pyema…）
  每一条都用 `--constraint` 强制试到了上游最新，失败原因逐条记在
  `docs/packages.md` 附录 B —— 没有一条是"默认接受旧版"。
- 审阅后收录了 21 个候选包（`examples/requirements.txt` 第二十三节）：来源是那份 Python 3.7 环境
  清单里我们原本没有的 8 个（`acoular`、`traits`、`jupyter`、`jupyter-console`、`maturin`、
  `PyLaTeX`、`bleach`、`ordered-set`）和覆盖面核对表里找到的 13 个（`cvxpy`、`pyoptinterface`、
  `numdifftools`、`periodictable`、`asteval`、`pygame`、`geopandas`、`pandas-stubs`、
  `scikit-fuzzy`、`pyshark`、`html5lib`、`azure-storage-blob`、`mysql-connector-python`）。
  两棵树都装上并实测：`acoular 26.8` 在两棵树都能 import 并算出 CSM（`TimeSamples → PowerSpectra`，
  3.15 上它声明 `Requires-Python <3.15` 但纯 Python wheel 实际可用）；`pygame` 与 `cvxpy` 在 3.15 树
  被 `skip315` 挡掉（依赖要现场编译且本机失败，见 `docs/packages.md`「3.15 树的实际缺口」）。
  按规则没有收录的：`scikit-survival`（把 scikit-learn 压到 1.9.1）、`s3fs`、`kivy`（压低
  boto3/dateutil），以及 3.7 清单里的 5 个遗留（`backcall`、`pickleshare`、`pkgutil-resolve-name`、
  `backports.zoneinfo`、`PyPDF2`）。来源、来历（作者/仓库/许可证）与理由写在 `docs/packages.md`
  「候选清单」一节。锁定条数因此变为 3.12 树 958 条、3.15 树 910 条。
- 发布构建正确性：升级过包版本的树里留着旧版本的 vendored 二进制（vtk 的
  `*-9.7.2.dll` 与 `*-9.2-<hash>.dll` 共 235 个文件），它们引用的是已经不存在的
  哈希名，`scan_tree` 因此报出 123 条假缺口。清掉这些残留、并删掉 Qt 工具包移除后
  失去来源的 7 个摊平副本之后，两棵树的全树扫描都是 `missing=0`、`errors=0`。
  `uv pip install --exact` 只保证包集合一致，不保证文件一致 —— 这一点写进了
  `docs/playbook.md`。
- 移除 `pyqt5-tools` / `qt5-tools` / `qt5-applications`：它们是 Qt Designer 工具而不是
  运行时依赖，附带约 2 GB 的 Qt5 工具二进制；其中 `qt5_applications\Qt\bin\vccorlib140.dll`
  导入 `api-ms-win-core-winrt-l1-1-0.dll!Ro*ForApartmentShutdown` —— Win7 没有这三个
  导出，KxCom 也没有（它只实现 `RoInitialize`/`RoUninitialize`），是两棵树里唯一一条
  静态与运行时都救不了的导入，而树里没有任何包用到这条链。PyQt5 本体保留（它那套
  Qt5 二进制门禁全通过）。
- `openseespy` 只保留在 3.12 树：它的 `opensees.pyd` 直接链接 `python312.dll`，
  在 3.15 树上 `import` 报 `DLL load failed`（3.12 树实测可用）。
### 运行时资产与上游版本（复核结论）

- **不需要新增任何 Windows 补丁包**。树里唯一的系统级依赖是 UCRT 文件集
  （KB2999226 的 10.0.10240.16390 私有部署，不装 KB 本身）与 MSVC redist 四个 DLL；
  本轮把两棵树的全部二进制对裸 Win7 SP1 基线重扫了一遍，没有出现需要别的 KB 才能补的导入。
  `KB2533623`（`GetSystemTimePreciseAsFileTime` 那个）依旧不部署：它改的是系统文件，
  与"零系统足迹"相冲，而 KxBase 已经覆盖这个函数。
- VxKex 继续分发 **1.2.3.2462**（不升到 1.2.3.2466），YY-Thunks 继续用 v1.2.2 生成的基线。
  逐名比对与扫描结果、以及为什么不换，写在 `third_party/README.md` 的「上游版本核对」；
  那里也记了本机 Defender 把 2466 安装包标记为 `ERROR_VIRUS_INFECTED` 这一部署注意事项。

### 验证记录

开发机 Windows 11 26300 + VS2022；两棵树都是官方安装版直接改造（3.12.10 / 3.15.3），
每棵树跑的是同一套命令：`uv pip install --exact` → `tools/build_pack.py` →
`tests/test_win7_tree.py`（G0–G5+S，默认 `--entries stub,real`）→ `tests/test_isolation.py`。

| | Python 3.12.10 树 | Python 3.15.3 树 |
|---|---|---|
| `uv pip install --exact` | 通过，958 条与锁定一致 | 通过，910 条与锁定一致 |
| `build_pack.py` | RC=0；门禁 `ok=4 fixed=1 rejected=0 error=0`；424 个 shim 刷新为新的 PyKexExe stub | RC=0；门禁 `ok=4 fixed=1 rejected=0 error=0`；411 个 shim 已是可搬迁形态 |
| 整树静态扫描（S） | `scanned=5133 missing=0 errors=0`；runtime-covered=125，static-jobs=14，pack-covered=563，optional-absent=30，vendored=1，skipped-non-x64=33 | `scanned=4664 missing=0 errors=0`；runtime-covered=91，static-jobs=8，pack-covered=483，optional-absent=36，skipped-non-x64=32 |
| 门禁清单校验 | `4190 entries, 0 hash problems, 0 not fixed on disk`（65 处由运行时层覆盖） | `3738 entries, 0 hash problems, 0 not fixed on disk`（51 处由运行时层覆盖） |
| 验收套件 | **22 passed / 0 failed / 1 skipped / 0 no-verdict / 0 crashed** | **22 passed / 0 failed / 1 skipped / 0 no-verdict / 0 crashed** |
| 环境隔离套件 | 11 passed / 0 failed（I1–I7） | 11 passed / 0 failed（I1–I7） |

那一条 `skipped` 是设计性判据，不是没测：`G5` 在 `real` 入口（版本化解释器 `python3XX.exe`）
没有可注入的 PyKexBoot，它的可用性由 G0–G4 在同一个入口下判定；口径写在 `docs/testing.md`。
两个入口都跑过的关键结果：G3 的 `mp.Process / mp.Pool / ProcessPoolExecutor / mp.Manager`
在 `stub` 与 `real` 下都是 `PROCFAILS: none`；G4 的 venv 创建 + 搬家后解释器与 shim 都可用
（3.12 树 `pip 25.0.1`、3.15 树 `pip 26.3`）；G5 的探针在 `stub` 入口内存改写生效
（`IMPORT-NAMES: ['kxbase.dll']`、`CALL-RC: 0`），负对照 `PYW7HOOK=0` 保持 `KERNEL32.dll`。

引导补丁的实测规模（同一台机器、同一份基线，扫的是 `*.pyw7bak` 原件）：3.12.10 8 处、
3.15.3 10 处，打完补丁再扫均为 0 处；两棵树的最终重扫输出 `clean on Win7 baseline`。

**还需要在裸 Win7 SP1 上复验的**（开发机不能替代）：`0xC0000005` 与 `mp.Pool` 这类
Win7 侧时序问题在 Win11 上不复现，本仓库只是在开发机上复现了症状并验证了修复方向；
PyKexBoot 的新注入判据要在目标机用 `PYW7DEBUG=1` 的 `inject-kexdll-present` /
`inject-boot-done` / `create-child-stub-skip` 计数确认；`KxBase!GetThreadDescription`
的上游缺陷、`optional-absent` 那类"功能在原生 Windows 上同样不可用"的结论、以及
tcl/tk GUI、杀软对注入的反应，都按 `docs/testing.md` §2 的清单在真机跑一遍。

## [0.1.0] - 2026-09-10

首个公开版本。

### 新增

- 统一改造路线：静态文件层（KB2999226 UCRT + MSVC 运行库私有部署）、引导 IAT
  补丁（`tools/build_pack.py` + `src/pywin7gate/iatpatch.py`）、运行时注入改写
  （`runtime/PyKexLdr`、`runtime/PyKexBoot`，含预编译产物）、安装门禁
  （`src/pywin7gate`）与可搬迁 `Scripts\*.exe` shim（`runtime/PyKexExe`）；
- 环境隔离层（隐士树）：启动器清 `PYTHONHOME`/`PYTHONPATH`/`PYTHONSTARTUP`，
  `src/sitecustomize.py` 清洗 PATH / `sys.path` / user site 与 `CONDA_*`、
  `VIRTUAL_ENV`，使目标机上其他 Python/Anaconda 不干扰本树；
- 一键打包/回滚：`tools/build_pack.py`（扫描驱动、幂等、`--dry-run`/`--restore`、
  `--no-vxkex`/`--no-launcher` 回退路线）；
- 验收套件：`tests/test_win7_tree.py`（G0–G5+S）与 `tests/test_isolation.py`
  （I1–I7），开发机与裸 Win7 SP1 目标机通用；
- 随仓库分发的运行时资产：KB2999226 UCRT 文件集、MSVC redist、VxKex NEXT
  1.2.3.2462 二进制、YY-Thunks v1.2.2 基线数据库与 SHA-256 校验；
- 文档：`docs/design.md`（架构与技术决策）、`docs/testing.md`（验证指南）、
  `docs/playbook.md`（打包实战手册）、`docs/packages.md`（离线环境推荐包清单）。

### 已知限制

见 [README.md](README.md) 的"已知限制"节。
