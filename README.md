# Email Manager — 邮箱管理器

批量下载邮箱附件，支持正则/时间过滤，评分并导出 Excel 报告。适用于大量实验报告、作业邮件等重复性邮件整理。

**支持邮箱:** QQ、163、126、Gmail、Outlook/Hotmail、阿里云、新浪、搜狐 及任意 IMAP 邮箱

## 快速开始

### 1. 安装依赖

```bash
pip install -r requirements.txt
```

### 2. 获取邮箱授权码/应用密码

| 邮箱 | 授权方式 | 获取路径 |
|------|---------|---------|
| **QQ 邮箱** | 授权码 | 设置 → 账户 → POP3/IMAP/SMTP 服务 → 生成授权码 |
| **163/126** | 授权码 | 设置 → POP3/SMTP/IMAP → 开启 IMAP → 新增授权码 |
| **Gmail** | 应用专用密码 | Google 账号 → 安全性 → 两步验证 → 应用专用密码 |
| **Outlook** | 应用密码 | Microsoft 账号 → 安全性 → 应用密码 |
| **阿里云** | 邮箱密码 | 使用邮箱密码（非阿里云账号密码） |
| **新浪** | 授权码 | 设置 → 客户端 pop/imap/smtp → 开启并获取 |

### 3. 启动

**Windows:** 双击 `start.bat`  
**Linux/Mac:** `bash start.sh`

或直接运行：

```bash
# Web 界面 (推荐)
streamlit run email_manager/web_ui.py

# 命令行
python -m email_manager --help
```

---

## Web 界面使用流程

```
左侧边栏: 输入 QQ 邮箱 + 授权码 → 点击连接
    ↓
标签页 ① 获取邮件: 选日期/写过滤 → 获取 → 勾选 → 下载附件
    ↓
标签页 ② 评分规则: 编辑规则 → 执行评分 → 查看分布
    ↓
标签页 ③ 导出报告: 选列 → 导出 Excel → 下载文件
```

---

## 命令行使用

### 首次配置

```bash
python -m email_manager config
```

按提示选择邮箱提供商并输入地址和授权码，保存到 `~/.email-manager/config.yaml`。

授权码也支持通过环境变量设置：

```bash
export QQ_MAIL_AUTH_CODE="你的授权码"
```

### 搜索邮件

```bash
# 按主题和日期搜索
python -m email_manager fetch --subject "实验报告" --since 2026-04-01 --limit 50

# 按发件人正则匹配
python -m email_manager fetch --sender "@school\.edu\.cn" --before 2026-05-01

# 仅未读、限制数量
python -m email_manager fetch --unread --limit 20

# 保存结果到 JSON 供后续使用
python -m email_manager fetch --subject "每日汇总" --output-json emails.json
```

### 下载附件

```bash
# 下载指定 UID 的附件
python -m email_manager download --uids "123,456,789"

# 从 JSON 文件下载
python -m email_manager download --input-json emails.json

# 仅下载特定格式
python -m email_manager download --input-json emails.json --extensions .pdf,.xlsx

# 指定输出目录
python -m email_manager download --input-json emails.json --output-dir ./my_downloads
```

### 评分

```bash
# 使用配置文件中的规则
python -m email_manager score --input-json emails.json --threshold 20

# 使用自定义规则文件
python -m email_manager score --input-json emails.json --rules my_rules.yaml

# 保存评分结果
python -m email_manager score --input-json emails.json --output-json scored.json
```

### 导出 Excel

```bash
python -m email_manager export --input-json scored.json --output report.xlsx
```

### 一键运行 (fetch → download → score → export)

```bash
python -m email_manager run \
  --subject "实验报告" \
  --since 2026-04-01 \
  --limit 200 \
  --extensions .pdf,.xlsx,.docx \
  --threshold 10 \
  --output ./output/2026-04-report.xlsx
```

---

## 评分规则编写

评分规则用 YAML 定义，支持四种类型：

```yaml
rules:
  # 关键词匹配 — 正文或主题中出现指定词汇即得分
  - name: "实验通过"
    type: keyword
    field: body              # body 或 subject
    keywords: ["PASS", "合格", "通过", "数据正常"]
    match_mode: any          # any: 匹配任意一个; all: 必须全部匹配
    score: 30
    required: true           # 必选规则，不满足则排除该邮件

  # 正则匹配 — 灵活匹配正文/主题/发件人
  - name: "学号格式"
    type: regex
    field: body
    patterns: ["\d{10}", "学号.*\d+"]
    match_mode: any
    score: 10

  # 时间合规 — 检查邮件发送时间是否在规定范围内
  - name: "按时提交"
    type: time_compliance
    field: date
    expected_hour_start: 8
    expected_hour_end: 18
    expected_weekdays: [0, 1, 2, 3, 4]   # 周一至周五
    score: 20

  # 也可以设置截止时间
  - name: "截止时间前"
    type: time_compliance
    field: date
    before_deadline: "2026-05-15 18:00:00"
    score: 25

  # 附件检查 — 检查附件数量和类型
  - name: "包含报告"
    type: attachment_count
    field: attachments
    min: 1
    max: 5
    expected_extensions: [".pdf", ".xlsx", ".docx"]
    score: 10
```

---

## 配置文件

默认配置路径: `~/.email-manager/config.yaml`

```yaml
provider: qq                       # qq/163/126/gmail/outlook/aliyun/sina/sohu/other

imap:
  server: imap.qq.com              # 根据 provider 自动设置
  port: 993
  username: "your@example.com"
  authorization_code: ${MAIL_AUTH_CODE}   # 支持环境变量

attachments:
  output_dir: ./downloads
  dedup_by_hash: true
  max_size_mb: 50
  subdir_by_date: true     # 按 YYYY-MM 创建子目录

scoring:
  threshold: 0
  rules: []                # 评分规则

export:
  output_dir: ./output
```

---

## 文件夹结构

```
email-manager/
├── start.bat / start.sh       # 启动脚本
├── requirements.txt
├── config.yaml.example        # 配置示例
├── email_manager/
│   ├── web_ui.py              # Streamlit Web 界面
│   ├── cli.py                 # Click 命令行
│   ├── __main__.py
│   ├── models.py              # 数据模型
│   ├── config.py              # 配置管理
│   ├── imap_client.py         # IMAP 客户端
│   ├── email_parser.py        # 邮件解析 (GB2312/UTF-8)
│   ├── filters.py             # 过滤器
│   ├── attachments.py         # 附件下载 + SHA256 去重
│   ├── scoring.py             # 评分引擎
│   └── exporter.py            # Excel 导出
└── output/                    # 默认输出目录
```
