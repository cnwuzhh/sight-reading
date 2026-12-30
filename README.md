# Score OMR — 智能五线谱图片识别与转换系统

基于本地开源技术栈（**Audiveris 5.11.0 + MuseScore Studio 4.7.8 + OpenCV + Python + lxml + music21 + PyMuPDF + FastAPI**）构建的可批量运行的智能五线谱识别、自动分曲、跨页合并、多声部校验与渲染交付系统。默认 100% 本地运行，不依赖任何付费 API。

---

## 核心特性

1. **只读原图与自然排序**：自动计算 SHA256 与感知哈希（dHash）识别重复扫描页（绝不自动删除重复乐段），严格执行自然排序（`page2` 在 `page10` 之前），支持 `manifest.json` 人工指定顺序与边界。
2. **自适应图像预处理**：EXIF 旋转、自动透视矫正、霍夫直线纠偏、CIE LAB 通道去黄与背景光照均衡、透印抑制、自适应二值化，生成 `original / enhanced / grayscale / binary` 多候选图像并保留全部变换参数。
3. **层级版面分析与自动分曲**：建立 `Document -> Page -> Region -> System -> Staff -> Measure -> Voice -> Event` 数据模型；识别大括号/中括号与跨谱表小节线（绝不拆分钢琴左右手或合奏总谱）；多特征启发式评分实现单页多曲目分割、跨页曲目合并及顶部教学示例分离（`examples_mode: separate / ignore / include_as_appendix / review`）。
4. **Audiveris 5.x 无头批处理引擎**：保留原始 `.omr` 与原始 `.musicxml`，支持多预处理候选结果对比与择优（以结构完整性、时值通过率、声部无冲突与版面匹配为依据，而非盲目以音符数量取胜）。
5. **多声部与跨页受控合并**：基于 `lxml` 与精确有理数 `fractions.Fraction` 重建声部时间线，正确区分和弦与独立声部、钢琴大谱表、多乐器总谱、弱起、附点与三连音；支持多页 PDF 整体识别及 XML 层级受控合并，并可选导出各乐器分谱。
6. **音乐规则验证与 A/B/C 分级修复**：仅对 A 类确定性 XML 结构问题进行局部无损修补并记录 `corrections.json`；禁止凭空编造音符、禁止强改音高八度或增删音符凑小节时值。
7. **MuseScore Studio 4 渲染与视觉对照**：使用 `-r 300 -j <job.json> -platform offscreen` 批量导出 `MSCZ / PDF / PNG / MIDI` 并做导入回吐对照，生成绿/黄/红/灰四色小节标注图、左右并排对照图及可疑小节局部对比图。
8. **本地人工复核 Web 工作台**：内置 FastAPI 本地界面，支持批量上传、编辑 `manifest.json` 边界、单曲重跑、查看对照图与报告、单曲及全量 ZIP 下载。

---

## 快速安装

```bash
cd sight-reading
bash scripts/install.sh
```

检查运行环境与工具版本：

```bash
.venv/bin/python -m score_omr doctor
```

> **无桌面 Linux 容器说明**：
> - Audiveris 5.11.0 通过 `JAVA_TOOL_OPTIONS="-Djava.awt.headless=true -Dsun.java2d.uiScale=1"` 与可移植 `fontconfig` 在无 X11 环境下运行。
> - MuseScore Studio 4.7.8 通过 `-r 300 -j <job.json> -platform offscreen` 在无桌面环境稳定批量导出，无需 Xvfb。

---

## 命令行使用

```bash
# 1. 环境检查
.venv/bin/python -m score_omr doctor

# 2. 识别单张图片
.venv/bin/python -m score_omr recognize \
  --input ./input/samples/allegretto.png \
  --output ./output

# 3. 批量识别整个文件夹（自动分曲 + 跨页合并 + 视觉验证）
.venv/bin/python -m score_omr recognize \
  --input ./input \
  --output ./output \
  --auto-split \
  --merge-pages \
  --polyphony auto \
  --validate

# 4. 识别多页 PDF
.venv/bin/python -m score_omr recognize \
  --input ./input/samples/Dichterliebe01.pdf \
  --output ./output_pdf \
  --auto-split

# 5. 仅分析版面与曲目边界（生成可编辑 manifest.json）
.venv/bin/python -m score_omr analyze \
  --input ./input \
  --output ./analysis

# 6. 使用人工修正后的 manifest.json 识别
.venv/bin/python -m score_omr recognize \
  --input ./input \
  --manifest ./analysis/manifest.json \
  --output ./output

# 7. 单独验证 MusicXML
.venv/bin/python -m score_omr validate \
  --score ./output/001_Piece_001/001_Piece_001.musicxml \
  --output ./validation_out

# 8. 仅用 MuseScore 重新渲染
.venv/bin/python -m score_omr render \
  --score ./output/001_Piece_001/001_Piece_001.musicxml \
  --output ./rendered

# 9. 单曲重跑 & 断点续跑
.venv/bin/python -m score_omr retry --project . --piece 001
.venv/bin/python -m score_omr resume --project .

# 10. 启动本地人工复核 Web 界面
.venv/bin/python -m score_omr web --project . --host 127.0.0.1 --port 8765
```

---

## 配置说明

默认配置位于 [config/default.yaml](config/default.yaml)，用户覆盖项可写入 [config/overrides.yaml](config/overrides.yaml)。所有配置项均在流水线中生效。

## 测试与许可证

运行完整自动化测试（含单元与 Audiveris + MuseScore 端到端集成测试）：

```bash
.venv/bin/pytest -v tests/
```

- 测试报告详见 [TEST_REPORT.md](TEST_REPORT.md)
- 第三方软件及依赖许可证详见 [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md)
