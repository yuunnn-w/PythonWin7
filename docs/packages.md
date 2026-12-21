# 离线 / 内网环境 Python 包清单（推荐）

本清单给出一套在**离线、无外网**环境里可用的 Python 包组合，按用途分成 22 类，
并标注核心程度与兼容性风险。它针对的是本仓库的典型使用场景：

- 目标机为裸 Windows 7 SP1 x64，使用经
  [PythonWin7](../README.md) 改造后的自建 Python 3.12 / 3.15 树；
- 机器不能联网，所有 wheel 需预先在联网机下载、离线转运安装；
- 覆盖工程计算、数据处理、办公文档、桌面自动化与 Agent/LLM 开发等常见方向。

机器可读版本见 [`examples/requirements.txt`](../examples/requirements.txt)（含 torch 三件套）。
清单与 requirements 文件的差异见文末附录 A。

## 使用说明

1. **双树策略**：Python 3.12 树为主力，全量安装；Python 3.15 树装同一份清单里
   能装的部分 —— 3.15 发布仅数月，一批带原生扩展的包上游还没有 cp315 的
   Windows wheel（逐条见「3.15 树的实际缺口」）。这些包只进 3.12 树，并且已经
   从 `lock_cp315.txt` 中移除，让那份锁定文件本身能一条命令装通。
2. **纯 CPU**：深度学习栈全部走 CPU 构建。PyPI 上 torch 的 `win_amd64` wheel 本身就是
   CPU 版（`torch/lib` 里只有 `torch_cpu.dll`，没有任何 cuDNN/cuBLAS/cudart；依赖里也
   没有 `nvidia-*`），所以不需要 PyTorch 的 CPU 专用索引 —— 装完核一眼
   `Lib\site-packages\torch\lib` 里有没有 `cud*.dll` 即可确认。
3. **同功能去重**：同一功能只保留 1~3 个高星常用库；标"（可选）"的按需安装。
4. **标记说明**：
   - ⭐ 核心必装
   - （可选）按需安装
   - ⚠️ 需要额外二进制/外部组件（离线环境需另行部署，见文末外部组件清单）
   - ❗ Win7 或 cp314 兼容性需实测验证
   - 🆕 基础清单之外的补充推荐
5. 明确排除的库（TensorFlow、PyQt6/PySide6、其他 Agent 框架等）及原因见文末。

---

## 一、基础科学计算

| 包名 | 用途 | 标记 |
|---|---|---|
| numpy | 数组计算基石 | ⭐ |
| scipy | 科学计算全家桶（优化/插值/信号/统计） | ⭐ |
| sympy | 符号计算、公式推导 | ⭐ |
| mpmath | 任意精度数值计算 | |
| numba | JIT 加速数值循环 | ❗ |
| numexpr | 数组表达式加速 | |
| bottleneck | 移动窗口统计加速 | |
| PyWavelets | 小波变换（振动/声信号分析常用） | ⭐ |

## 二、数据处理与文件格式

| 包名 | 用途 | 标记 |
|---|---|---|
| pandas | 表格数据处理 | ⭐ |
| polars | 高性能 DataFrame（Rust） | ❗ |
| xarray | 多维标注数组 | |
| dask | 并行/超内存数据框 | （可选） |
| pyarrow | Parquet/Feather/Arrow | ⭐ |
| h5py | HDF5 读写 | ⭐ |
| tables | PyTables（HDF5 分层查询） | ❗ |
| netCDF4 | netCDF 网格数据 | ❗ |
| zarr | 分块数组格式 | （可选） |
| orjson | 高速 JSON（Rust） | ❗ |
| msgpack | 二进制序列化 | |
| jsonlines | JSONL 流式读写 | |
| jsonschema | JSON 结构校验 | |
| xmltodict | XML↔dict | |
| lxml | XML/HTML 高性能解析 | ⭐ |
| beautifulsoup4 | HTML 容错解析 | ⭐ |
| regex | 增强正则（Unicode/中文友好） | |
| charset-normalizer | 编码探测 | |
| py7zr | 7z 压缩包 | |
| zstandard | zstd 压缩 | ❗ |
| lz4 | lz4 压缩 | |
| xlrd | 老 .xls 读取 | |
| pyxlsb | .xlsb 读取 | |
| python-calamine | 高速 Excel 读取引擎 | （可选）❗ |
| duckdb | 嵌入式分析型数据库 | ⭐ |
| sqlite-utils | SQLite 工具库/CLI | |
| tinydb | 纯 Python JSON 小数据库 | |
| fsspec | 统一文件系统抽象 | |

## 三、数据库与消息中间件客户端

| 包名 | 用途 | 标记 |
|---|---|---|
| sqlalchemy | ORM/SQL 工具箱 | ⭐ |
| sqlmodel | 现代 ORM（FastAPI 作者） | |
| alembic | 数据库迁移 | |
| aiosqlite | 异步 SQLite | |
| pymysql | MySQL 驱动 | |
| psycopg2-binary | PostgreSQL 驱动 | |
| pyodbc | ODBC 通用接口（对接老系统） | ❗⚠️ |
| oracledb | Oracle 驱动（thin 模式纯 py） | （可选） |
| pymongo | MongoDB 客户端 | |
| redis | Redis 客户端 | |
| elasticsearch | Elasticsearch 客户端 | （可选） |
| minio | S3 兼容对象存储客户端 | |
| boto3 | AWS/S3 兼容客户端 | （可选） |
| pika | RabbitMQ 客户端 | （可选） |
| kafka-python | Kafka 客户端 | （可选） |
| paho-mqtt | MQTT（物联网/试验数据采集） | |

## 四、统计分析与可靠性

| 包名 | 用途 | 标记 |
|---|---|---|
| statsmodels | 经典统计建模/检验 | ⭐ |
| pingouin | 简洁统计检验 | |
| scikit-posthocs | 非参数事后检验 | （可选） |
| patsy | 统计公式语法 | |
| reliability | 可靠性工程（威布尔/寿命分析） | ⭐ |
| lifelines | 生存分析 | |
| uncertainties | 误差/不确定度传递 | ⭐ |
| pymc | 贝叶斯推断 | （可选）❗ |

## 五、机器学习

| 包名 | 用途 | 标记 |
|---|---|---|
| scikit-learn | 机器学习基石 | ⭐ |
| xgboost | GBDT | ⭐ |
| lightgbm | 高效 GBDT | ⭐ |
| catboost | 类别特征友好 GBDT | |
| imbalanced-learn | 不平衡数据采样 | |
| category_encoders | 类别变量编码 | 🆕 |
| feature-engine | 特征工程管道 | 🆕 |
| optuna | 超参数优化 | ⭐ |
| scikit-optimize | 贝叶斯调参 | （可选） |
| shap | 模型可解释性 | ⭐ |
| umap-learn | 流形降维 | 🆕 |
| hdbscan | 密度聚类 | 🆕 |
| mlxtend | sklearn 补充工具 | |
| yellowbrick | 模型可视化诊断 | （可选）🆕 |
| flaml | 轻量 AutoML（微软） | （可选）🆕 |
| sktime | 时间序列 ML | |
| statsforecast | 快速时序预测 | （可选）🆕 |
| darts | 时序全家桶 | （可选）❗🆕 |
| tsfresh | 时序特征自动提取 | （可选）❗ |
| mlflow | 实验跟踪（可完全自托管） | （可选）🆕 |

## 六、深度学习（纯 CPU）

