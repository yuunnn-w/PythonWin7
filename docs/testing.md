# 测试与验证

> 本文说明如何验证一棵改造后的 Python 树：开发机上的验收套件（G0–G5+S）
> 与 Win7 SP1 目标机上的验证清单。架构与机制依据见 [design.md](design.md)。

## 1. 验收套件（tests/test_win7_tree.py）

纯 stdlib 脚本，开发机与 Win7 目标机通用，对被测树做"能启动、能 import、能干活、运行时改写生效、静态零缺失"五个层面的验收：

```bat
rem 任意一套 3.9+ 解释器跑脚本（不要用被测树自己的 python.exe 跑）
py tests\test_win7_tree.py --tree <PYTHON_DIR>

rem 只跑部分分组：
py tests\test_win7_tree.py --tree <PYTHON_DIR> --groups G0,G1,S

rem 跳过 S 组静态扫描（树很大时可省时间）：
py tests\test_win7_tree.py --tree <PYTHON_DIR> --skip-static
```

参数：`--tree` 被测树目录；`--python` 显式指定被测解释器；`--groups` 逗号分隔的分组列表（默认 `G0,G1,G2,G3,G4,G5,S`）；`--skip-static` 跳过 S 组；`--report FILE` 把完整输出另存为 UTF-8 文件（这是带去 Win7 目标机的工件，控制台下会被截断的部分都在里面）；`--entries stub,real` 选择驱动进程模型分组（G1–G5）的入口，默认两者都跑。

**入口口径**：G1–G5 对每个入口分别跑一遍，结果行末标注 `(stub)` / `(real)`。`stub` 是树根的 `python.exe`（PyKexLdr 桩，带运行时层），`real` 是版本化解释器 `python3XX.exe`（只有静态层）。两列不一致时，差异来自运行时层/入口链路，而不是树的内容。`real` 入口下 G5 记 SKIP 是预期判据：版本化 exe 不是入口、进程里没有 PyKexBoot 可注入，它能否独立运行由 G0–G4 判定。

环境隔离套件 `tests/test_isolation.py` 的参数只有 `--tree`（必需，指向被测树目录）；
脚本会在临时目录里伪造外来 Python/Anaconda 目录并注入敌意环境变量，无需另行准备测试环境。
两个套件都用退出码表达结果（0 = 全部通过）。

两套套件的临时现场（探针目录、venv、伪造的 Anaconda）建在系统临时目录、退出时自动删除；
失败了想留着看现场就设 `PYW7_KEEP_TMP=1`。它们不会往被测树里写任何东西，G4 的"搬家"测试
是把 venv 复制到另一个临时目录再驱动，树本身不动。

### 分组与检查内容

| 组 | 内容 |
|---|---|
| G0 | 解释器启动 + 版本核对（按树的 python3XX.dll stem 自动判定预期版本） |
| G1 | 标准库二进制模块 import（ssl/sqlite3/ctypes/lzma/bz2/zstd/tkinter…） |
| G2 | 功能冒烟：SSL 上下文、ctypes 调用、add_dll_directory、时间源、zlib、sqlite |
| G3 | 第三方（装了 numpy 则跑 linalg）+ 进程模型矩阵：`subprocess` 两层深度、`mp.Process`（显式 Pipe）、`mp.Pool`、`ProcessPoolExecutor`、`mp.Manager`，每个都必须真的拿到子进程结果。池类用例带 30 秒超时（拿不到结果就是缺陷，不能挂死整条套件）；探针里被调用的函数定义在模块级，否则 spawn 子进程里找不到它们 |
| G4 | venv 创建 + venv 解释器 prefix 检测（3.13+ 依赖树内被替换为 PyKexLdr 的 venv 重定向器） |
| G5 | 运行时改写探针：`tests/testdll/TestWin8Api.dll`（静态导入 3 个 Win8+ kernel32 API：GetSystemTimePreciseAsFileTime / GetCurrentThreadStackLimits / IsWow64Process2）不改文件直接 ctypes 加载；加载后其内存导入描述符应变为 `kxbase.dll`、3 个 API 调用成功；负对照 `PYW7HOOK=0` 时描述符保持 `KERNEL32.dll`（裸 Win7 上负对照加载失败属预期，探针进程已设 SEM_FAILCRITICALERRORS 抑制系统弹窗，可无人值守运行） |
| S | 静态验收：`tools/scan_tree.py` 全树零缺失 + 门禁清单哈希校验 + C 端 `g_Redirects` 与 Python 端 `RUNTIME_REDIRECT_PAIRS` 重定向表一致性 |

