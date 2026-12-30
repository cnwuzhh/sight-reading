# 测试与验收报告（Test & Verification Report）

测试日期：2026-12-30  
运行环境：Debian GNU/Linux 12 (bookworm), x86_64, Python 3.11.2, 12 CPU, 15.8 GB RAM

## 一、实际使用的软件及版本

| 软件 / 库 | 实际版本 | 来源 / 路径 |
|---|---|---|
| Audiveris | `5.11.0` | `.tools/audiveris/opt/audiveris/bin/Audiveris` |
| OpenJDK (Audiveris 内置) | `25.0.3 LTS` | `.tools/audiveris/opt/audiveris/lib/runtime/bin/java` |
| MuseScore Studio 4 | `4.7.8` | `.tools/musescore/squashfs-root/AppRun` |
| OpenCV | `5.1.0` | `.venv` (`opencv-python-headless`) |
| Pillow / NumPy / SciPy | `13.0.0 / 2.4.6 / 1.17.1` | `.venv` |
| lxml / music21 / PyMuPDF | `6.2.1 / 10.5.3 / 2.3` | `.venv` |
| FastAPI / Uvicorn / pytest | `0.170.4 / 0.58.0 / 9.2.0` | `.venv` |
| Tesseract OCR (外部 CLI) | 未安装（可选） | 缺省使用版面分析回退 |

---

## 二、自动化测试结果（`pytest -v tests/`）

执行总数：**14 项** | 通过：**14 项** | 失败：**0 项** | 耗时：79.89s

| 测试用例 | 类型 | 结果 | 覆盖场景 |
|---|---|---|---|
| `test_natural_sort_order` | 单元测试 | PASS | `page1..page11` 自然排序 |
| `test_preprocessing_yellow_and_skewed_page` | 合成图测试 | PASS | 泛黄纸张检测、2.8° 倾斜自动纠偏、多候选图生成 |
| `test_staff_and_system_detection_grand_staff_not_split` | 合成图测试 | PASS | 钢琴双谱表大括号识别，不拆分为独立曲目 |
| `test_auto_segmentation_single_page_multiple_pieces` | 合成图测试 | PASS | 单页多首独立曲目自动分割 |
| `test_cross_page_continuation_not_split` | 合成图测试 | PASS | 跨页曲目保持合并，不误拆分 |
| `test_musicxml_validator_piano_polyphony_pickup_tuplet_quartet` | 结构/规则测试 | PASS | 钢琴双谱表、弱起+附点+三连音、同谱表双声部、弦乐四重奏、分谱导出与 MXL 打包 |
| `test_negative_sample_violin_pitch_range_and_duration_overflow` | 负面样本测试 | PASS | 小提琴低于 G3（C3）告警与超满小节告警；Class-A 修复绝不篡改音高和时值 |
| `test_cross_page_musicxml_merger` | 结构测试 | PASS | 跨页 MusicXML 受控合并与拼接处伪终止线清理 |
| `test_web_review_interface_endpoints` | Web API 测试 | PASS | FastAPI 复核工作台 `/` 与 `/api/health` |
| `test_synthetic_roundtrip_violin_3_4_f_major` | **合成端到端闭环**（MuseScore→PNG→Audiveris→MusicXML→MuseScore） | PASS | 3/4 拍、1 个降号（F 大调）、8 小节、首小节逐音 `C5, Bb4, A4, Bb4, C5, D5` 与结束音 `F4` 100% 匹配 |
| `test_low_quality_noise_image_graceful_handling` | 负面端到端测试 | PASS | 纯噪声低质量图安全返回 0 曲目，不崩溃、不编造音符 |
| `test_cli_doctor_and_validate` | CLI 测试 | PASS | `python -m score_omr doctor` 与 `validate` |
| `test_real_page_03_no5_moderato_auto_split_and_reference_checks` | **真实样本端到端测试**（`5.jpg`） | PASS | 自动分离顶部 ①~⑩ 弓法示例与下方 No.5 Moderato；1 个降号、3/4 拍、32 小节、无低于 G3 音符、前三小节 `C5, Bb4, A4, Bb4, C5, D5`、尾小节 `F4`+双四分休止符全部实测通过 |
| `test_real_3page_layout_analysis_detects_systems_and_examples` | **真实样本版面测试**（3 页教材实拍） | PASS | 3 页真实实拍图（含泛黄纸张、倾斜、手写铅笔标注、书页透印）的五线谱系统与示例分离检测 |

---

## 三、真实乐谱端到端运行结果

### 真实样本集 A：用户提供的 3 页小提琴教材实拍（`input/real_violin_book/`）

输出目录：`output_real_violin_book/`（使用 `manifest.json` 批量处理 3 页共 4 首正式曲目 + 2 组顶部弓法示例）