| 包名 | 用途 | 标记 |
|---|---|---|
| torch | PyTorch 本体（CPU 版） | ⭐❗（cp314 支持待确认） |
| torchvision | 视觉模型/变换 | ⭐ |
| torchaudio | 音频深度学习（声学对口） | ⭐ |
| lightning | 训练工程化（pytorch-lightning） | |
| torchmetrics | 指标库 | |
| torchinfo | 模型结构摘要 | |
| einops | 张量操作语法糖 | |
| safetensors | 安全权重格式 | |
| transformers | HuggingFace 预训练模型 | ⭐ |
| tokenizers | 分词器（Rust） | ❗ |
| datasets | HF 数据集 | |
| accelerate | 训练加速封装 | |
| huggingface-hub | 模型库客户端（离线用本地目录） | |
| sentence-transformers | 句向量/RAG 嵌入 | ⭐ |
| timm | 视觉模型库 | |
| peft | LoRA 等参数高效微调 | （可选） |
| onnx | ONNX 模型格式 | |
| onnxruntime | CPU 推理引擎 | ⭐ |
| optimum | HF 推理/量化优化 | （可选）🆕 |
| tensorboard | 训练可视化 | |
| kornia | 可微分计算机视觉 | （可选）🆕 |

## 七、自然语言处理与中文工具

| 包名 | 用途 | 标记 |
|---|---|---|
| spacy | 工业级 NLP | 🆕 |
| nltk | 基础/教学 NLP | 🆕 |
| gensim | word2vec/主题模型 | （可选）❗🆕 |
| jieba | 中文分词 | ⭐ |
| pypinyin | 汉字转拼音 | |
| fasttext-wheel | 词向量 | （可选）❗ |

## 八、计算机视觉与 OCR

| 包名 | 用途 | 标记 |
|---|---|---|
| opencv-python | CV 基石 | ⭐ |
| opencv-contrib-python | contrib 扩展（与上一行二选一） | ❗ |
| scikit-image | 图像处理 | ⭐ |
| Pillow | 图像基础处理 | ⭐ |
| imageio | 多格式图像 IO | |
| imageio-ffmpeg | 视频 IO（wheel 自带 ffmpeg） | ⚠️ |
| albumentations | 图像数据增强 | |
| ultralytics | YOLO 目标检测 | （可选）❗ |
| supervision | 检测结果后处理 | （可选） |
| rapidocr-onnxruntime | 纯 pip OCR（onnx 运行时） | ⭐ |
| easyocr | torch 系 OCR | （可选）❗ |
| pytesseract | Tesseract 接口 | ⚠️（需装 Tesseract 程序） |
| imagehash | 感知哈希（图像去重） | 🆕 |
| qrcode | 二维码生成 | |
| pyzbar | 二维码/条码识别 | （可选）⚠️（zbar dll） |
| av | PyAV 视频处理（wheel 自带 ffmpeg 库） | ❗ |
| moviepy | 视频剪辑 | （可选）⚠️（ffmpeg） |
| open3d | 点云/三维数据处理 | （可选）❗ |

## 九、可视化、绘图与交互应用

| 包名 | 用途 | 标记 |
|---|---|---|
| matplotlib | 绘图基石 | ⭐ |
| seaborn | 统计绘图 | ⭐ |
| plotly | 交互式绘图 | ⭐ |
| kaleido | plotly 静态图片导出 | ❗ |
| bokeh | 交互式绘图 | |
| altair | 声明式统计图 | |
| pyecharts | 百度 ECharts 封装 | ⭐ |
| pyqtgraph | 高速实时曲线（工程监控利器） | ⭐ |
| adjustText | 标签防重叠 | |
| scienceplots | 论文风格样式 | （可选） |
| wordcloud | 词云 | |
| graphviz | 结构图绘制 | ⚠️（需 Graphviz 程序） |
| networkx | 图论/网络分析 | ⭐ |
| plotnine | ggplot 语法 | （可选） |
| dash | 纯 Python 数据应用（Plotly 系） | ⭐ |
| streamlit | 快速数据应用 | ⭐❗ |
| gradio | 模型演示界面 | 🆕 |
| panel | HoloViz 数据应用 | （可选） |
| shiny | Posit Shiny for Python | （可选）🆕 |
| nicegui | 现代 UI 框架 | （可选）🆕 |
| pywebio | 极简 Web 交互 | （可选）🆕 |
| itables | Jupyter 交互表格 | （可选）🆕 |
| sweetviz | EDA 对比报告 | （可选）🆕 |
| pygwalker | Jupyter 内拖拽式可视化（类 Tableau） | （可选）🆕 |

## 十、专业工程：有限元、网格与结构

| 包名 | 用途 | 标记 |
|---|---|---|
| pyvista | 网格/计算结果三维可视化 | ⭐ |
| meshio | 网格格式转换 | ⭐ |
| gmsh | 网格剖分（python 接口+自带二进制） | ⚠️ |
| pygmsh | gmsh 高层封装 | （可选） |
| scikit-fem | 轻量纯 Python FEM | ⭐ |
| sfepy | 全功能 Python FEM | ❗ |
| ansys-mapdl-core | PyMAPDL 客户端 | ⚠️（需 MAPDL 服务） |
| ansys-dpf-core | DPF 后处理客户端 | ⚠️（需 DPF Server） |
| pyamg | 代数多重网格求解器 | （可选）❗ |
| trimesh | 三角网格处理 | ⭐ |
| numpy-stl | STL 文件读写 | |
| sectionproperties | 截面特性分析 | ⭐🆕 |
| openseespy | OpenSees 结构分析 | （可选）🆕 |
| PyNiteFEA | 杆系/框架 FEM | （可选）🆕 |
| openmdao | NASA 多学科设计优化框架 | ⭐🆕 |
| pyoptsparse | 优化器统一接口 | 不装（PyPI 无 wheel，GitHub 源码需 Fortran 编译） |
| fipy | NIST 偏微分方程求解（有限体积法） | （可选）🆕 |
| ezdxf | DXF 图纸读写 | |

## 十一、专业工程：疲劳、振动与声学

| 包名 | 用途 | 标记 |
|---|---|---|
| pyLife | 疲劳寿命分析（Bosch 出品） | ⭐ |
| fatpack | 雨流计数/疲劳评估 | |
| rainflow | 雨流计数（C 加速） | ❗ |
| py_fatigue | 疲劳/循环应力分析工具集（owi-lab） | 两棵树都装（实测 py-fatigue 3.1.0，纯 Python，与 numba 0.68 / numpy 2.5 同时可用） |
| FLife | 频域疲劳分析 | （可选） |
| sdynpy | 结构动力学（Sandia） | |
| pyEMA | 试验模态分析 | （可选） |
| control | 控制理论/频域分析 | |
| librosa | 音频特征分析 | ⭐ |
| soundfile | 音频读写（libsndfile） | ⭐ |
| acoustics | 声学计算（python-acoustics） | ⭐ |
| pyroomacoustics | 室内声学仿真 | ❗ |
| pyfar | 声学研究工具集 | （可选）🆕 |
| pyloudnorm | 响度标准化 | （可选） |
| sounddevice | 音频实时 IO | ❗ |
| noisereduce | 频谱降噪 | （可选）🆕 |
| mutagen | 音频元数据 | 🆕 |
| pydub | 音频剪辑 | ⚠️（ffmpeg） |
| pyaudio | 音频 IO | （可选）❗ |
| soundcard | 音频 IO 替代 | （可选） |
| vosk | 离线语音识别 | （可选）❗🆕 |
| faster-whisper | 本地 Whisper 语音转写 | （可选）❗🆕 |

## 十二、专业工程：CAD、航空、单位与物性

| 包名 | 用途 | 标记 |
|---|---|---|
| pycatia | CATIA V5 COM 自动化 | ⭐⚠️（需装 CATIA V5） |
| pywin32 | Windows COM/Win32 API | ⭐ |
| comtypes | 纯 Python COM | |
| cadquery | 参数化 CAD 建模 | （可选）❗ |
| pythonocc-core | OpenCASCADE 内核 | （可选）❗（PyPI 无 wheel，走 conda-forge 环境复制，见文末附录 C） |
| pyautocad | AutoCAD COM 自动化 | （可选）🆕 |
| pint | 物理单位换算 | ⭐ |
| CoolProp | 流体热物性 | |
| fluids | 流体力学工程计算 | （可选） |
| ambiance | ICAO 标准大气 | |
| aerosandbox | 飞机设计/气动分析 | （可选）❗🆕 |
| jsbsim | 飞行动力学仿真 | （可选）🆕 |
| aviary | NASA 飞机总体设计/任务分析（基于 OpenMDAO） | （可选）🆕 |

