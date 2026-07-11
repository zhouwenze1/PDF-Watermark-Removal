# PDF Watermark Removal Tool

PDF 水印去除工具 —— 基于 Flask 的 Web 应用，支持两种水印去除方法，可配置并发线程数。

*自己用的,让AI整理了下,有需要的人可以拿去用*

---

## 功能特性

- **两种水印去除方法**：直接 PDF 操作（Fitz 无损）和图像识别（OpenCV 颜色遮罩）
- **Web 图形界面**：上传 PDF → 配置参数 → 一键处理 → 下载结果
- **多线程可配置**：根据 CPU 核心数自由调节并发线程数
- **参数灵活可调**：每种方法都提供详细的调控参数，适应不同类型的水印
- **纯本地运行**：无需联网，所有处理在本地完成，保障文件安全

---

## 两种水印去除方法

| 方法 | 原理 | 适用场景 | 清晰度 |
|------|------|----------|--------|
| **Fitz 直接操作** | 直接操作 PDF 结构层，通过删除注释、移除 XObject 引用、按关键词红注覆盖来去除水印 | 文本水印、注释水印、固定区域水印，水印是独立 PDF 元素的情况 | 无损（保留原始清晰度） |
| **OpenCV 图像识别** | 将 PDF 页面渲染为图片，通过 HSV 颜色范围遮罩匹配水印区域，用白色覆盖后重新合成为 PDF | 复杂图像水印、半透明水印、嵌入背景的水印，需要颜色匹配的情况 | 取决于 DPI 设置（建议 200~300） |

### Fitz 直接操作

适合水印以独立 PDF 元素（注释、文本、图片对象）形式存在的情况：

- 删除注释：移除 PDF 文档中的所有注释层
- XObject 前缀匹配：按名称前缀移除嵌入的图片/对象引用
- 覆盖区域：用纯色矩形覆盖指定坐标区域
- 文本关键词：检测页面文本中的关键词，用背景色覆盖

### OpenCV 图像识别

适合水印嵌入图像层、无法通过 PDF 结构操作移除的情况：

- 渲染 PDF 页面为高清图片
- 通过 HSV 颜色范围筛选水印区域
- 高斯模糊遮罩边缘过渡
- 用白色填充覆盖后重新合成为 PDF

---

## 快速开始

### 环境要求

- Python 3.8+
- pip（Python 包管理工具）

### 安装

```bash
# 克隆仓库
git clone https://github.com/zhouwenze1/PDF-Watermark-Removal.git
cd PDF-Watermark-Removal

# 安装依赖
pip install -r requirements.txt
```

### 运行

```bash
python app.py
```

启动后在浏览器中访问 `http://127.0.0.1:5000` 即可使用。

---

## 使用指南

### 1. 上传 PDF

在页面顶部拖拽 PDF 文件到上传区域，或点击选择文件。

### 2. 选择方法并配置参数

#### Fitz 直接操作

| 参数 | 说明 | 默认值 |
|------|------|--------|
| 删除注释 | 移除所有注释元素 | 勾选 |
| XObject 前缀 | 按前缀匹配移除图像对象引用 | 空（不启用） |
| 覆盖区域 | 用纯色矩形覆盖指定区域，格式：`x0, y0, x1, y1` | 空（不启用） |
| 覆盖颜色 | RGB 颜色值，取值范围 0~1，如 `1, 1, 1` 为白色 | `1, 1, 1` |
| 文本关键词 | 要检测并覆盖的水印文本关键词，多个用逗号分隔 | 空（不启用） |

#### OpenCV 图像识别

| 参数 | 说明 | 默认值 |
|------|------|--------|
| 渲染 DPI | 页面渲染清晰度，越高越清晰但越慢 | 300 |
| 图像格式 | 中间图像格式，JPEG 体积小，PNG 无损 | JPEG |
| JPEG 质量 | JPEG 压缩质量，范围 10~100 | 95 |
| HSV 下限 | 水印颜色的 HSV 下限值，格式：`H, S, V` | `160, 160, 160` |
| HSV 上限 | 水印颜色的 HSV 上限值，格式：`H, S, V` | `255, 255, 255` |
| 高斯模糊核 | 遮罩边缘模糊程度，奇数，1 为不模糊 | 1 |

### 3. 配置并发线程数

根据 CPU 核心数自动推荐，可手动调节。

- Fitz 直接操作：按页顺序处理（单线程），线程数配置对 Fitz 方法的实时影响较小
- OpenCV 图像识别：每页独立处理，线程数决定并行度，设置为 CPU 核心数通常效果最佳

### 4. 开始处理

点击"开始处理"按钮，等待处理完成。

### 5. 下载结果

处理完成后点击"下载处理后的 PDF"按钮下载结果文件。

---

## API 接口

工具提供以下 REST API 接口，可直接通过 HTTP 请求调用：

### 上传文件

```http
POST /upload
Content-Type: multipart/form-data

file: <PDF 文件>
```

### 处理文件

```http
POST /process
Content-Type: application/json

{
    "filepath": "<上传后的文件路径>",
    "method": "fitz_direct | opencv_raster",
    "workers": 4,
    "params": { ... }
}
```

### 下载结果

```http
GET /download/<job_id>
```

---

## 项目结构

```
PDF-Watermark-Removal/
├── app.py              # Flask 后端主程序
├── templates/
│   └── index.html      # Web 前端界面
├── requirements.txt    # Python 依赖清单
├── uploads/            # 上传文件暂存目录
├── output/             # 处理结果输出目录
└── temp/               # 临时工作目录
```

---

## 依赖清单

- [Flask](https://flask.palletsprojects.com/) — Web 框架
- [PyMuPDF (fitz)](https://pymupdf.readthedocs.io/) — PDF 读写和操作
- [OpenCV](https://opencv.org/) — 图像处理和颜色遮罩
- [NumPy](https://numpy.org/) — 数值计算
- [Pillow](https://python-pillow.org/) — 图像格式转换

---

## 许可证

本项目基于 MIT 许可证开源。详见 [LICENSE](LICENSE) 文件。

---

## 贡献

欢迎提交 Issue 和 Pull Request。

1. Fork 本仓库
2. 创建你的特性分支 (`git checkout -b feature/amazing-feature`)
3. 提交你的更改 (`git commit -m 'Add some amazing feature'`)
4. 推送到分支 (`git push origin feature/amazing-feature`)
5. 创建一个 Pull Request
