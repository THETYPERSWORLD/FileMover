# FileMover

按目录搜索文件、勾选后批量移动或删除的 Windows 小工具。纯 PySide6，不建索引、不常驻、不联网。

![界面](docs/preview.png)

## 功能

- **指定目录搜索**：选一个目录（或拖入多个目录当多个根），默认递归，可勾「仅当前层」。
- **按文件名**：包含匹配，空格分隔多个词是 AND，支持 `*` `?` 通配；只匹配文件名，不匹配路径。
- **按类型**：填扩展名（逗号或空格分隔），或用「预设 ▾」下拉并入 图片 / 视频 / 音频 / 文档 / 压缩包 五组。
- **批量操作**：勾选后「移动」或「删除」；移动有重名对话框（替换 / 跳过 / 重命名 / 取消，可对所有项生效）。
- **撤销**：只回退移动，保留最近 50 步；删除进系统回收站，不走程序内撤销。
- **结果表**：五列（名称 / 所在目录 / 类型 / 大小 / 修改时间）可排序、可多选（含 全选 / 反选 / 只选同类型），右键打开文件、在资源管理器中定位、复制路径、移动到…、删除；双击＝定位文件。结果可导出成 txt（6 列，UTF-8 BOM + CRLF，Excel 直接开）。
- **记住状态**：窗口大小、列宽、排序、上次目录、最近使用的目录。

搜索范围是「每次现扫」：不维护索引文件，插拔硬盘、改文件都不会出现索引过期问题。代价是大目录首次扫描要等，扫描中可取消。

## 环境

- Windows 10 / 11（用到回收站与资源管理器 Shell 接口，只能跑 Windows）
- Python 3.9+（开发机实测 3.13.12）
- 运行依赖只有一个：`PySide6>=6.5`（实测 6.12.0）

```bat
python -m pip install -r requirements.txt
python main.py
```

源码运行与打包运行的区别只在图标路径：`main.py` 的 `resource_path()` 打包后读 `sys._MEIPASS`，源码运行时读项目根目录。

## 打包

需要额外装 `pyinstaller==6.19.0`（6.x 才支持 Python 3.13）。

**单文件版**（体积 60–90MB，启动要先解包到 `%TEMP%`，慢 1–3 秒）：

```powershell
$SRC = (Get-Location).Path      # 在源码目录执行，先把路径定成绝对路径
python -m PyInstaller --noconfirm --clean --onefile --windowed --name FileMover `
  --icon "$SRC\FileMover.ico" --add-data "$SRC\FileMover.ico;." `
  --distpath "$SRC\out" --workpath "$SRC\build" --specpath "$SRC\build" main.py
```

**文件夹版**（推荐日常用，启动快、杀软误报少）：

```powershell
$SRC = (Get-Location).Path
python -m PyInstaller --noconfirm --clean --windowed --name FileMover `
  --icon "$SRC\FileMover.ico" --add-data "$SRC\FileMover.ico;." `
  --distpath "$SRC\out_dir" --workpath "$SRC\build_dir" --specpath "$SRC\build_dir" main.py
```

产物分别是 `out\FileMover.exe` 和 `out_dir\FileMover\FileMover.exe`（文件夹版要连 `_internal\` 整个目录一起拷）。

两个坑，都踩过：

1. `--add-data` 在 Windows 上用 **分号** 分隔源与目标（`"FileMover.ico;."`），写成冒号会当文件名的一部分。
2. 指定 `--specpath` 后，`--add-data` / `--icon` 里的**相对路径按 spec 所在目录解析**，不是当前目录。所以这两处一律写绝对路径，否则报 `Unable to find ...\build\FileMover.ico`。

## 目录结构

```
main.py                 入口：图标、任务栏 AppUserModelID、主题
core/search.py          目录遍历、条件解析（文件名 AND / 类型 / 仅当前层 / 隐藏文件）
core/ops.py             批量移动（同卷 rename、跨卷流式复制 + sha256 双校验）与删除（系统回收站）
core/recycle.py         Shell 回收站调用与「该盘有没有回收站」探测
core/journal.py         撤销日志（append-only JSONL，只记移动）
core/volume.py          长路径、卷根、同卷判断、资源管理器定位
ui/main_window.py       主窗口、右键菜单、状态持久化
ui/model.py             表格模型、排序、行首选中色条
ui/theme.py             一套浅色 QSS（换主色只改 ACCENT）
ui/workers.py           后台线程（扫描 / 操作），每线程独立处理异常回传
```

## 已知限制

- 结果上限 20,000 条；超出只保留前 20,000 条并提示缩小范围。
- 删除不可撤销（进系统回收站，需要还原请用资源管理器的回收站）；程序内「撤销」只回退移动。
- 「仅当前层」勾上时不进子目录；隐藏文件默认跳过（不跳系统文件）。
- 没有进度条，扫描/操作进度只刷新状态行；超大目录首批回调前界面无动效。
- 类型框与文件名框都为空时不允许搜索（避免把整个目录列进表里）。
- 索引、FTS、后台常驻、跨平台都不在范围内，搜索每次现扫。