## 十三、网络开发与 Web 服务

| 包名 | 用途 | 标记 |
|---|---|---|
| requests | HTTP 基石 | ⭐ |
| httpx | 现代同步/异步 HTTP | ⭐ |
| aiohttp | 异步 HTTP 服务端/客户端 | |
| curl-cffi | 浏览器指纹 HTTP | ❗ |
| urllib3 | HTTP 底层（requests 依赖） | |
| websocket-client | 同步 WebSocket | 🆕 |
| websockets | 异步 WebSocket | |
| python-socketio | Socket.IO 实时通信 | |
| fastapi | 现代 API 框架 | ⭐ |
| uvicorn | ASGI 服务器 | ⭐ |
| waitress | Windows 生产级 WSGI 服务器 | ⭐ |
| flask | 经典 Web 框架 | ⭐ |
| django | 全家桶 Web 框架 | （可选） |
| pydantic | 数据校验/模型 | ⭐ |
| pydantic-settings | 配置管理 | |
| authlib | OAuth/JWT 全家桶 | |
| pyjwt | JWT | |
| itsdangerous | 签名（Flask 生态） | |
| grpcio | gRPC | ❗ |
| grpcio-tools | gRPC 代码生成 | （可选） |
| protobuf | Protocol Buffers | |
| pyzmq | ZeroMQ 消息 | ❗ |
| celery | 分布式任务队列 | （可选）❗ |
| paramiko | SSH/SFTP | ⭐ |
| fabric | SSH 批量自动化 | （可选） |
| pyftpdlib | FTP 服务器 | |
| dnspython | DNS 工具 | |
| scapy | 数据包构造/分析 | （可选）⚠️（需 npcap） |
| pysnmp | SNMP 监控 | （可选）🆕 |
| rpyc | Python 远程调用 | （可选） |
| smbprotocol | SMB 文件共享访问 | （可选） |
| requests-ntlm | NTLM 认证（IIS/SharePoint） | （可选） |

## 十四、爬虫与网页解析

| 包名 | 用途 | 标记 |
|---|---|---|
| scrapy | 爬虫框架 | （可选） |
| parsel | 选择器（scrapy 生态） | |
| cssselect | CSS 选择器 | |
| fake-useragent | UA 伪装 | |
| crawl4ai | LLM 友好爬虫 | （可选）❗🆕 |

## 十五、桌面/浏览器自动化与 RPA

| 包名 | 用途 | 标记 |
|---|---|---|
| pyautogui | 键鼠控制+图像识别 | ⭐ |
| pywinauto | Windows 原生 UI 自动化 | ⭐ |
| uiautomation | UIAutomation 封装 | （可选） |
| pynput | 键鼠监听/控制 | |
| pyperclip | 剪贴板 | |
| pygetwindow | 窗口管理 | |
| pyscreeze | 截屏（pyautogui 依赖） | |
| pystray | 系统托盘 | |
| psutil | 进程/系统信息 | ⭐ |
| wmi | Windows WMI 管理 | |
| winshell | 快捷方式/回收站 | （可选） |
| watchdog | 文件系统监听 | ⭐ |
| schedule | 极简定时任务 | |
| apscheduler | 高级定时调度 | ⭐ |
| croniter | cron 表达式解析 | 🆕 |
| selenium | 浏览器自动化 | ⭐ |
| playwright | 现代浏览器自动化 | ⚠️（需离线下载浏览器二进制） |
| DrissionPage | 国产浏览器/请求一体化自动化 | ⭐ |
| robotframework | 关键字驱动自动化/测试 | （可选） |
| rpaframework | Robocorp RPA 组件库 | （可选）❗🆕 |
| screen_brightness_control | 屏幕亮度控制 | （可选） |
| plyer | 跨平台通知/系统能力 | （可选） |

## 十六、仪器控制与工业通信

| 包名 | 用途 | 标记 |
|---|---|---|
| pyserial | 串口通信 | ⭐ |
| pyvisa | VISA 仪器控制 | ⚠️（需 VISA 运行时） |
| pyvisa-py | 纯 Python VISA 后端 | |
| pymodbus | Modbus 协议 | |
| python-can | CAN 总线 | |
| cantools | DBC 文件解析 | |
| asyncua | OPC UA | （可选） |
| nidaqmx | NI 数据采集卡 | （可选）⚠️（需 NI 驱动） |
| mpi4py | MPI 并行计算 | （可选）⚠️（需 MPI 运行时） |

## 十七、远程开发与 Jupyter

| 包名 | 用途 | 标记 |
|---|---|---|
| jupyterlab | 主力交互式 IDE | ⭐ |
| notebook | 经典 Notebook 界面 | ⭐ |
| jupyter-server | 服务端（远程访问核心） | ⭐ |
| ipython | 增强解释器 | ⭐ |
| ipykernel | Jupyter 内核 | ⭐ |
| ipywidgets | 交互控件 | |
| ipympl | matplotlib 交互后端 | |
| nbconvert | 导出 HTML/PDF | ⭐ |
| nbformat | Notebook 格式处理 | |
| jupytext | .py 文件配对 | |
| papermill | 参数化批量执行 | |
| voila | Notebook 变仪表盘 | （可选） |
| nbdime | Notebook diff/合并 | （可选） |
| jupyter-dash | Dash 嵌入 Notebook | （可选） |
| marimo | 新型响应式 Notebook | （可选）❗🆕 |

## 十八、办公与文档处理

| 包名 | 用途 | 标记 |
|---|---|---|
| python-docx | Word 读写 | ⭐ |
| docxtpl | Word 模板渲染（试验报告利器） | ⭐ |
| docxcompose | docx 合并 | （可选）🆕 |
| python-pptx | PPT 读写 | ⭐ |
| openpyxl | Excel 读写 | ⭐ |
| xlsxwriter | Excel 写入（图表能力强） | ⭐ |
| xlwings | Excel COM 自动化 | ⚠️（需装 Office） |
| pypdf | PDF 合并/拆分 | ⭐ |
| PyMuPDF | PDF 高速处理 | ⭐ |
| pymupdf4llm | PDF→Markdown（喂 LLM） | |
| pdfplumber | PDF 表格/文本提取 | ⭐ |
| pikepdf | PDF 结构级处理 | ❗ |
| reportlab | PDF 程序化生成 | ⭐ |
| fpdf2 | 纯 Python PDF 生成 | |
| img2pdf | 图片转 PDF | |
| pdf2docx | PDF 转 Word | 🆕 |
| pdf2image | PDF 转图片 | ⚠️（需 poppler） |
| camelot-py | PDF 表格提取 | （可选）⚠️（需 ghostscript） |
| ocrmypdf | PDF OCR | （可选）⚠️（tesseract+ghostscript） |
| weasyprint | HTML→PDF | （可选）❗ |
| pdfkit | HTML→PDF | （可选）⚠️（wkhtmltopdf） |
| markdown | Markdown→HTML | |
| mistune | 快速 Markdown 解析 | |
| jinja2 | 模板引擎 | ⭐ |
| markitdown | 多格式→Markdown（微软出品） | （可选）❗🆕 |
| docling | 文档解析（IBM，RAG 向） | （可选）❗🆕 |
| mammoth | docx→HTML | （可选） |
| odfpy | ODF 格式 | （可选） |
| msoffcrypto-tool | Office 加密文件解密 | 🆕 |
| extract-msg | Outlook .msg 解析 | 🆕 |
| olefile | OLE 复合文档解析 | |
| yagmail | 简洁发邮件 | （可选） |
| exchangelib | Exchange/Outlook 集成 | （可选） |
| imapclient | IMAP 邮件 | （可选） |

## 十九、Agent 开发与 LLM 生态

**Agent 框架（本清单只列这三家）**

