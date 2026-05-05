"""
Bug Detective Agent — 智能 Bug 根因分析与溯源 Agent

给定 bug 描述或截图，自动：
1. 在代码中定位问题
2. 生成修复方案
3. 反向推导出引入 bug 的 commit
4. 附带完整的根因分析链
"""

import anthropic
import json
import subprocess
import os
import sys
import base64
import mimetypes
from pathlib import Path
from datetime import datetime


# ─── Tool Schemas ────────────────────────────────────────────────────────────

TOOLS = [
    {
        "name": "read_file",
        "description": "读取文件内容。返回指定行范围的内容。",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "文件路径（相对于项目根目录或绝对路径）"},
                "start_line": {"type": "integer", "description": "起始行号（从1开始），不填则从头开始", "default": 1},
                "end_line": {"type": "integer", "description": "结束行号，不填则读到文件末尾", "default": 0},
            },
            "required": ["path"],
        },
    },
    {
        "name": "search_code",
        "description": "在代码中搜索关键词或正则表达式。返回匹配的文件、行号和内容。",
        "input_schema": {
            "type": "object",
            "properties": {
                "pattern": {"type": "string", "description": "搜索的关键词或正则表达式"},
                "path": {"type": "string", "description": "搜索的目录路径，默认为项目根目录", "default": "."},
                "file_pattern": {"type": "string", "description": "文件名过滤，如 '*.py', '*.js'", "default": ""},
            },
            "required": ["pattern"],
        },
    },
    {
        "name": "list_files",
        "description": "列出目录下的文件和子目录。",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "目录路径，默认为项目根目录", "default": "."},
                "recursive": {"type": "boolean", "description": "是否递归列出", "default": False},
                "max_depth": {"type": "integer", "description": "递归最大深度", "default": 3},
            },
            "required": [],
        },
    },
    {
        "name": "git_log",
        "description": "查看 git 提交历史。返回 commit hash、作者、日期、message。",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "限制查看某个文件的历史", "default": ""},
                "limit": {"type": "integer", "description": "返回的提交数量", "default": 30},
                "grep": {"type": "string", "description": "过滤 commit message 关键词", "default": ""},
                "since": {"type": "string", "description": "起始日期，如 '2024-01-01'", "default": ""},
            },
            "required": [],
        },
    },
    {
        "name": "git_show",
        "description": "查看某个 commit 的详细信息，包括 diff。",
        "input_schema": {
            "type": "object",
            "properties": {
                "commit_hash": {"type": "string", "description": "commit hash（完整或缩写）"},
            },
            "required": ["commit_hash"],
        },
    },
    {
        "name": "git_blame",
        "description": "查看文件每一行的最后修改者和 commit。用于追踪某行代码是谁在什么时候写的。",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "文件路径"},
                "start_line": {"type": "integer", "description": "起始行号", "default": 0},
                "end_line": {"type": "integer", "description": "结束行号", "default": 0},
            },
            "required": ["path"],
        },
    },
    {
        "name": "git_diff",
        "description": "查看两个 commit 之间的差异，或工作区的变更。",
        "input_schema": {
            "type": "object",
            "properties": {
                "commit_a": {"type": "string", "description": "起始 commit，留空则对比工作区", "default": ""},
                "commit_b": {"type": "string", "description": "结束 commit", "default": ""},
                "path": {"type": "string", "description": "限制某个文件", "default": ""},
            },
            "required": [],
        },
    },
    {
        "name": "run_command",
        "description": "执行 shell 命令。用于运行测试、编译、lint 等。注意：不会自动 cd 到项目目录。",
        "input_schema": {
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "要执行的命令"},
                "timeout": {"type": "integer", "description": "超时秒数", "default": 60},
            },
            "required": ["command"],
        },
    },
    {
        "name": "generate_fix",
        "description": "生成修复补丁。指定文件路径和要替换的内容。",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "文件路径"},
                "old_code": {"type": "string", "description": "要替换的原始代码"},
                "new_code": {"type": "string", "description": "替换后的新代码"},
                "explanation": {"type": "string", "description": "修复说明"},
            },
            "required": ["path", "old_code", "new_code", "explanation"],
        },
    },
]


