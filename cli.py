#!/usr/bin/env python3
"""
Bug Detective CLI — 智能 Bug 根因分析与溯源工具

用法:
    # 文本描述 bug
    python cli.py --project /path/to/project --bug "用户登录后页面白屏，控制台报 TypeError: Cannot read property 'map' of undefined"

    # 带截图
    python cli.py --project /path/to/project --bug "页面样式错乱" --image screenshot.png

    # 交互模式
    python cli.py --project /path/to/project

    # 直接应用修复
    python cli.py --project /path/to/project --bug "..." --apply

    # 指定模型
    python cli.py --project /path/to/project --bug "..." --model claude-opus-4-20250514
"""

import argparse
import sys
import os
from pathlib import Path

from agent import BugDetectiveAgent, format_report, apply_fixes


BANNER = r"""
  ____                   ____  _       _   _
 | __ ) _   _  ___  ___ |  _ \(_) __ _| |_(_) ___  _ __
 |  _ \| | | |/ _ \/ __|| | | | |/ _` | __| |/ _ \| '_ \
 | |_) | |_| |  __/\__ \| |_| | | (_| | |_| | (_) | | | |
 |____/ \__, |\___||___/|____/|_|\__,_|\__|_|\___/|_| |_|
        |___/
  🔍 智能 Bug 根因分析与溯源 Agent
"""


def main():
    parser = argparse.ArgumentParser(
        description="Bug Detective — 智能 Bug 根因分析与溯源 Agent",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  # 文本描述
  python cli.py --project ./myapp --bug "登录页面报 500 错误"

  # 带截图分析
  python cli.py --project ./myapp --bug "页面布局错乱" --image bug.png

  # 交互模式（逐步输入 bug 信息）
  python cli.py --project ./myapp

  # 分析并自动应用修复
  python cli.py --project ./myapp --bug "数组越界" --apply

  # 静默模式（只输出报告）
  python cli.py --project ./myapp --bug "..." --quiet
        """,
    )

    parser.add_argument("--project", "-p", required=True, help="项目根目录路径")
    parser.add_argument("--bug", "-b", help="Bug 描述文本")
    parser.add_argument("--image", "-i", help="Bug 截图路径（PNG/JPG）")
    parser.add_argument("--model", "-m", default="claude-sonnet-4-20250514", help="使用的 Claude 模型 (默认: claude-sonnet-4-20250514)")
    parser.add_argument("--output", "-o", help="报告输出路径 (默认: 输出到终端)")
    parser.add_argument("--apply", action="store_true", help="分析完成后自动应用修复补丁")
    parser.add_argument("--dry-run", action="store_true", help="预览修复但不实际应用")
    parser.add_argument("--quiet", "-q", action="store_true", help="静默模式，只输出最终报告")
    parser.add_argument("--api-key", help="Anthropic API Key (也可通过 ANTHROPIC_API_KEY 环境变量设置)")

    args = parser.parse_args()

    # Validate project path
    project_path = Path(args.project).resolve()
    if not project_path.is_dir():
        print(f"❌ 错误: 项目路径不存在: {project_path}")
        sys.exit(1)

    # Check API key
    api_key = args.api_key or os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        print("❌ 错误: 未设置 API Key。请通过 --api-key 参数或 ANTHROPIC_API_KEY 环境变量设置。")
        sys.exit(1)

    print(BANNER)
    print(f"📂 项目: {project_path}")
    print(f"🤖 模型: {args.model}")
    print()

    # Get bug description
    bug_description = args.bug
    if not bug_description:
        print("请描述你遇到的 bug（输入完成后按 Enter，或输入空行结束多行输入）:")
        lines = []
        try:
            while True:
                line = input("> ")
                if line == "" and lines:
                    break
                lines.append(line)
        except EOFError:
            pass
        bug_description = "\n".join(lines)

    if not bug_description.strip():
        print("❌ 错误: 未提供 bug 描述。")
        sys.exit(1)

    if args.image:
        print(f"📸 截图: {args.image}")

    print(f"🐛 Bug: {bug_description[:100]}{'...' if len(bug_description) > 100 else ''}")
    print()

    # Initialize agent
    agent = BugDetectiveAgent(
        project_root=str(project_path),
        model=args.model,
        api_key=api_key,
    )

    # Run analysis
    print("🚀 开始分析...\n")
    result = agent.analyze(
        bug_description=bug_description,
        image_path=args.image,
        verbose=not args.quiet,
    )

    # Format and output report
    report = format_report(result, output_path=args.output)

    if not args.output:
        print("\n" + "=" * 60)
        print(report)

    # Apply fixes
    if result["fixes"]:
        if args.apply:
            print("\n🔧 应用修复补丁...")
            applied = apply_fixes(result, str(project_path), dry_run=False)
            for a in applied:
                status_icon = "✅" if a["status"] == "applied" else "⏭️"
                print(f"  {status_icon} {a['file']}: {a['status']}")
        elif args.dry_run:
            print("\n🔍 预览修复补丁（dry-run）...")
            applied = apply_fixes(result, str(project_path), dry_run=True)
            for a in applied:
                print(f"  📋 {a['file']}: {'可以应用' if a.get('would_apply') else a.get('reason', a['status'])}")
        else:
            print(f"\n💡 共发现 {len(result['fixes'])} 个修复补丁。使用 --apply 自动应用，或 --dry-run 预览。")

    print("\n✅ 分析完成。")


if __name__ == "__main__":
    main()