| 包名 | 用途 | 标记 |
|---|---|---|
| langchain | Agent/LLM 应用框架 | ⭐ |
| langchain-core | langchain 核心 | ⭐ |
| langchain-community | 社区集成 | ⭐ |
| langchain-text-splitters | 文本切分 | |
| langchain-openai | OpenAI 兼容接口（本地/内网模型服务用） | ⭐ |
| langchain-anthropic | Claude 集成 | （可选） |
| langchain-ollama | Ollama 集成 | |
| langchain-huggingface | HuggingFace 集成 | |
| langchain-chroma | Chroma 向量库集成 | （可选） |
| langchain-mcp-adapters | LangChain↔MCP 桥接 | 🆕 |
| langgraph | 有状态 Agent 图编排 | ⭐ |
| langgraph-checkpoint | Agent 状态持久化 | |
| langgraph-checkpoint-sqlite | SQLite 本地状态存储 | 🆕 |
| pyautogen | AutoGen 0.2 经典版 | ⭐ |
| autogen-agentchat | AutoGen 0.4 新版（与 0.2 可并存） | ❗ |
| autogen-core | AutoGen 0.4 核心 | ❗ |
| autogen-ext | AutoGen 0.4 扩展 | （可选）❗ |
| openai-agents | OpenAI Agents SDK | ⭐ |

**MCP 与 Agent 协议**

| 包名 | 用途 | 标记 |
|---|---|---|
| mcp | Model Context Protocol 官方 SDK | ⭐ |
| fastmcp | MCP 快速开发框架 | ⭐ |
| a2a-sdk | Google Agent2Agent 协议 | （可选）🆕 |
| mcp-use | MCP 客户端库（LLM 接任意 MCP 服务） | （可选）🆕 |

**LLM 客户端与本地推理**

| 包名 | 用途 | 标记 |
|---|---|---|
| openai | OpenAI 兼容客户端（内网服务用） | ⭐ |
| anthropic | Claude 客户端 | （可选） |
| litellm | 多 provider 统一调用/代理 | ⭐ |
| tiktoken | OpenAI 分词 | |
| instructor | 结构化输出 | |
| modelscope | 魔搭社区客户端（国内模型源） | 🆕 |

**RAG 与向量检索**

| 包名 | 用途 | 标记 |
|---|---|---|
| chromadb | 向量数据库 | ❗ |
| faiss-cpu | 向量检索 | ❗ |
| rank-bm25 | 关键词检索 | |
| sqlite-vec | SQLite 向量扩展 | （可选）❗ |
| ragas | RAG 效果评估 | （可选）🆕 |

## 二十、通用工具库

| 包名 | 用途 | 标记 |
|---|---|---|
| tqdm | 进度条 | ⭐ |
| rich | 终端富文本/表格/日志 | ⭐ |
| click | CLI 框架 | ⭐ |
| typer | 现代 CLI 框架 | ⭐ |
| fire | 零样板 CLI | |
| colorama | Windows 终端颜色 | |
| termcolor | 终端颜色 | （可选） |
| prompt_toolkit | 交互式输入 | |
| tabulate | 表格打印 | |
| loguru | 日志 | ⭐ |
| tenacity | 重试装饰器 | ⭐ |
| cachetools | 内存缓存 | |
| diskcache | 磁盘缓存 | |
| joblib | 缓存/并行（sklearn 依赖） | |
| more-itertools | 迭代器工具 | |
| toolz | 函数式工具 | （可选） |
| boltons | 杂项工具集 | （可选）🆕 |
| sortedcontainers | 有序容器 | 🆕 |
| humanize | 人性化数字/时间显示 | |
| filelock | 文件锁 | |
| send2trash | 安全删除到回收站 | |
| py-cpuinfo | CPU 信息 | |
| keyring | 系统凭据存储 | （可选） |
| pyyaml | YAML | ⭐ |
| toml | TOML 读写 | |
| tomli-w | TOML 写 | |
| ruamel.yaml | YAML 保格式读写 | （可选）🆕 |
| python-dotenv | .env 配置 | |
| python-dateutil | 日期解析 | ⭐ |
| pendulum | 时区友好日期 | |
| tzdata | 时区数据库 | |
| tzlocal | 本地时区获取 | |
| chinese_calendar | 中国法定节假日/调休 | （可选） |
| dateparser | 自然语言日期解析 | （可选） |
| faker | 假数据生成 | |
| freezegun | 时间冻结（测试） | |
| filetype | 文件类型探测（纯 py） | |
| icecream | 调试打印 | |
| ipdb | 调试器 | |
| pyinstrument | 采样性能分析 | 🆕 |
| memory_profiler | 内存分析 | |
| line_profiler | 行级性能分析 | |
| py-spy | 无侵入采样分析 | （可选）❗ |
| viztracer | 可视化执行追踪 | （可选）🆕 |
| snakeviz | cProfile 可视化 | （可选） |
| pipdeptree | 依赖树查看 | ⭐ |
| pip-tools | requirements 版本锁定 | |
| virtualenv | 虚拟环境 | |
| pypiserver | 内网私有 PyPI 源 | （可选，部署用） |
| GitPython | git 仓库操作 | |
| dulwich | 纯 Python git | （可选） |

## 二十一、开发质量、测试与文档

| 包名 | 用途 | 标记 |
|---|---|---|
| pytest | 测试框架 | ⭐ |
| pytest-cov | 覆盖率 | ⭐ |
| pytest-xdist | 并行测试 | |
| pytest-asyncio | 异步测试 | |
| pytest-mock | mock 支持 | |
| pytest-benchmark | 性能基准测试 | （可选）🆕 |
| pytest-html | HTML 测试报告 | |
| hypothesis | 属性测试 | （可选） |
| coverage | 覆盖率底层 | |
| responses | requests mock | |
| locust | 接口/服务压测 | （可选）🆕 |
| ruff | 超快 linter/格式化（Rust） | ❗ |
| black | 代码格式化 | |
| isort | import 排序 | |
| mypy | 类型检查 | |
| bandit | 安全扫描 | （可选） |
| pre-commit | 提交钩子 | （可选） |
| mkdocs | 文档站点 | |
| mkdocs-material | 文档主题 | |
| sphinx | 经典文档工具 | （可选） |

## 二十二、打包分发与 GUI 开发

| 包名 | 用途 | 标记 |
|---|---|---|
| pyinstaller | 打包 exe 分发 | ⭐❗（Win7 目标机需 `pyinstaller<6`，requirements 中已锁） |
| nuitka | 编译型分发 | （可选）❗ |
| cython | C 扩展构建 | |
| setuptools | 打包基石 | ⭐ |
| wheel | wheel 构建 | ⭐ |
| build | sdist/wheel 构建 | |
| PyQt5 | 桌面 GUI（Win7 兼容的最后大版本） | ⭐ |
| pyqt5-tools | Qt Designer 等工具 | （可选） |
| ttkbootstrap | 美化 tkinter | |
| customtkinter | 现代化 tkinter | （可选） |
| wxPython | 原生 GUI | （可选）❗ |

---

## 3.15 树的实际缺口（上游没有 cp315 的 Windows wheel）

**2026-12-20 复查**：逐个查过 PyPI 的文件列表，比 0.2.0 时只补回了一个——
**grpcio-tools**（grpcio 1.86 开始发 cp315 wheel，1.71.2 的 sdist 在本机仍编不过）。
其余仍缺，原因写在 `examples/requirements.txt` 对应行的 `skip315` 注释里；
3.15 锁定时按这个标记过滤，3.12 树不受影响。