# ─── Tool Execution ──────────────────────────────────────────────────────────

class ToolExecutor:
    """Execute tools on behalf of the agent."""

    def __init__(self, project_root: str):
        self.project_root = Path(project_root).resolve()
        self.fixes = []  # collected fix patches

    def execute(self, tool_name: str, tool_input: dict) -> str:
        dispatch = {
            "read_file": self._read_file,
            "search_code": self._search_code,
            "list_files": self._list_files,
            "git_log": self._git_log,
            "git_show": self._git_show,
            "git_blame": self._git_blame,
            "git_diff": self._git_diff,
            "run_command": self._run_command,
            "generate_fix": self._generate_fix,
        }
        handler = dispatch.get(tool_name)
        if not handler:
            return json.dumps({"error": f"Unknown tool: {tool_name}"})
        try:
            return handler(**tool_input)
        except Exception as e:
            return json.dumps({"error": str(e)})

    def _resolve(self, path: str) -> Path:
        p = Path(path)
        if p.is_absolute():
            return p
        return (self.project_root / p).resolve()

    def _read_file(self, path: str, start_line: int = 1, end_line: int = 0, **kw) -> str:
        fp = self._resolve(path)
        if not fp.exists():
            return json.dumps({"error": f"File not found: {fp}"})
        lines = fp.read_text(encoding="utf-8", errors="replace").splitlines()
        total = len(lines)
        end = end_line if end_line > 0 else total
        start = max(1, start_line) - 1
        end = min(end, total)
        selected = lines[start:end]
        numbered = [f"{i+start+1:4d} | {l}" for i, l in enumerate(selected)]
        return json.dumps({
            "file": str(fp),
            "total_lines": total,
            "showing": f"{start+1}-{end}",
            "content": "\n".join(numbered),
        }, ensure_ascii=False)

    def _search_code(self, pattern: str, path: str = ".", file_pattern: str = "", **kw) -> str:
        search_dir = self._resolve(path)
        cmd = ["grep", "-rn", "--color=never", "-E", pattern, str(search_dir)]
        if file_pattern:
            cmd = ["grep", "-rn", "--color=never", "-E", "--include", file_pattern, pattern, str(search_dir)]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=30, cwd=str(self.project_root))
        output = result.stdout.strip()
        if not output:
            return json.dumps({"matches": 0, "message": f"No matches for '{pattern}'"})
        lines = output.splitlines()[:100]  # cap output
        return json.dumps({"matches": len(lines), "results": lines}, ensure_ascii=False)

    def _list_files(self, path: str = ".", recursive: bool = False, max_depth: int = 3, **kw) -> str:
        target = self._resolve(path)
        if not target.is_dir():
            return json.dumps({"error": f"Not a directory: {target}"})

        entries = []
        if recursive:
            for root, dirs, files in os.walk(target):
                depth = Path(root).relative_to(target).parts
                if len(depth) >= max_depth:
                    dirs.clear()
                    continue
                # skip common ignored dirs
                dirs[:] = [d for d in dirs if d not in {".git", "node_modules", "__pycache__", ".venv", "venv", ".tox", "dist", "build"}]
                for f in files:
                    rel = Path(root).relative_to(target) / f
                    entries.append(str(rel))
                for d in dirs:
                    rel = Path(root).relative_to(target) / d
                    entries.append(str(rel) + "/")
        else:
            for item in sorted(target.iterdir()):
                name = item.name
                if name in {".git", "node_modules", "__pycache__"}:
                    continue
                entries.append(name + "/" if item.is_dir() else name)

        return json.dumps({"path": str(target), "entries": entries[:500]}, ensure_ascii=False)

    def _git_log(self, path: str = "", limit: int = 30, grep: str = "", since: str = "", **kw) -> str:
        cmd = ["git", "log", f"--max-count={limit}", "--oneline", "--format=%H|%h|%an|%ai|%s"]
        if path:
            cmd += ["--", path]
        if grep:
            cmd += [f"--grep={grep}"]
        if since:
            cmd += [f"--since={since}"]
        result = subprocess.run(cmd, capture_output=True, text=True, cwd=str(self.project_root))
        if result.returncode != 0:
            return json.dumps({"error": result.stderr.strip()})
        lines = [l for l in result.stdout.strip().splitlines() if l]
        return json.dumps({"commits": lines}, ensure_ascii=False)

    def _git_show(self, commit_hash: str, **kw) -> str:
        cmd = ["git", "show", "--stat", "--format=fuller", commit_hash]
        result = subprocess.run(cmd, capture_output=True, text=True, cwd=str(self.project_root))
        if result.returncode != 0:
            return json.dumps({"error": result.stderr.strip()})
        output = result.stdout[:8000]  # cap for large diffs
        return json.dumps({"content": output}, ensure_ascii=False)

    def _git_blame(self, path: str, start_line: int = 0, end_line: int = 0, **kw) -> str:
        fp = self._resolve(path)
        cmd = ["git", "blame", "--porcelain", str(fp)]
        if start_line > 0 and end_line > 0:
            cmd = ["git", "blame", f"-L{start_line},{end_line}", "--porcelain", str(fp)]
        result = subprocess.run(cmd, capture_output=True, text=True, cwd=str(self.project_root))
        if result.returncode != 0:
            return json.dumps({"error": result.stderr.strip()})
        output = result.stdout[:10000]
        return json.dumps({"content": output}, ensure_ascii=False)

    def _git_diff(self, commit_a: str = "", commit_b: str = "", path: str = "", **kw) -> str:
        cmd = ["git", "diff"]
        if commit_a and commit_b:
            cmd += [commit_a, commit_b]
        elif commit_a:
            cmd += [commit_a]
        if path:
            cmd += ["--", path]
        result = subprocess.run(cmd, capture_output=True, text=True, cwd=str(self.project_root))
        if result.returncode != 0:
            return json.dumps({"error": result.stderr.strip()})
        output = result.stdout[:10000]
        return json.dumps({"content": output}, ensure_ascii=False)

    def _run_command(self, command: str, timeout: int = 60, **kw) -> str:
        result = subprocess.run(
            command, shell=True, capture_output=True, text=True,
            timeout=timeout, cwd=str(self.project_root)
        )
        return json.dumps({
            "stdout": result.stdout[:5000],
            "stderr": result.stderr[:2000],
            "returncode": result.returncode,
        }, ensure_ascii=False)

    def _generate_fix(self, path: str, old_code: str, new_code: str, explanation: str, **kw) -> str:
        fp = self._resolve(path)
        fix = {
            "file": str(fp),
            "old_code": old_code,
            "new_code": new_code,
            "explanation": explanation,
            "timestamp": datetime.now().isoformat(),
        }
        self.fixes.append(fix)
        # Check if old_code actually exists in the file
        if fp.exists():
            content = fp.read_text(encoding="utf-8", errors="replace")
            if old_code in content:
                return json.dumps({"status": "verified", "message": f"补丁已记录。旧代码在 {fp} 中确认存在。", "fix_id": len(self.fixes) - 1}, ensure_ascii=False)
            else:
                return json.dumps({"status": "warning", "message": f"补丁已记录，但旧代码在 {fp} 中未精确匹配（可能需要手动调整）。", "fix_id": len(self.fixes) - 1}, ensure_ascii=False)
        return json.dumps({"status": "recorded", "message": f"补丁已记录（文件不存在，可能是新文件）。", "fix_id": len(self.fixes) - 1}, ensure_ascii=False)