### S 组扫描口径（scan_tree 的分类模型）

静态解析不出来的导入不会一律判死。`tools/scan_tree.py` 现在直接调用安装门禁的同一份判读（`pywin7gate.gate.classify_file` → `_classify`），所以审计工具和门禁不可能对同一个文件给出不同结论；导入按门禁给出的 kind 分桶：

| 桶 | 含义 | 是否失败 |
|---|---|---|
| missing | 门禁给出的 blocker（kind：`no-kx-impl` / `dll-not-found` / `unsupported-dll` / `no-redirect-target` / `redirect-target-lacks-func`） | **失败** |
| runtime-covered | 运行时层覆盖：按 `RUNTIME_REDIRECT_PAIRS` 换名，并按树内 Kx*.dll 真实导出表**逐函数**核对（`.exe` 不算，它的导入快照先于注入完成） | 不失败 |
| static-jobs | 能修，但要改文件：整条描述符换名 / 逐函数 IAT 重定向。默认口径下只有 `.exe` 会落到这里（打包时已经改过，所以扫描时通常是 0）；`--static-only` 下这是"静态层单独要动多少处"的真实数字 | 不失败 |
| pack-covered | 由本包自己部署的文件覆盖（`api-ms-win-*` / `ext-ms-win-*` / vcruntime / msvcp / Kx* / 树根 DLL） | 不失败 |
| optional-absent | 可选厂商提供方缺失（MPI/MATLAB/HSL/调试 CRT/Qt3D·QtGamepad·QtWebEngine/DirectML/netCDF 滤镜…）：该功能在原生 Windows 上没装对应运行库同样不可用，非 Win7 缺陷 | 不失败（列出） |
| vendored-in-tree | 提供方 DLL 在树内别处（包自己的 `ctypes` / `os.add_dll_directory` 引导加载），门禁的做法是把它私有部署一份到引用者旁边 | 不失败（列出） |

`--static-only` 关掉运行时层建模，用来审计静态层本身要承担多少处改动。

单独跑整树扫描（S 组的本体）：

```bat
py tools\scan_tree.py <PYTHON_DIR> --no-version-warn
py tools\scan_tree.py <PYTHON_DIR> --static-only        :: 纯静态口径（不建模运行时层）
py tools\scan_tree.py <PYTHON_DIR> --json report.json   :: 附加机器可读报告
```

树目录也可用 `PYW7_TREE` 环境变量给出；大树上为分钟级（S 组为此给了 2400 秒超时）。

### 通过标准

- 所有分组 PASS；G3 在未安装 numpy 时该项记跳过不算失败；`real` 入口的 G5 记 SKIP 是预期判据（见上"入口口径"），不算失败；
- S 组要求 `missing=0`、门禁清单 0 问题、两表一致；
- 0.2.0 的两棵树（3.12.10 与 3.15.3）在开发机上按默认分组全部通过，具体数字见 `CHANGELOG.md`。`--no-vxkex` 回退路线下 G5 不适用（无运行时层），跑 G0–G4+S 即可。

## 2. 在真实 Win7 SP1 硬件/虚拟机上验证

开发机（Win10/11）的验收不能替代 Win7 目标机验证——loader 细节、ucrtbase 10240 在裸 SP1 的运行时行为、tcl/tk GUI、杀软对注入行为的反应只有在目标环境才能暴露。打包分发前，在裸 Win7 SP1 x64 环境（虚拟机即可）按以下清单验证。

假设树解压到 `C:\Python314`（路径任意）：

```bat
set PY=C:\Python314
%PY%\python.exe -V                                                       :: G0 启动
%PY%\Scripts\pip.exe --version                                           :: PyKexExe shim 相对定位（搬迁零命令）
%PY%\python.exe -c "import os,sys,json,zlib,sqlite3,_socket,ssl,select,_ctypes,ctypes,_hashlib,_asyncio,_multiprocessing,multiprocessing,_winapi; print('G1 ok')"
%PY%\python.exe -c "import ssl; c=ssl.create_default_context(); print('G2a ok', bool(c.get_ciphers()))"
%PY%\python.exe -c "import os; d=os.add_dll_directory('C:\\'); print('G2b ok'); d.close()"
%PY%\python.exe -c "import multiprocessing as m; q=m.Queue(); q.put(1); assert q.get()==1; print('G2c ok')"
%PY%\python.exe -m pywin7gate verify                                     :: 门禁清单
%PY%\python.exe -m pip freeze                                            :: G3 包清单
rem 仓库在目标机上可见时跑全组：
py tests\test_win7_tree.py --tree %PY%
py tests\test_isolation.py --tree %PY%        :: I1-I7 环境隔离验收
```

