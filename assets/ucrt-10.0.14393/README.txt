ucrtbase.dll 10.0.14393.2990 (rs1_release_1.190410-1803), 994,384 bytes
SHA-256 ce2621719f1358508c2c33bcc1380d78a737ca20cd18c0ac89f38e1be788d9a2

来源：真机 AZUSA-PC（Windows 7 SP1 6.1.7601）的 C:\Windows\System32\ucrtbase.dll，
由 Windows 更新装上去的那一份；build_pack 第 1 步在 KB2999226 的 24 个文件之后
用它覆盖其中的 ucrtbase.dll（api-ms-win-crt-* / api-ms-win-core-* 转发件仍用
KB2999226 的原件——这个组合就是在真机上验证通过的那一组）。

为什么不用 KB2999226 自带的 10240 版：它的 _wenviron 初始化走系统 ANSI 代码页，
凡是该代码页不能表示的字符都变成 '?'（2026-12-21 在真机上逐字符比对：
原始环境块与 GetEnvironmentVariableW 完好，os.environ 与 _wgetenv 全部等于
cp936 往返的结果）。换成这一份后，两棵树的 Unicode 环境变量探针完全一致，
3.12 的 Emoji 路径 venv/ensurepip 也一并可用（验收报告 W7-04 / W7-06）。

为什么不用更新的官方 redist：本机 Windows SDK 的 10.0.19041 / 10.0.22621 /
10.0.26100 三份 ucrtbase.dll 在真机上实测**都会**重现这个码页转换（19041 那份
尤其反直觉：与 VxKex 预构建的 10.0.19041.789 是同一版号线，结果一个干净一个坏）。
所以"取最新"在这里不成立，按真机实测结果选这一份。