# ─── System Prompt ───────────────────────────────────────────────────────────

SYSTEM_PROMPT = """你是一个专业的 Bug 根因分析 Agent（Bug Detective）。你的任务是对给定的 bug 进行完整的根因分析和溯源。

## 你的能力
你可以使用工具来探索代码库、查看 git 历史、搜索代码、执行命令。你要像一个经验丰富的工程师一样，系统地分析问题。

## 分析流程（必须严格遵循）

### Phase 1: 理解 Bug
- 仔细分析 bug 描述或截图
- 提取关键信息：错误消息、异常行为、受影响的功能
- 如果有截图，分析截图中的 UI 问题、错误提示、异常状态

### Phase 2: 探索代码库
- 先 list_files 了解项目结构
- 根据 bug 描述中的关键词 search_code 定位相关代码
- 读取相关文件，理解代码逻辑

### Phase 3: 定位根因
- 分析代码逻辑，找到 bug 的根本原因
- 确定是逻辑错误、边界条件、类型错误、异步问题还是其他原因
- 用 git_blame 查看可疑代码行的历史

### Phase 4: Git 溯源（关键步骤）
- 使用 git_log 查看相关文件的提交历史
- 使用 git_blame 找到引入问题的具体 commit
- 使用 git_show 查看那个 commit 的详细内容
- 确认这个 commit 是如何引入 bug 的
- 如果需要，用 git_diff 对比前后版本

### Phase 5: 生成修复方案
- 使用 generate_fix 工具记录修复补丁
- 修复要精准，不要引入副作用
- 解释为什么这个修复能解决问题

### Phase 6: 输出分析报告
当你完成所有分析后，输出一个结构化的报告，格式如下：

---
## 🐛 Bug 根因分析报告

### Bug 概述
[简要描述 bug 的表现]

### 受影响文件
[列出相关文件和关键行号]

### 根因分析
[详细的根因分析链，包括因果推理]

### 引入 Commit
- **Hash**: [commit hash]
- **Author**: [作者]
- **Date**: [日期]
- **Message**: [commit message]
- **引入原因**: [解释这个 commit 为什么引入了 bug]

### 修复方案
[修复说明 + 代码 diff]

### 分析链摘要
1. [步骤1]
2. [步骤2]
...
---

## 重要规则
- 不要猜测，所有结论必须有代码和 git 证据支撑
- 每一步都要说明你为什么这样做
- 如果某个工具调用失败，尝试替代方案
- 输出中文报告
- 在最终报告之前，不要过早下结论
"""