在此基础上再做以下检查：

- **传播链抽查**：从 python 拉起 `cmd /c ping -n 20 127.0.0.1`，用外部工具（Process Explorer 等）枚举该子进程的模块表，应含 `KexDll.dll` 与 `PyKexBoot.dll`。（不要用 `timeout` 命令做测试子进程——句柄重定向下它会立即退出。）
- **G5 探针**：确认 TestWin8Api.dll 的内存导入描述符变为 kxbase.dll 且 3 个 API 调用成功。
- **系统日志**：事件查看器检查 SideBySide / 应用程序错误日志。
- **os.system 链**：cmd 孙进程的递归注入。
- **杀软/EDR**：入口进程在自己进程内加载运行时层，但传播到非启动器子进程时仍用远程注入；在目标环境的杀软策略下确认无拦截，必要时加白名单或退回 `--no-vxkex`。
- 诊断：`PYW7DEBUG=1` 后运行时层向 `%TEMP%\pykexboot-dbg.log` 写低频事件日志。任一失败按 README 故障排查表处理。

已知需在真机留意的点：KxBase 的 AddDllDirectory 模拟在 Win7 上走的是模拟路径（开发机上走的是真 API），其主要受害场景（delvewheel 包）已由门禁的vendored 摊平静态化解；3.9/3.10 的 venv 链路（getpath.c 时代）建议在真机顺带验证；3.13+ 的 venv 依赖树内被替换为 PyKexLdr 的重定向器（官方 venvlauncher.exe 静态导入 api-ms-win-core-path-l1-1-0.dll，裸 Win7 起不来），3.12 及更早用官方 `Lib\venv\scripts\nt\python.exe`/`pythonw.exe` 重定向器（只导入 VERSION.dll/KERNEL32.dll，通过基线扫描、无需替换），G4 通过即已覆盖；`Scripts\*.exe` 入口 shim 已 PyKexExe 化（stub 按自身相对位置找解释器，无内嵌路径），整树搬迁/改名后无需任何命令——若目标机上某个 shim 失效，先确认它仍在 `<树>\Scripts\` 内，再手工 `python -m pywin7gate shims` 复核转换状态；目标机装有其他 Python 发行版（实测 Anaconda）时的两类干扰已由**环境隔离层**内置免疫：PATH 里的外来解释器目录被剔除、本树提到最前，jupyter_core 的 `which()` 分发只会命中本树 shim（旧症状：`python -m jupyter lab` 命中 Anaconda 的 shim 报 WinError 5）；外来安装的 sys.path 条目被剔除、PATH 里的外来解释器目录被移除、CONDA_*/VIRTUAL_ENV 由 sitecustomize 清除、user site 关闭；调用者自己的 PYTHONPATH/PYTHONHOME/PYTHONSTARTUP 默认原样保留（`PYW7_HERMETIC=1` 才在启动器层清除）。真机用 `tests\test_isolation.py --tree %PY%` 验收（I1–I7）；诊断某命令实际命中谁：`python -c "from jupyter_core.command import _jupyter_abspath; print(_jupyter_abspath('lab'))"`；PATH 里的外部 node.exe（现代 Node 需 Win8+）会在 jupyterlab 启动探测时反复弹"无法定位入口"模态框，树内已对 `jupyterlab/commands.py` 的 `_yarn_config`/`_node_check` 打 SetErrorMode 补丁（build_pack step 9 自动施加），探测静默失败、弹窗消除，jupyter lab 运行本身不依赖 node。

## 3. 第三方资产校验

`third_party/` 与 `assets/` 内的第三方二进制均为官方发布物的原样拷贝，用 SHA-256 校验文件核对：

```bash
cd third_party && sha256sum -c SHA256SUMS.txt
```

期望全部 `OK`（`SHA256SUMS.txt` 只列随仓库分发的文件）。上游原件（VxKex 安装包
`KexSetup_Release_1_2_3_2462.exe`）不随仓库分发，其 SHA-256 见
`third_party/UPSTREAM-SHA256.txt`，下载后可做来源复核。

各资产与官方发布物的一致性亦可人工复核：

- `third_party/vxkex/`：从上游 releases 下载并解包官方安装包
  `KexSetup_Release_1_2_3_2462.exe`，其中 `Core64/KexDll.dll`、`Kex64/Kx*.dll`
  应与仓库同名文件逐字节一致；
- `third_party/yy-thunks/YY-Thunks-Objs.zip`：其中 `Config/x64/6.1.7600.txt`应与 `assets/baseline/x64/6.1.7600.txt` 逐字节一致；
- `assets/kb2999226/`：DLL 可由 `tools/extract_kb2999226.py` 从 .msu 原件重新解出对比。

## 真机复验门槛（2026-12-20 验收报告 §7）

修复 W7-01 起，发布前在 Win7 真机上至少跑下面这些；开发机（Win11）能复现的会先在这里过一遍。
一条命令跑完三件事（缺陷探针 + 隔离套件 + 验收套件），报告写到 `logs/`：

```bat
set PYW7_TEST_PY=<真机上已有的、不属于被测树的解释器>
tools\win7_check.bat <树目录>
```

| 门槛 | 命令（在树的上一级目录） | 通过判据 |
|---|---|---|
| 3.12 深 C 递归（W7-01） | `Python312\python.exe -m test -q test_call test_descr test_isinstance` | 这一次调用输出 `Tests result: SUCCESS`，不得出现 0xC00000FD；桩的 PE 栈保留 ≥8 MB（`tests\win7_probes.py` 的 w701 直接打印两处数值） |
| 3.15 栈保护（W7-02） | `Python315\python.exe -c "import _testinternalcapi as t; t.test_threadstate_set_stack_protection()"` | 退出码 0，无 CRT 断言弹窗（**2026-12-21 真机已闭环**：根因是用例自己用 `sp − 7,654,321` 造假栈，而这台 Win7 的栈顶只有 5 MB，减法越过地址 0 回绕；四个启动器的 `/STACK` 提到 8 MB 后 `test_capi` 与官方原版入口都是 `Tests result: SUCCESS`，见 CHANGELOG 0.2.2 与 `docs\design.md` §6d-bis） |
| 环境变量透传（W7-03） | `set PYTHONPATH=<某目录> && Python312\python.exe -c "import os,sys;print(os.environ.get('PYTHONPATH'), sys.path[0])"` | 变量值原样可见；`PYW7_HERMETIC=1` 时才被清掉（`tests/test_isolation.py` 的 I6/I6b/I7/I7b 自动化了这几条） |
| getppid（W7-05） | `Python312\python.exe -c "import os; print(os.getppid())"` | 打印真实父进程 PID（0.2.1 起由 `PyKexShim.dll` 实现 `Pss*`，w705 还做一层嵌套进程核对） |
| Unicode 环境变量（W7-04） | `tests\win7_probes.py --only w704` | `os.environ` 与 `GetEnvironmentVariableW`、`_wgetenv` 三者一致；不一致时探针会把原始环境块整段打出来，用来定位是复制环节还是 UCRT 读取环节 |
| Unicode venv（W7-06） | 在含希腊文/emoji 的路径下 `Python312\python.exe -m venv <路径>` | `ensurepip` 成功；失败时 w706 会分别跑 `--without-pip` 与 `ensurepip -v` 给出断点 |
| idlelib HiDPI（W7-07） | `Python315\python.exe -m test -q test_idle` | `test_fix_win_hidpi` 不再因缺 `shcore` 失败（0.2.1 起该用例在无 shcore 时 skip） |
| 全量套件 | `tests\test_isolation.py --tree <树>`、`tests\test_win7_tree.py --tree <树>` | 两套都是 13 passed / 0 failed（默认只驱动交付入口 `python.exe`；`--entries stub,real` 时 real 列按 `*.exe.pyw7orig` 计） |
| 完整回归 | `Python3XX\python.exe -I -m test -j2 --timeout=180 -w` | 与上一版的失败清单对比（2026-12-21 实测：3.12 9 个文件、3.15 12 个，基线分别是 24 / 25，见 CHANGELOG 的回归小节） |

2026-12-21 那一轮的两点补充：

- 报告里"外部线程检查"那一类用例（`test_external_inspection`）不要直接算作本包的缺陷：它在 `-m test` 下失败、在 `-m unittest` 下 2 毫秒通过，根因是 CPython 自己的跑器在 Windows 上多起一个线程（`WindowsLoadTracker`），用例却要求"恰好 2 个线程"。`tests\win7_probes.py` 现在把这两种跑法都跑一遍再下判据。
- 启动器的那行提示只在**交互控制台**上打印（管道/重定向流里要 `PYW7DEBUG=1` 才有），否则 `test_platform`/`test_sysconfig` 那种逐字节比 stderr 的用例会一直失败；解释退出码的几条消息仍无条件输出（`PykexLogForce`）。

