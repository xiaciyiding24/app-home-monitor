# OOXML 字体嵌入技术说明

> 本文档说明 `scripts/font_embedder.py` 的实现原理，
> 以及为何这是现有 skill 生态的"真空地带"及解决方案。

## 背景：为什么需要字体嵌入

用户需求："包含字体库，不要出现导出字体报错"。

现有 skill 生态的 Word 导出（skill-fund-news-daily、document-skills:docx）都**只按名称引用字体**（设置 `w:eastAsia` 字体名），依赖打开机器已安装该字体。问题：
- 在没有目标字体的机器上打开 docx，字体会被替换或显示异常
- "导出字体报错"常见原因：中文字体未设 `w:eastAsia`、字体名设置不当、图表字体缺失导致乱码

**真正的解决方案**：将字体文件嵌入 docx 内部（OOXML 字体嵌入），docx 自带字体，任何机器打开都不缺字体。

## OOXML 字体嵌入原理（ECMA-376 规范）

docx 本质是一个 ZIP 包，内部是 OOXML（XML + 媒体资源）。字体嵌入需要：

### 1. 字体文件 Obfuscation（混淆）

OOXML 规范要求嵌入的字体文件必须做 obfuscation（混淆），防止直接提取使用：
- 生成一个 GUID（如 `A1B2C3D4-E5F6-7890-1234-567890ABCDEF`）
- 将 GUID 按 mixed-endian 解析为16字节密钥：
  - 前3组（4+2+2字节）按小端反转
  - 后2组（2+6字节）按大端不变
- 用这16字节密钥 XOR 字体文件的前32字节（16字节用2次）
- 混淆后的字体存为 `.odttf`（obfuscated OpenType）

### 2. 修改 OOXML XML 结构

嵌入字体需修改4个 XML 文件：

#### word/embeddings/fntN.odttf
混淆后的字体文件，存入此目录。

#### word/fontTable.xml
在对应字体的 `<w:font>` 元素下添加嵌入属性：
```xml
<w:font w:name="思源黑体">
  <w:embedRegular r:id="rId100" w:obfuscated="A1B2C3D4E5F67890..."/>
  <w:embedBold r:id="rId101" w:obfuscated="..."/>
  <w:embedItalic r:id="rId102" w:obfuscated="..."/>
  <w:embedBoldItalic r:id="rId103" w:obfuscated="..."/>
</w:font>
```

#### word/_rels/fontTable.xml.rels
添加字体 part 的关系：
```xml
<Relationship Id="rId100"
  Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/font"
  Target="embeddings/fnt1.odttf"/>
```

#### [Content_Types].xml
添加字体 mime 类型：
```xml
<Override PartName="/word/embeddings/fnt1.odttf"
  ContentType="application/vnd.open-truetype-font"/>
```

## font_embedder.py 实现

`scripts/font_embedder.py` 实现了完整的字体嵌入流程：

### 核心函数

| 函数 | 作用 |
|------|------|
| `_guid_to_obfuscation_bytes(guid)` | GUID转16字节密钥（mixed-endian） |
| `obfuscate_font(font_data, guid)` | XOR混淆字体前32字节 |
| `embed_fonts_into_docx(docx_path, font_configs, subset)` | 主函数：嵌入字体到docx |
| `get_default_font_configs(fonts_dir)` | 查找思源字体配置 |
| `_subset_font(font_path, chars)` | 可选子集化（需fonttools） |

### 字体配置

默认嵌入思源黑体+思源宋体（SIL OFL 协议，开源可商用可嵌入）：
```python
font_configs = [
    {"name": "思源黑体", "regular": ".../SourceHanSansSC-Regular.otf", "bold": ".../Bold.otf", ...},
    {"name": "思源宋体", "regular": ".../SourceHanSerifSC-Regular.otf", "bold": ".../Bold.otf", ...},
]
```

### 子集化（减小体积）

思源黑体完整版约10MB，嵌入后docx体积较大。`_subset_font` 用 fonttools 保留常用汉字+ASCII，可将字体缩减至2-3MB。fonttools 缺失时降级为完整字体。

## 与 word_exporter.py 的配合

`word_exporter.py` 生成 docx 时：
1. 所有 run 设置 `w:eastAsia` + `w:ascii` 字体名为"思源黑体"（防导出报错）
2. 调用 `embed_fonts_into_docx` 将思源字体嵌入 docx（防打开缺字体）
3. 两者配合，彻底解决"导出报错"和"打开缺字体"两个问题

## 降级处理

- 若 `assets/fonts/` 无思源字体文件 -> 降级使用 Windows 自带字体（微软雅黑），不嵌入，docx 仍可打开（在Windows上）
- 若 fonttools 未安装 -> 不子集化，嵌入完整字体（体积较大）
- 若字体嵌入失败 -> docx 仍可用，依赖系统字体

## 验证方法

嵌入字体后，可用以下方法验证：
1. 将 docx 复制到没有思源字体的机器打开，确认字体显示正常
2. 解压 docx，检查 `word/embeddings/` 下是否有 `.odttf` 文件
3. 检查 `word/fontTable.xml` 是否含 `<w:embedRegular>` 等属性