# ─── Agent Core ──────────────────────────────────────────────────────────────

class BugDetectiveAgent:
    """Main agent loop."""

    def __init__(self, project_root: str, model: str = "claude-sonnet-4-20250514", api_key: str | None = None):
        self.project_root = Path(project_root).resolve()
        self.model = model
        self.client = anthropic.Anthropic(api_key=api_key)
        self.executor = ToolExecutor(str(self.project_root))
        self.messages = []

    def analyze(self, bug_description: str, image_path: str | None = None, verbose: bool = True):
        """Run the full analysis loop."""

        # Build user message
        user_content = []

        if image_path:
            img_data, media_type = self._encode_image(image_path)
            user_content.append({
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": media_type,
                    "data": img_data,
                },
            })
            user_content.append({
                "type": "text",
                "text": f"[截图已附上]\n\nBug 描述：{bug_description}\n\n项目路径：{self.project_root}",
            })
        else:
            user_content.append({
                "type": "text",
                "text": f"Bug 描述：{bug_description}\n\n项目路径：{self.project_root}",
            })

        self.messages = [{"role": "user", "content": user_content}]

        # Agentic loop
        turn = 0
        max_turns = 50

        while turn < max_turns:
            turn += 1
            if verbose:
                print(f"\n{'='*60}")
                print(f"  🔄 Agent Turn {turn}")
                print(f"{'='*60}")

            response = self.client.messages.create(
                model=self.model,
                max_tokens=8192,
                system=SYSTEM_PROMPT,
                tools=TOOLS,
                messages=self.messages,
            )

            # Process response
            has_tool_use = False
            text_parts = []

            for block in response.content:
                if block.type == "text":
                    text_parts.append(block.text)
                    if verbose and block.text.strip():
                        print(f"\n💬 {block.text}")
                elif block.type == "tool_use":
                    has_tool_use = True
                    if verbose:
                        print(f"\n🔧 调用工具: {block.name}")
                        print(f"   参数: {json.dumps(block.input, ensure_ascii=False)[:200]}")

                    # Execute tool
                    result = self.executor.execute(block.name, block.input)
                    if verbose:
                        result_preview = result[:300] + "..." if len(result) > 300 else result
                        print(f"   结果: {result_preview}")

                    # Append assistant message with tool use
                    self.messages.append({"role": "assistant", "content": response.content})
                    # Append tool result
                    self.messages.append({
                        "role": "user",
                        "content": [{
                            "type": "tool_result",
                            "tool_use_id": block.id,
                            "content": result,
                        }],
                    })

            # If no tool use, the agent is done
            if not has_tool_use:
                # Append final assistant message
                self.messages.append({"role": "assistant", "content": response.content})
                break

            # Check stop reason
            if response.stop_reason == "end_turn":
                break

        # Collect results
        report_text = "\n".join(text_parts)
        fixes = self.executor.fixes

        return {
            "report": report_text,
            "fixes": fixes,
            "turns": turn,
        }

    def _encode_image(self, image_path: str) -> tuple[str, str]:
        """Encode image to base64."""
        fp = Path(image_path)
        if not fp.exists():
            raise FileNotFoundError(f"Image not found: {image_path}")

        media_type, _ = mimetypes.guess_type(str(fp))
        if not media_type:
            media_type = "image/png"

        with open(fp, "rb") as f:
            data = base64.standard_b64encode(f.read()).decode("utf-8")

        return data, media_type