| ID | 曲目 | 类型 | 来源页 | 调号 | 拍号 | 小节 | 音符 | 时值通过 | 视觉覆盖率 | 状态 | 实测观察与问题 |
|---|---|---|---:|---|---|---:|---:|---:|---:|---|---|
| `005` | `No_005_Moderato` | main | 3 | 1 降号 (F 大调) | 3/4 | 32 | 185 | 32/32 (100%) | 94.5% | **PASS** | 顶部 10 个弓法示例自动分离；32 小节、1 降号、3/4 拍、前三小节 `C5,Bb4,A4,Bb4,C5,D5`、尾小节 `F4`+双休止符、最低音 G3 (MIDI 55)；注：`enhanced` 候选将首小节前 3 音标为 `1/3` 三连音（`original` 候选为 6 个标准八分音符），建议人工复核首小节 |
| `ex_005` | `No_005_Bowing_Examples_1_to_10` | example | 3 | 1 降号 | 2/4(尾) | 10 | 60 | 1/1 (100%) | 63.6% | **REVIEW** | 成功独立识别 10 个弓法示例小节，未混入正式曲目 |
| `003` | `No_003_Moderato` | main | 1 | 1 升号 (G 大调) | 2/4 | 21 | 163 | 17/21 (81.0%) | 95.9% | **REVIEW** | 调号(1升)、拍号(2/4)、音域(G3~B5)、首小节十六分音符均正确；因手写笔记/弯曲，4 个小节时值告警进入复核 |
| `002` | `No_002_Allegro_moderato` | main | 1 | 未检出 | 未检出 | 17 | 113 | 0/0 | 59.8% | **REVIEW** | 顶部纸张严重泛黄+手写铅笔标注+书页弯曲，Audiveris 误判谱号导致八度偏低（MIDI 35~60），系统如实标为 REVIEW 禁止静默放行 |
| `004` | `No_004_Allegretto` | main | 2 | 1 升号 (G 大调) | 未检出 | 19 | 107 | 0/0 | 65.1% | **REVIEW** | 调号与音域(G3~B5)正确，拍号受顶部弯曲/阴影影响未检出且含 2 处声部重叠，如实标为 REVIEW |
| `ex_004` | `No_004_Bowing_Examples` | example | 2 | 1 升号 | 2/4 | 2 | 7 | 1/2 (50%) | 54.6% | **REVIEW** | 右侧窄幅弓法示例独立输出，如实标为 REVIEW |

### 真实样本集 B：Audiveris 官方公开乐谱样本（`input/samples/`）

### 样本 1：`input/samples/allegretto.png`（单页钢琴大谱表）
- **输出目录**：`output/001_Piece_001/`
- **识别曲目数**：1 首（来源页码：`[1]`）
- **乐器 / 谱表 / 声部**：1 个乐器（Piano）/ 2 谱表 / 3 声部（voice 1, 5, 6）
- **小节 / 音符**：17 小节，145 音符，1 和弦，9 休止符（2/4 拍，2 个升号）
- **规则验证**：XML 有效，music21 解析通过，17/17 小节时值检查通过（100%），声部重叠 0，音域告警 0
- **MuseScore 4.7.8 渲染与回吐对照**：成功生成 `.mscz / .pdf / .png / .mid`，导入前后 parts/staves/voices/measures/notes 完全一致（0 项调整）
- **视觉验证**：系统数 3 vs 3，谱表数 6 vs 6，视觉复核覆盖率 95.1%，冲突数 0
- **最终状态**：**`PASS`**

### 样本 2：`input/samples/Dichterliebe01.pdf`（2 页多乐器声乐+钢琴总谱 PDF）
- **输出目录**：`output_pdf_demo/001_Piece_001/`
- **识别曲目数**：1 首（跨页合并，来源页码：`[1, 2]`，共 7 个乐谱系统）
- **乐器 / 谱表 / 声部**：2 个乐器（Voice + Piano）/ 3 谱表 / 7 声部（含 4 条跨谱表声部）
- **小节 / 音符**：27 小节（含 2 个弱起/不完全小节），410 音符，67 休止符（2/4 拍，3 个升号）
- **多候选对比**：对 `original / enhanced / binary` 三个候选自动评测，选出 `original`（时值通过 54/54 = 100%，多候选一致率 99.76%）
- **导出产物**：完整总谱 `.musicxml / .mxl / .mscz / .pdf / .mid / PNG`，并自动拆分导出 2 份乐器分谱 `parts/part_01_Voice.musicxml`、`parts/part_02_Piano.musicxml` 及左右对照图 `comparison/side_by_side.png`
- **最终状态**：**`REVIEW`**（原因：检测到钢琴声部 16 处复杂跨谱表声部时间重叠与 1 处视觉 profile 相似度 0.63，如实进入人工复核队列，绝不伪装为 PASS）

---

## 四、未执行测试与当前已知限制

1. **未提供真实样本**：工作区未包含《小提琴 No.5 Moderato》原始图片，以及手机倾斜实拍/老旧泛黄真扫描件/含中文标题实拍书页；相应预处理与规则能力已通过合成样本验证，待提供真实图片后可直接运行复测。
2. **可选系统 OCR 未安装**：容器内未安装外部 `tesseract` CLI 及中文语言包（`chi_sim`），因此纯靠图片上方的中文/英文曲目标题识别目前回退为 `Piece_001` 命名（不编造曲名），可通过安装 `tesseract-ocr` 或在 `manifest.json` / Web 界面中补充曲名。
3. **复杂演奏标记与曲面矫正**：Audiveris 对指法、弓法、部分装饰音识别有限，系统已在验证报告中显式标注未确认演奏标记；严重书脊弯曲的 3D 曲面矫正（dewarp）当前为自动检测/基础几何纠偏，极端弯曲拍摄件建议先展平或借助专用展平工具。
4. **视觉对照中的小节线计数**：在密集连音/符干场景下，OpenCV 形态学小节线检测可能把部分竖直符干误计为候选分割线（如 `allegretto.png` 视觉框数多于 XML 实际 17 小节），不影响 Audiveris 的准确小节识别，后续可结合 Audiveris `.omr` 内部精确小节坐标进一步提升小节级像素对齐精度。