| 包（3.12 树里的版本） | 上游 Windows wheel 最高的 cpXXX | 备注 |
|---|---|---|
| onnxruntime 1.32.0 | **cp314** | 这一条是下面一整组的根因 |
| open3d 0.20.0 | cp314 | 点云/网格处理 |
| faster-whisper 1.2.1 | 依赖 onnxruntime | ctranslate2 本体已有 cp315 wheel |
| rapidocr-onnxruntime 1.4.4 | 元数据 `Requires-Python <3.13` | 3.15 树里只有 `rapidocr` 本体（无推理引擎） |
| langchain-chroma 1.2.0 | 依赖新版 chromadb → onnxruntime | |
| h5py 3.16.0 | cp314 | HDF5 读写；3.15 树改用 `pytables`（有 cp315 wheel）或 Zarr |
| catboost 1.2.10 | cp314 | 梯度提升 |
| faiss-cpu 1.16.1 | cp314 | 向量检索 |
| gensim 4.4.0 | cp313 | NLP 主题模型 |
| kornia 0.9.2 / kornia-rs | kornia-rs 只到 cp314 | 视觉算法 |
| pyamg 5.4.1 | cp314 | 代数多重网格求解器 |
| pyaudio 0.2.14 | cp313，sdist 需 MSVC 编译失败 | 音频 I/O（录音/播放用 soundfile 代替） |
| pyLife 2.3.1 | 包是纯 Python，依赖 h5py（cp314） | 寿命/疲劳数据模型 |
| sdynpy 0.24.2 | 包是纯 Python（py3-none-any），依赖 h5py（cp314） | 声学/动力学矩阵库 |
| fasttext-wheel 0.9.2 | cp312 | 词向量/文本分类 |
| cadquery 2.8.0（连同 cadquery-ocp、trame 查看器） | cadquery-ocp 只到 cp314 | 3.15 树没有 CAD 参数化建模；需要它就用 3.12 树 |
| openseespy / openseespywin 3.8.0.0 | wheel 有，但 `opensees.pyd` 直接链 `python312.dll` | 3.15 树上 `import` 报 `DLL load failed`；3.12 树实测可用 |
| pygame 2.6.1 | wheel 只到 cp313 | 无 cp315 wheel，sdist 构建需要 MSYS2 预编译包，本机构建失败 |
| cvxpy 1.10.0 | cvxpy 本体已有 cp315 wheel | 硬依赖的 osqp / qdldl 只到 cp314，sdist 的 CMake 构建在本机失败 |
| chromadb（0.2.1 起两棵树都不装 3.15 版本） | 1.x 依赖 onnxruntime | 能装上的 0.3.23 与 pydantic 2.14 不兼容，import 即失败（实测），已从 3.15 清单删除 |

因为同一条 onnxruntime 缺口，3.15 树里这几个只能取旧版（不是压制选择，是解析
器给不出别的）：**markitdown 0.0.2**（新版经 magika → onnxruntime；0.0.2 实测能完成
HTML→Markdown 转换）、**pymupdf 1.28.2 / pymupdf4llm 2.0**（pymupdf>=2.2 直接依赖
onnxruntime）。3.12 树里它们都是最新版（0.1.10 / 2.3）。

## 明确不装的库（及原因）

| 排除项 | 原因 |
|---|---|
| TensorFlow / Keras / JAX | GPU 导向；新版原生库对 Win7 风险大。CPU 深度学习统一走 PyTorch + ONNXRuntime |
| PyQt6 / PySide6 / PySide2 | Qt6 官方要求 Win10+；GUI 统一用 PyQt5 / tkinter 系 |
| crewai / semantic-kernel / agno / dspy / smolagents | Agent 框架只保留 langchain、autogen、openai-agents 三家 |
| llama-index / haystack | 与 langchain 生态功能重叠（如需请单独评估） |
| deepspeed / bitsandbytes / vllm / sglang | GPU/服务器专用 |
| flet | Flutter 引擎不支持 Win7 |
| textual | 依赖 VT 终端，Win7 控制台体验差（rich + prompt_toolkit 替代） |
| FEniCS | 官方仅 Linux/conda，Windows 需容器单独部署 |
| ydata-profiling | 要求 numpy>=1.16,<2.4 且 pandas<3：装上它，整个科学计算核心栈（numpy/pandas/sklearn 链条）都会被压回旧版。EDA 概览用 pandas 自带能力，或单独开一个 venv 装它 |
| lifelines | 最新版 0.30.3 要求 `pandas>=2.1,<3.0`，会把核心栈的 pandas 压在 2.x。能配 pandas 3 的只有更早的 0.30.0，而上游自己的最新版明确不支持 pandas 3。生存分析可用 statsmodels / scikit-survival |
| statsforecast | 最新版 2.1.1 要求 `pandas<3.0`，同上。时间序列由 darts / tsfresh 覆盖（它们与 pandas 3 兼容） |
| sktime | 最新版 1.3.0 与 scikit-learn 1.10 不兼容，能被选中的只有 2022 年的 0.8.0；而 0.8.0 在 cp312/cp315 上没有 wheel，sdist 构建失败。装不上也没有意义 |
| pygwalker | 最新版 0.5.0.5 要求 `duckdb<2.0`，挡住核心栈的 duckdb 2 |
| moviepy | 最新版 2.2.1 要求 `pillow>=9.2,<12`，挡住核心栈的 pillow 13；能被选中的旧版（0.2.3.1）已停止维护。视频剪辑用 av / imageio-ffmpeg |
| rpaframework | 最新版 34.1.0 要求 `pywin32<=311`，挡住核心栈的 pywin32 312。Robot Framework 本体保留 |
| pyqt5-tools / qt5-tools / qt5-applications | Qt Designer / Linguist 工具包，不是运行时依赖。它们把整套 Qt5 工具二进制（约 2 GB）搬进 `qt5_applications\Qt\bin`，其中 `vccorlib140.dll` 需要 WinRT 的 `Ro*ForApartmentShutdown` / `RoGetApartmentIdentifier` —— Win7 没有，KxCom 也没有（它只实现 `RoInitialize`/`RoUninitialize`），门禁实测无法静态解决；而树里没有任何包 import 这条链。GUI 运行时仍保留 PyQt5（`pyqt5-qt5` 自带的那套 Qt5 二进制门禁全通过） |
| openseespy（仅 3.15 树） | 它的 `opensees.pyd` 直接链接 `python312.dll`（上游按 3.12 编译），在 3.15 树上 `import` 报 `DLL load failed`。3.12 树实测可用，保留 |
| sfepy | 唯一在解析阶段就被排除的包：`sfepy==2026.3` 的 sdist 在本机构建失败（setuptools 构建后端报错），且无 Windows wheel |
| ansys-mapdl-core | 它依赖的 `ansys-api-mapdl-v0==0.4.1` 的 setup.py 写了非法的 `python_requires ">=3.5.*"`，sdist 必定构建失败，上游也不提供 wheel |
| uv / poetry / pdm | 离线场景 pip + pypiserver 已够用 |
| langfuse / wandb / neptune | 强依赖云服务（自托管实验跟踪用 mlflow） |
| folium / geopandas / rasterio | GIS 类默认不装，如有测绘需求另行评估 |

## 候选清单（0.2.0 审阅后已收录 21 个；下面是来源、来历与代价）

**2026-12-15 审阅结果：下面 21 个「能干净加入」的包已全部写进 `examples/requirements.txt`（第二十三节），
两棵树都装上并过了全树扫描与两套套件；其中 `pygame` 与 `cvxpy` 在 3.15 树被 `skip315` 标记挡掉
（它们的依赖要现场编译，本机编译失败，见「3.15 树的实际缺口」）。「不能干净加入」的 3 个与 5 个 3.7 遗留没有收录。**

候选有三个来源，表里用「来源」列标出：

- **A = 你给的那份别人做的 Python 3.7 环境清单**（工作区根目录的 `requirements.txt`，
  157 条）。和 3.12 锁定比对：144 条我们已经有，13 条没有 —— 其中 8 条是这里列出的候选，
  另 5 条是 3.7 时代的遗留/已被替代（`backcall`、`pickleshare`、`pkgutil-resolve-name`、
  `backports.zoneinfo`、`PyPDF2`），不建议加：前两个 IPython 9 已经不用了，中间两个是
  Python<3.9 的补丁包，`PyPDF2` 已并入 `pypdf`（树里已有 7.4.0）。
