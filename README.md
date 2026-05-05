# Bug Detective

智能 Bug 根因分析与溯源 Agent — 给它一个 bug 描述或截图，它自动在代码中定位问题，生成修复方案，并反向推导出引入 bug 的 commit，附带完整的根因分析链。

## Features

- **自动定位问题** — 分析 bug 描述或截图，在代码库中搜索并定位根因
- **生成修复方案** — 自动生成精准的代码补丁，可一键应用
- **Git 溯源** — 通过 `git blame` + `git log` + `git bisect` 反向追踪引入 bug 的 commit
- **完整分析链** — 输出从现象到根因的完整因果推理链，不是黑盒
- **支持截图输入** — 可直接传入 UI bug 截图，多模态分析
- **交互/CLI 双模式** — 支持命令行参数和交互式输入

## How It Works

```
Bug 描述/截图
    │
    ▼
┌─────────────────────────────────────────────┐
│  Phase 1: 理解 Bug                          │
│  解析描述、分析截图、提取关键信息            │
└──────────────────┬──────────────────────────┘
                   ▼
┌─────────────────────────────────────────────┐
│  Phase 2: 探索代码库                        │
│  list_files → search_code → read_file       │
└──────────────────┬──────────────────────────┘
                   ▼
┌─────────────────────────────────────────────┐
│  Phase 3: 定位根因                          │
│  代码逻辑分析 + git_blame 逐行追溯          │
└──────────────────┬──────────────────────────┘
                   ▼
┌─────────────────────────────────────────────┐
│  Phase 4: Git 溯源                          │
│  git_log → git_show → git_diff              │
│  锁定引入 bug 的 commit + 引入原因          │
└──────────────────┬──────────────────────────┘
                   ▼
┌─────────────────────────────────────────────┐
│  Phase 5: 生成修复                          │
│  输出精准补丁，可选自动应用                  │
└──────────────────┬──────────────────────────┘
                   ▼
┌─────────────────────────────────────────────┐
│  Phase 6: 分析报告                          │
│  根因分析链 + 引入 commit + 修复方案        │
└─────────────────────────────────────────────┘
```

## Quick Start

### 1. 安装依赖

```bash
git clone https://github.com/your-username/bug-detective.git
cd bug-detective
pip install -r requirements.txt
```

### 2. 设置 API Key

```bash
export ANTHROPIC_API_KEY="sk-ant-..."
```

### 3. 运行

```bash
# 文本描述 bug
python cli.py --project /path/to/your/project --bug "用户登录后白屏，控制台报 TypeError: Cannot read property 'map' of undefined"

# 带截图
python cli.py --project /path/to/your/project --bug "页面样式错乱" --image screenshot.png

# 交互模式
python cli.py --project /path/to/your/project
```

## Usage

```
python cli.py --project PROJECT [OPTIONS]
```

| 参数 | 简写 | 说明 |
|------|------|------|
| `--project` | `-p` | **必填** 项目根目录路径 |
| `--bug` | `-b` | Bug 描述文本 |
| `--image` | `-i` | Bug 截图路径（PNG/JPG） |
| `--model` | `-m` | Claude 模型，默认 `claude-sonnet-4-20250514` |
| `--output` | `-o` | 报告输出文件路径 |
| `--apply` | | 分析完成后自动应用修复补丁 |
| `--dry-run` | | 预览修复但不实际修改文件 |
| `--quiet` | `-q` | 静默模式，只输出最终报告 |
| `--api-key` | | Anthropic API Key |

### Examples

```bash
# 基础用法
python cli.py -p ./myapp -b "接口返回 500"

# 带截图 + 使用 Opus 模型
python cli.py -p ./myapp -b "布局错乱" -i bug.png -m claude-opus-4-20250514

# 分析并自动修复
python cli.py -p ./myapp -b "数组越界" --apply

# 预览修复
python cli.py -p ./myapp -b "空指针" --dry-run

# 输出报告到文件
python cli.py -p ./myapp -b "..." -o report.md

# 静默模式（适合 CI）
python cli.py -p ./myapp -b "..." -q -o report.md
```

## Programmatic Usage

```python
from agent import BugDetectiveAgent, format_report, apply_fixes

# 初始化
agent = BugDetectiveAgent(
    project_root="./myapp",
    model="claude-sonnet-4-20250514",
)

# 分析
result = agent.analyze("登录接口返回 500，数据库连接超时")

# 带截图
result = agent.analyze("页面布局错乱", image_path="bug.png")

# 查看报告
print(format_report(result, output_path="report.md"))

# 应用修复
apply_fixes(result, "./myapp", dry_run=False)
```

## Agent Tools

Agent 内置 9 个工具，覆盖代码探索、Git 操作、命令执行全流程：

| Tool | Description |
|------|-------------|
| `read_file` | 读取文件内容，支持行范围 |
| `search_code` | 正则搜索代码库 |
| `list_files` | 列出目录结构 |
| `git_log` | 查看提交历史 |
| `git_show` | 查看 commit 详情和 diff |
| `git_blame` | 逐行追溯代码来源 |
| `git_diff` | 对比版本差异 |
| `run_command` | 执行 shell 命令 |
| `generate_fix` | 记录修复补丁 |

## Output Example

分析完成后输出结构化报告：

```
## 🐛 Bug 根因分析报告

### Bug 概述
用户登录后页面白屏，控制台报 TypeError: Cannot read property 'map' of undefined

### 受影响文件
- src/components/UserDashboard.tsx:42
- src/hooks/useUserData.ts:18

### 根因分析
1. useUserData hook 在用户未登录时返回 null 而非空数组
2. UserDashboard 直接对返回值调用 .map() 未做空值检查
3. 根因是 commit abc1234 重构时移除了默认值

### 引入 Commit
- Hash: abc1234
- Author: zhangsan
- Date: 2024-01-15
- Message: "refactor: 简化 useUserData hook"
- 引入原因: 移除了 `|| []` 的默认值兜底

### 修复方案
在 useUserData.ts:18 添加空值兜底，或在 UserDashboard.tsx 添加条件渲染

### 分析链摘要
1. 搜索 "Cannot read property 'map'" → 定位到 UserDashboard.tsx
2. 读取文件 → 发现 .map() 无空值保护
3. git_blame 第 42 行 → 追溯到 commit abc1234
4. git_show abc1234 → 确认重构移除了默认值
5. 生成修复：添加空值兜底
```

## Requirements

- Python 3.10+
- [Anthropic API Key](https://console.anthropic.com/)
- Git（项目需要是 git 仓库）

## License

MIT