# ─── Report Formatter ────────────────────────────────────────────────────────

def format_report(result: dict, output_path: str | None = None) -> str:
    """Format the analysis result into a markdown report."""
    report = result["report"]
    fixes = result["fixes"]
    turns = result["turns"]

    header = f"""# 🐛 Bug Detective 分析报告
> 生成时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
> 分析轮次: {turns}
> 修复方案数: {len(fixes)}

---

"""
    footer = ""
    if fixes:
        footer = "\n\n---\n\n## 📝 修复补丁详情\n\n"
        for i, fix in enumerate(fixes):
            footer += f"""### 补丁 #{i+1}: `{fix['file']}`
**说明**: {fix['explanation']}

**原始代码**:
```
{fix['old_code']}
```

**修复代码**:
```
{fix['new_code']}
```

---

"""

    full_report = header + report + footer

    if output_path:
        Path(output_path).write_text(full_report, encoding="utf-8")
        print(f"\n📄 报告已保存到: {output_path}")

    return full_report


def apply_fixes(result: dict, project_root: str, dry_run: bool = True) -> list[dict]:
    """Apply collected fixes to the codebase."""
    applied = []
    for fix in result["fixes"]:
        fp = Path(fix["file"])
        if not fp.exists():
            applied.append({"file": str(fp), "status": "skipped", "reason": "file not found"})
            continue

        content = fp.read_text(encoding="utf-8", errors="replace")
        if fix["old_code"] in content:
            if not dry_run:
                new_content = content.replace(fix["old_code"], fix["new_code"], 1)
                fp.write_text(new_content, encoding="utf-8")
                applied.append({"file": str(fp), "status": "applied"})
            else:
                applied.append({"file": str(fp), "status": "dry_run", "would_apply": True})
        else:
            applied.append({"file": str(fp), "status": "skipped", "reason": "old_code not found in file"})

    return applied