- **B = 删掉 `lifelines` 之后补查生存分析替代**时找到的（`scikit-survival`）。
- **C = 自建的覆盖面核对表**：按"科研 + 工业设计常见需求"列了约 113 个代表性包，
  逐个在锁定里查名字，不在的再做下面的可装性验证（优化、单位/物性、地理、GUI、
  数据库、云存储、类型标注等）。同一张表里 `pint` 查出树里已有，`s3fs`/`kivy`
  查出会压低别人，都不算候选。

验证方法：把它加进 `examples/requirements.txt` 重新 `uv pip compile`（3.12 与 3.15
各跑一遍），对比新旧锁定：能否解析、有没有别的包被压低。2026-12-15 的结果是
**21 个候选在两棵树上都能干净加入、一处压低都没有**。「新增包」列是含它自己在内的
新包清单（不带版本号的包名就是全部新东西）。

| 候选 | 最新版 | 来源 | 新增包（含自身） | 用途 / 来历 |
|---|---|---|---|---|
| `acoular` | 26.8 | A | acoular, traits | 声阵列/波束成形（麦克风阵列成像、工业噪声源定位）。Acoular 开发团队，BSD-3。⚠ 它的 `Requires-Python` 写的是 `>=3.11,<3.15`，3.15 树装它超出了上游声明范围（uv 照样解析，纯 Python wheel），建议 3.15 树先 import 实测或只进 3.12 树 |
| `traits` | 7.3.0 | A | traits | 带类型校验的可观察属性（Enthought 出品，BSD）。acoular 依赖它；也是 Enthought 系科学 GUI 的基础 |
| `jupyter` | 1.1.1 | A | jupyter, jupyter-console | Jupyter 元包（Jupyter 开发团队，BSD）：一次装齐 notebook/lab/console；notebook、lab、ipykernel 树里已有，只差 console |
| `jupyter-console` | 6.6.3 | A | jupyter-console | 终端里的 Jupyter 前端（Jupyter 团队，BSD）；没有浏览器的内网机器上有用 |
| `maturin` | 1.16.0 | A | maturin | 用 PyO3 构建 Rust 扩展包（PyO3 项目，MIT OR Apache-2.0）；目标机上做混合 Python/Rust 扩展时用 |
| `PyLaTeX` | 1.4.2 | A | pylatex, ordered-set | 生成/编译 LaTeX 文档与片段（Jelte Fennema，MIT）；实验报告/批量出 PDF 用 |
| `bleach` | 6.4.0 | A | bleach | 基于白名单的 HTML 清洗（Mozilla，Apache-2.0）；Web 服务与报表导出防注入 |
| `ordered-set` | 4.1.0 | A | ordered-set | 记住插入顺序的集合（MIT）；PyLaTeX 的依赖，也常用于拓扑排序/网格处理 |
| `cvxpy` | 1.9.4 | C | clarabel, cvxpy, highspy, osqp, qdldl, scs, sparsediffpy | 凸优化建模 DSL（CVXPY 项目，Apache-2.0，源自斯坦福），自带 Clarabel/OSQP/SCS/HiGHS 求解器绑定 |
| `pyoptinterface` | 0.6.1 | C | pyoptinterface | 统一接口调用 Gurobi/CPLEX/MOSEK 等商业与开源 LP/MIP 求解器（MPL-2.0） |
| `numdifftools` | 0.11.2 | C | numdifftools | 数值微分/高阶导数与误差估计（Per A. Brodtkorb）；配合 scipy 做灵敏度与梯度诊断 |
| `periodictable` | 2.1.0 | C | periodictable | 元素与同位素物性表（NIST 的 Paul Kienzle，公有领域）；中子/X 射线散射、材料计算 |
| `asteval` | 1.0.10 | C | asteval | 基于 ast 的安全表达式求值器（lmfit 项目，MIT）；给用户写公式/参数表达式的入口（lmfit 本身就在树里） |
| `pygame` | 2.6.1 | C | pygame | 简单 2D 图形与仿真界面、教学（社区项目，LGPL） |
| `geopandas` | 1.2.1 | C | geopandas, pyogrio, pyproj | 地理/测绘数据（pandas 扩展，BSD-3）；顺带把 pyproj/pyogrio 带进来 |
| `pandas-stubs` | 3.1.2 | C | pandas-stubs | pandas 的类型标注（pandas 开发团队，BSD-3），mypy/pyright 静态检查用 |
| `scikit-fuzzy` | 0.5.0 | C | scikit-fuzzy | 模糊逻辑/隶属函数/模糊控制（SciPy 生态的 scikit-fuzzy 项目） |
| `pyshark` | 0.6 | C | pyshark | tshark 的 Python 封装（MIT）；抓包分析（需要目标机另装 Wireshark/tshark） |
| `html5lib` | 1.1 | C | html5lib | 按 WHATWG 规范实现的容错 HTML5 解析器（MIT）；爬虫/文档处理补充 |
| `azure-storage-blob` | 12.31.1 | C | azure-core, azure-storage-blob | Azure Blob 存储客户端（Microsoft，MIT） |
| `mysql-connector-python` | 26.10.0 | C | mysql-connector-python | MySQL 官方驱动（Oracle，GPLv2 + FOSS 例外）。⚠ 树里已有 MIT 许可的 `pymysql` 1.2.4 覆盖同一需求；要加它请留意许可证 |

**不能干净加入的**（在 3.12 树上实测会压低核心/上层包，按规则不建议进主清单）：

| 候选 | 来源 | 代价 |
|---|---|---|
| `scikit-survival` 0.28.0 | B | **把 scikit-learn 从 1.10.0 压到 1.9.1**；另外它是 GPL-3.0-or-later。生存分析（Cox/AFT）要用就单独开 venv |
| `s3fs` 2026.9.0 | C | 把 `boto3`/`botocore` 从 1.45.0 压到 1.43.117，`python-dateutil` 压回 2.9.0，`holidays` 压回 0.109 |
| `kivy` 2.3.2 | C | 同上一组压低（GUI 栈继续用 PyQt5 / tkinter / wxPython） |
| `pint` 0.26.2 | C | 树里已有（就是当前版本），不是候选 |

`lifelines`（生存分析另一选择）在"明确不装"表里：它最新的版本要求 `pandas<3`，比
`scikit-survival` 的代价更大。

以上 21 个"能干净加入"只验证了**解析层面**（uv 能解析、不压低现有包、两棵树版本一致）；
真正加入还要走：写进 `examples/requirements.txt` → 重生成两份锁定 → `uv pip install --exact`
→ `build_pack.py`（门禁 + 全树扫描）→ 两套套件，确认没有新的裸 Win7 缺口。

## 0.2.1 候选：来自 2026-12-20 Win7 验收报告 §8.3（**已按推荐处理**）

报告按"内网 Agent 软件/科研/工程"的用途列了这些候选。0.2.1 按推荐逐个验证后处理：

- **已收录**（两棵树都装，0 降级）：`distributed`、`pytest-timeout`、`tox`、`twine`、
  `setuptools-scm`、`hatchling`、`flit-core`、`poetry-core`、`pip-audit`、`cyclonedx-bom`、
  `meson`、`meson-python`、`scikit-build-core`、`cmake`、`pybind11`、`psycopg[binary]`、
  `djangorestframework`、`django-cors-headers`、`django-filter`、`scrapy`、`ldap3`、
  `pywinrm`、`python-lsp-server`、`jupyterlab-lsp`、`jupyterlab-git`、`myst-parser`、
  `pythonnet`、`pyusb`、`canopen`、`pycomm3`、`python-snap7`、`rasterio`、`rioxarray`、
  `folium`、`thermo`、`scikit-rf`、`asv`。
- **3.15 标 `skip315`**：`cantera`（无 cp315 wheel，sdist 的 CMake 配置失败）、
  `roslibpy`（依赖 autobahn，无 cp315 wheel 且 CFFI 构建失败）。
- **试装后放弃**：`pyads`（`import pyads` 需要 Beckhoff 的 `TcAdsDll.dll`，没有 TwinCAT 的
  机器上装了也用不了）。
