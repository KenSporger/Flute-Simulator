# Flute Simulator

![](resources/snapshot/flute-simulator.png)


> **拥有一支属于你自己的金笛！**  

本项目可以读取标准 MIDI 文件，按时间轴推算当前应按下的键位（Boehm 系、B 尾指法表），并在预先标定好的长笛 2D 图上叠加半透明高亮。支持更换你喜欢的长笛型号以及音色。

---

## 环境依赖与安装

- **Python** 3.10+（建议 3.11）
- **操作系统**：macOS / Windows / Linux（需图形界面以运行 Pygame 窗口）

默认会用 SoundFont 发声，需先装 **系统自带的 FluidSynth 动态库**（`libfluidsynth`），再装 Python 包；两者缺一不可。

### 1. 安装 FluidSynth 系统库（`pyfluidsynth` 依赖它，不能只用 pip）

**macOS（Homebrew）**

```bash
brew install fluid-synth
```

**Linux（示例）**

```bash
# Debian / Ubuntu
sudo apt install fluidsynth

# Fedora
sudo dnf install fluidsynth
```

**Windows**：从 [FluidSynth Releases](https://github.com/FluidSynth/fluidsynth/releases) 安装，或将 `fluidsynth` 提供的 DLL 所在目录加入 `PATH`（与所用 Python 位数一致）。

### 2. Python 虚拟环境与项目依赖

```bash
cd flute-simulator
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
python3 -m pip install -r requirements.txt
```

不需要 SoundFont 发声时，可在运行 `play_flute.py` 时加 **`--no-soundfont`**（无需系统 FluidSynth）。

依赖说明（见 `requirements.txt`）：


| 依赖                       | 用途                                       |
| ------------------------ | ---------------------------------------- |
| `mido`                   | 解析 MIDI                                  |
| `numpy`                  | 图像梯度、标定中的数值计算                            |
| `Pillow`                 | 加载 PNG、绘制叠加层                             |
| `pygame`                 | 窗口显示与标定交互                                |
| `opencv-python-headless` | Live Wire 标定中的 Sobel 梯度等（无 GUI 的 OpenCV） |
| `pyfluidsynth`            | 可选：FluidSynth Python 绑定，用于 SoundFont 发声              |
| `sounddevice`             | 可选：把合成音频送到声卡（与 Pygame 显示并行）                      |


---

## 如何使用

**请始终在仓库根目录执行命令**，以便正确解析 `resources/` 下的相对路径。

### 1. 默认播放

```bash
python3 play_flute.py
```

默认读取 `resources/score/chromatic scale test.mid`进行播放

### 2. 使用自己的 MIDI 文件

用 Sibelius、MuseScore、Finale 等导出 `.mid` 后，放入 `resources/score/`，再通过 `--midi` 指向。

```bash
python3 play_flute.py --midi "resources/score/carmen intermezzo.mid"
```

### 3. 更换长笛音色

```bash
python3 ./play_flute.py --soundfont "resources/soundfont/MuseScore_General.SF2"
```

项目默认提供了[papelmedia-flute](https://www.polyphone.io/en/soundfonts/flutes/217-papelmedia-flute)音色，可以通过替换`resources/soundfont/default.sf2`或者指定`--soundfont`参数来使用其他的音色，推荐两个免费的音色库：
+ [polyphone](https://www.polyphone.io/en/soundfonts/flutes) 
+ [MuseScore_General](https://ftp.osuosl.org/pub/musescore/soundfont/MuseScore_General/)

一些非官方制作的soundfont通常没有按照标准格式排，正常长笛音色库是在`program=73`，但是大多个人制作放在`program=0`，本项目会自适应地先尝试使用`program=73`，如果失败则回退到`program=0`。

### 4. 更换长笛模型

1. 准备 PNG 长笛图（如 `resources/model/my_flute.png`）。
2. 在仓库根目录运行：

  ```bash
 python3 calibrate_flute.py --image resources/model/my_flute.png --out resources/model/flute_calibration.json
  ```

   窗口过小可加：`--width 2400 --height 1200`。

3. 标定操作：**圆形**两次左键定圆；**磁性轮廓**左键锚点 → **Enter** 闭合 → **空格** 写入；**Tab** 切换模式；**←/→** 换键；**S** 保存；**Esc/Q** 退出（未保存需连按两次确认）。
4. 验证：

  ```bash
 python3 play_flute.py --calibration resources/model/flute_calibration.json --midi "resources/score/chromatic scale test.mid"
  ```

---

## 仓库结构与各文件作用

### `resources/` 资源层级


| 路径                  | 作用                                             |
| ------------------- | ---------------------------------------------- |
| `resources/score/`    | MIDI、Sibelius 工程、谱面截图等（与演奏相关的**非代码**文件）        |
| `resources/soundfont/` | 默认 **`default.sf2`**，供 `play_flute.py` FluidSynth 发声用   |
| `resources/model/`    | 长笛示意图 PNG、以及 `**flute_calibration.json`** 标定数据       |


标定 JSON 里的 `"image"` 字段为**相对仓库根目录**的路径（例如 `resources/model/default.png`）。

### 代码与其它


| 路径                                    | 作用                                                                           |
| ------------------------------------- | ---------------------------------------------------------------------------- |
| `requirements.txt`                    | Python 依赖版本下限                                                                |
| `flute/`                         | 长笛乐器抽象：键位 ID、标定顺序、MIDI→指法表                                                   |
| `flute/keys.py`                       | 键位 ID、中文标签、标定时的按键顺序                                                          |
| `flute/fingerings.py`                 | Boehm B 尾：MIDI 音高 → 按下键位集合（可 JSON 覆盖）                                        |
| `calibration/`                    | 标定几何与工具：Live Wire、读写标定 JSON                                                  |
| `calibration/flute_calibration_io.py` | 标定 JSON：圆形 / 多边形键区；默认路径 `resources/model/flute_calibration.json`             |
| `calibration/livewire.py`             | 「磁性轮廓」路径搜索、多边形简化等                                                            |
| `display/`                        | `pygame_compat.py`：Pygame 与 PIL、字体、视口缩放                                      |
| `midi_util/`                      | `midi_timeline.py`、`midi_print_msg.py`（MIDI **代码**工具，不是 `resources/score/`） |
| `play_flute.py`                   | 播放 / 可视化入口；默认 `resources/soundfont/default.sf2`，`--no-soundfont` 静音 |
| `calibrate_flute.py`              | 交互标定入口                                                                       |


---

## 致谢

- **长笛外观模型**：感谢 [三响（Sankyo）](https://sankyoflutes.com/models/gold-flutes/14k-gold/) 官网公开的高清素材；
- **交互与产品形态**：乐器指法可视化的呈现方式，参考了 [Tomplay](https://tomplay.com/)的设计；
- **长笛音色**：采用了[Simon Tristan Papel](https://www.polyphone.io/en/soundfonts/flutes/217-papelmedia-flute)老师制作的音色；

---

## 许可证

若您后续将本项目开源，请自行补充 `LICENSE` 文件并在此 README 中写明许可条款。