- **未收录**：`nox`（与 `tox` 二选一）、`pyright`（依赖 Node 运行时，报告要求先实测 Node）、
  `fiona`（GeoPandas 2 已用 pyogrio，不重复）、`devpi-server`（应部署在受支持的 Linux 侧）。

| 优先级 | 候选 | 说明 |
|---|---|---|
| 高 | `distributed` | Dask 的分布式调度器（树里有 dask 没有它） |
| 高 | `pytest-timeout`、`tox` | 测试防挂起 / 3.12+3.15 矩阵执行（`nox` 二选一） |
| 高 | `twine`、`setuptools-scm`、`hatchling`、`flit-core`、`poetry-core` | 内网发布与常见构建后端（`build`/`wheel`/`pip-tools`/`pypiserver` 已在树里） |
| 高 | `pip-audit`、`cyclonedx-bom` | 漏洞检查 / SBOM（内网要自建漏洞库） |
| 高 | `meson`、`meson-python`、`scikit-build-core`、`cmake`（3.15 另加 `pybind11`） | 原生扩展构建链（Cython/CFFI/Ninja/Maturin 已在） |
| 后端 | `djangorestframework`、`django-cors-headers`、`django-filter` | Django REST 常用组合 |
| 采集 | `scrapy` | 大型爬取/管道/去重（动态页仍用 Playwright/Selenium） |
| 运维 | `ldap3`、`pywinrm` | AD/LDAP 与远程 Windows 自动化 |
| 体验 | `python-lsp-server`、`jupyterlab-lsp`、`jupyterlab-git`、`myst-parser` | LSP、Jupyter 的 Git/Markdown 工作流 |
| 工业/.NET | `pythonnet`、`pyusb`、`canopen`；按厂商 `pycomm3`/`python-snap7`/`pyads` | 需对应 .NET / LibUSB / 厂商驱动 |
| 地理 | `rasterio`、`rioxarray`、`folium` | 栅格与地图（GeoPandas/Shapely/pyproj 已在） |
| 专业 | `cantera`、`thermo`、`scikit-rf`、`roslibpy`（按需） | 化学/燃烧、热物性、射频、ROS Bridge |
| 性能 | `asv`（按需） | 与 pytest-benchmark/py-spy/line-profiler/VizTracer 互补 |

报告 §8.5 指出的重复功能栈（OpenCV 三个变体同装 42 个共享路径、Streamlit/Gradio/Dash/
Panel/NiceGUI/… 全装、mlflow 三件套共享 750 个文件等）属于"按 profile 拆分环境"的
产品决策，不在 0.2.1 里动。

**已实测但 0.2.1 没有动的项**：`mcp_use 1.7.0` 与树里的 mcp 2.x 不兼容（import 失败，
`RequestContext` 已移走）——要么升 mcp-use（会压别的包），要么删，等审阅；`weasyprint`
缺 GObject 原生库、`mpi4py` 缺 MPI 运行时（Win7 报告实测），两者都需要包外的原生组件；
`psycopg` 3（新项目用）报告建议加入候选。

## 安装与分发流程要点

1. **机器可读清单**：`examples/requirements.txt`（除 `pyinstaller<6` 外不锁版本；
   含全部"可选"项，也含 torch / torchvision / torchaudio）。
2. **锁定文件是唯一事实**：清单本身不锁版本，但每次发布都会生成一份完全锁定的
   `lock_cp312.txt` / `lock_cp315.txt`。生成方法（在联网开发机上，两条命令）：

   ```bat
   uv pip compile examples\requirements.txt --python-version 3.12 --refresh ^
       --python-platform windows -o examples\lock_cp312.txt

   rem 3.15 树先按行内标记 skip315 过滤（被标记的包及其原因就写在 requirements.txt 那一行）
   findstr /V "skip315" examples\requirements.txt > %TEMP%\req315.txt
   uv pip compile %TEMP%\req315.txt --python-version 3.15 --refresh ^
       --python-platform windows -o examples\lock_cp315.txt
   ```

   `--refresh` 不是可选项：不加它时 uv 的热缓存会给出更旧的非最大解（见下文「生成锁定必须带 `--refresh`」一节）。

   规则是：**核心栈必须最新**（numpy/scipy/pandas/matplotlib/scikit-learn/… 见
   `docs/packages.md` 各节 ⭐ 项）；其余包也逐个尝试到最新，做不到的**逐条记录
   原因**（谁挡住了它），而不是默认接受一个旧版本。挡在核心包前面的非核心包
   直接从清单里去掉（见"明确不装"表）。清单里只有三处有意钉住：
   `pyinstaller<6`（Win7 目标机硬性要求）、`cadquery==2.8.0`（见"已知压制"）、
   `cachetools<8`（不钉住 mlflow 3.x / pymc 6.x 就退到旧版）。
3. **安装工具用 uv**：一律显式指定目标解释器
   `uv pip install --python <目标树>\python.exe ...`，保证装进打包目录而非本机
   用户目录（目标树 `pip.ini` 设 site 级 `user = false` 双保险，见
   [playbook.md](playbook.md)）。同步一棵树就是一条命令：
   `uv pip install --python <树>\python.exe -r lock_cp312.txt --exact`
   —— 单一索引（PyPI），`--exact` 让 site-packages 与锁定完全一致（多余包会被摘掉）。
   实测两棵树这样装完后 `uv pip freeze` 与锁定逐条一致（3.12 树 958 条、3.15 树 910 条）。
4. **3.12 树全量装**：一次解析 + 一次 `--exact` 同步；解析能过但**装不上**的
   包（sdist 构建失败）单独记录。
5. **3.15 树装同一份清单能装的部分**：先按"是否存在匹配 ABI 的 Windows wheel"
   预过滤（`onnxruntime` 系、`open3d`、`sfepy` 等），再对剩余项一次性安装；
   任何一条构建失败都不允许牵连整批 —— 用二分定位到具体包并记录。
6. **离线分发**：联网机直接用锁定文件（比 requirements 更准确）
   `pip download -r lock_cp312.txt -d wheels --platform win_amd64 --python-version 3.12 --only-binary=:all:`，
   入离线环境后 `pip install --no-index --find-links=wheels ...`；长期可用
   pypiserver 搭内网源。
7. **外部组件清单**（另行部署）：ffmpeg、poppler、Tesseract、ghostscript、
   wkhtmltopdf、Graphviz、VISA 运行时、NI 驱动、CATIA V5、Office、MAPDL/DPF
   服务、playwright 浏览器包。
8. **pythonocc-core 特殊通道**：见附录 C。
9. ❗ 标记的包进离线环境前，先在改造后的 Python 树上实测（Win7 运行 +
   cp312/cp315 wheel 可得性）；无 cp315 wheel 的一律只进 3.12 树。

## 附录

### A. 与本仓库 requirements 文件的口径差异

- `examples/requirements.txt` 未收录「十四、爬虫与网页解析」一节（均为可选项）；
- `opencv-python` 与 `opencv-contrib-python` 二选一，requirements 只装
  `opencv-contrib-python`（超集，二者同装会文件冲突）；
- `pythonocc-core`（PyPI 无 wheel）、`pyoptsparse`（需 Fortran 编译）不进入批量安装。

### B. 已知压制（每条都有解析器给的原因，两棵树一律先试最新）

（生成方法见上面「安装与分发流程要点」第 2 条；这里的表就是那份"做不到最新的清单"。）

先给一个可核对的口径：0.2.1 用 `uv pip list --outdated`（对两棵树各自的解释器）逐包与
PyPI 当时的最新稳定版比对。0.2.0 的锁定（2026-12-15）在 2026-12-20 重跑时有
**3.12 落后 149 项、3.15 落后 138 项**；用同一份 requirements 以 `--refresh` 重新解析后
**两棵树各只剩 29 项不在最新**，且这 29 项逐条给出了原因（下表）。核心栈
（numpy 2.5.5 / scipy 1.18.1 / pandas 3.1.2 / matplotlib / scikit-learn /
torch 2.16.0 + torchvision 0.29.2 + torchaudio 2.11.1 / numba / polars / duckdb /
opencv / transformers 5.x）两棵树都在最新。

**生成锁定必须带 `--refresh`。** 实测：uv 的热缓存会退回更早的元数据视图，同一个
requirements 在旧缓存上解析出 onnx 1.22.0 / tensorboard 2.20.0，在干净缓存或加
`--refresh` 时解析出 onnx 1.24.0 / tensorboard 2.22.0。两份独立干净缓存的结果一致。

**下界也是必要的。** 解析器不保证给出"每个包都最大"的解：不加下界时它可能落在旧的
protobuf 5.x 分支上，连带把 onnx / tensorboard / grpcio-tools / google-api-core 一起拖旧。
所以 `examples/requirements.txt` 里写了 `protobuf>=7.37.1`，并在同一行注明原因。
同理 `cadquery==2.8.0` 也不能去掉——去掉后解析器会退到 cadquery 2.5.2，整条 trame
查看器栈消失（实测）。

下表是 2026-12-20 剩下的 29 项。"硬"是上游元数据直接互斥（强制最新版就无解）；
"软"是单独钉版可解、但代价是别的包后退——这类一律按"核心栈优先"取舍，代价列写清楚。

| 包 | 树里的版本 | 上游最新 | 类型 | 挡住它的东西 / 强行升的代价 |
|---|---|---|---|---|
| pyinstaller | 5.13.2 | 6.22.3 | 有意钉住 | PyInstaller 6 起官方弃 Win7；这是清单里唯一为 Win7 支持的硬钉 |
| vtk | 9.6.2 | 9.7.2 | 硬 | `cadquery-ocp 7.9.3.1.1` 元数据 `vtk==9.6.2` 精确锁定（3.15 树没有 cadquery，那里的 vtk 是 9.7.2） |
| cadquery-ocp / -proxy | 7.9.3.1.1 | 8.0.1.1.0 | 硬 | `cadquery>=2.8.0` 要求 `cadquery-ocp>=7.9.3.1,<8.0`，上游还没有用 OCP 8 的 cadquery |
| multimethod | 1.12 | 2.1 | 硬 | `cadquery>=2.8.0` 要求 `multimethod>=1.11,<2.0` |
| tokenizers | 0.23.3 | 1.0.0 | 硬 | `faster-whisper` 要求 `tokenizers` 0.13–0.23 区间；transformers 5.x 也用这一支 |
| typer | 0.27.3 | 0.29.5 | 硬 | `docling` 要求 `typer<0.28`（docling 是清单里的 PDF 结构化解析主力） |
| pymdown-extensions | 11.0.2 | 14.0.1 | 硬 | `mkdocs-material` 与 `marimo` 都要求 `pymdown-extensions<11` |
| srsly | 2.5.6 | 3.0.1 | 硬 | spaCy 一支的编译依赖，3.x 的 wheel/sdist 在本机不可用 |
| semchunk（只 3.15） | 3.2.5 | 4.1.1 | 硬 | `langchain-text-splitters`/`ragas` 要求 `semchunk>=2.2,<3` 一类上界 |
| cachetools | 7.3.6 | 8.0.5 | 软 | 强行取 8.0.5 会把 mlflow 压回 1.27、连带 22 项后退、11 项消失（实测） |
| cryptography | 50.0.2 | 51.0.1 | 软 | 强行取 51 会把 mlflow 3.18.2→3.2.0、datasets 5.2→1.1.1、litellm 后退（实测） |
| celery | 5.6.3 | 5.7.0 | 软 | 5.7 要求 `python-dateutil<3`，而 dateutil 4.0.0 是最新；两棵树统一取 dateutil 最新 |
| importlib-metadata | 8.9.0 | 10.2.0 | 软 | 强行取 10.2 会压 litellm / datasets / docling 后退（实测） |
| google-api-core / proto-plus / googleapis-common-protos | 2.46.2 / 1.29.0 / 1.76.0 | 已最新 | — | 本轮已随 protobuf 7 一起升到最新（原先被 autogen 钉住，见"本轮移除"） |
| graphql-core | 3.2.14 | 3.3.2 | 软 | `graphene 3.4.3` 要求 `graphql-core<3.3`；取 3.3.2 就得让 graphene 后退 |
| graphene | 3.4 | 3.4.3 | 软 | 同上（二者互斥，取的是能让对方保持最新的组合） |
| invoke | 2.2.1 | 3.0.3 | 硬 | `fabric 3.2.3` 要求 `invoke<3.0` |
| albucore | 0.0.24 | 0.3.17 | 软 | 0.3.x 与 `albumentations 2.0.8` 的组合要求这一支 |
| doclang / pyvista-validation / sofar / mpmath / jiter / tomlkit / tree-sitter / docutils / mcp-use / langchain-mcp-adapters / safehttpx / audioop-lts | 见锁定 | 见上表 out | 软 | 都是被各自主包（docling / pyvista / sonar / sympy / openai / streamlit / marimo / litellm / gradio / speechrecognition 等）的上界钉住；强行钉新版会让那个主包后退一个主版本 |

本轮（0.2.1）移除的包：`pyautogen` / `autogen-agentchat` / `autogen-core` /
`autogen-ext`（把 protobuf 钉在 <6，挡住了 6 个核心包的最新）、`acoustics`
（2022-07 的 0.2.6 用 `scipy.special.sph_harm`，SciPy 已删除，两棵树 import 均失败）、
以及 3.15 树上的 `chromadb 0.3.23` 及其专属依赖 `clickhouse-connect` / `hnswlib`
（1.x 需要 onnxruntime，能装上的 0.3.23 与树里的 pydantic 2.14 不兼容，import 即失败）。

曾经压制、这一轮已经解开的：`jupyterlab`（4.6.7→4.7.0）、`notebook`（7.6.6→7.7.0）、
`python-dateutil`（2.9.0→4.0.0）、`mlflow`（1.27.0→3.18.1，只 3.15 树）、
`pymc`/`pytensor`（5.27.1/2.37.0→6.5.0/3.4.1，只 3.15 树）、`boto3`/`botocore`、
`grpcio`、`cantools`、`cytriangle`、`anthropic`、`fastapi`、`google-auth`、`holidays`、
`librosa`、`pyuff`、`s3transfer`、`safehttpx`、`posthog`、`py-key-value-aio`。

### C. 装完之后仍要回核的组合

- Win7 目标机：`pyinstaller<6`（6 起官方弃 Win7）——这是清单里唯一的硬钉；
- `numba` 对 numpy 有上限（如 numba 0.62 要求 numpy ≤ 2.3）：自己换版本时
  装完要回核 numpy/pandas/numba/sklearn 的组合；本发布版里这一组是解析器给的一致组合；
- `py_fatigue`：0.2.0 实测两棵树都能装 py-fatigue 3.1.0（纯 Python），不需要为它压低 numba/numpy；
- torch / torchvision / torchaudio 三个都在清单里且都是最新（2.15.0 / 0.29.2 / 2.11.1）：
  PyPI 的 Windows wheel 就是 CPU 构建，不需要 PyTorch 的 CPU 专用索引，也没有 `+cpu` 本地版本号。

### D. pythonocc-core（conda 复制法）

PyPI 无 wheel，conda-forge 有 win-64 构建（7.9.3）。不要用 conda 直接装进
目标树（conda 会把整棵树当作自己的 env 根，写入自己的 python 与 conda-meta，
破坏独立目录结构）。正确做法：

1. 开发机建独立环境
   `conda create -p <独立路径> python=3.12 pythonocc-core=7.9.3 -c conda-forge`；
2. 把 `<环境>\Lib\site-packages\OCC\` 复制进目标树 `Lib\site-packages\`；
3. 把 `<环境>\Library\bin\` 里的 OCCT 运行时 DLL 复制到 `OCC\Core\` 旁
   （与 .pyd 同目录即可被加载）；
4. 用 3.12 树（cp312 ABI 兼容）；换其他版本前先确认 conda-forge 是否有对应构建。
