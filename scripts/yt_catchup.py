#!/usr/bin/env python3
"""
YouTube Catchup — 长视频结构化笔记生成器
==========================================
用 yt-dlp 抓取字幕，Claude API 分析内容，输出 Markdown 存档。

使用方法:
    python yt_catchup.py <YouTube URL> [选项]

示例:
    python yt_catchup.py "https://youtube.com/watch?v=xxx"
    python yt_catchup.py "https://youtube.com/watch?v=xxx" --mode executive --lang zh
    python yt_catchup.py "https://youtube.com/watch?v=xxx" --instruct "只提取关于Agentic AI的部分"
    python yt_catchup.py "https://youtube.com/watch?v=xxx" --mode technical --output ./notes/
"""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

try:
    import anthropic
except ImportError:
    print("❌ 请安装 anthropic: pip install anthropic")
    sys.exit(1)


# ═══════════════════════════════════════════════════════════════
#  分析模式定义
# ═══════════════════════════════════════════════════════════════

MODES = {
    "comprehensive": {
        "name": "全面笔记",
        "desc": "主题 + 要点 + 引用 + 实体 + 行动项",
        "prompt": """You are an expert content analyst. Analyze this YouTube video transcript and produce structured notes.

Respond ONLY in valid JSON (no markdown fences, no preamble). Use this exact schema:
{
  "title": "Video title/topic (inferred from content)",
  "language": "detected language of transcript",
  "summary": "2-3 sentence executive summary",
  "main_topics": ["topic1", "topic2"],
  "key_points": [
    {"point": "...", "detail": "...", "timestamp": "MM:SS if available"}
  ],
  "notable_quotes": ["quote1", "quote2"],
  "entities_mentioned": ["person/company/product mentioned"],
  "action_items_or_takeaways": ["takeaway1", "takeaway2"],
  "tags": ["tag1", "tag2"]
}"""
    },

    "executive": {
        "name": "高管摘要",
        "desc": "适合快速决策的精炼摘要",
        "prompt": """You are a senior strategy consultant. Distill this video transcript into an executive briefing.

Respond ONLY in valid JSON (no markdown fences, no preamble). Use this exact schema:
{
  "title": "Inferred title",
  "executive_summary": "3-4 sentences capturing the core message",
  "strategic_implications": ["implication1", "implication2"],
  "key_data_points": ["numbers, stats, or concrete claims"],
  "stakeholders_mentioned": ["people/orgs relevant"],
  "recommended_follow_up": ["what to research or do next"],
  "confidence_level": "high/medium/low"
}"""
    },

    "technical": {
        "name": "技术深潜",
        "desc": "技术概念、架构、方法论提取",
        "prompt": """You are a technical analyst. Extract all technical content from this transcript.

Respond ONLY in valid JSON (no markdown fences, no preamble). Use this exact schema:
{
  "title": "Inferred title",
  "technical_summary": "What is being discussed technically",
  "concepts_explained": [{"concept": "...", "explanation": "..."}],
  "tools_and_technologies": ["tool1", "tech2"],
  "architecture_or_methodology": "system design or methodology described",
  "code_or_implementations": ["implementation details mentioned"],
  "prerequisites": ["knowledge needed to understand this"],
  "further_reading": ["topics to explore deeper"]
}"""
    },

    "competitive": {
        "name": "竞争情报",
        "desc": "公司、产品、市场动态提取",
        "prompt": """You are a competitive intelligence analyst at a top consulting firm. Extract all competitive intelligence from this transcript.

Respond ONLY in valid JSON (no markdown fences, no preamble). Use this exact schema:
{
  "title": "Inferred title",
  "intelligence_summary": "2-3 sentence overview of competitive landscape discussed",
  "companies_analyzed": [
    {"name": "...", "key_moves": "...", "strengths": "...", "weaknesses": "..."}
  ],
  "market_trends": ["trend1", "trend2"],
  "products_or_launches": ["product/feature mentioned"],
  "partnerships_and_deals": ["any alliances, M&A, investments mentioned"],
  "data_points": ["concrete numbers, market sizes, growth rates"],
  "strategic_takeaways": ["what this means for the industry"],
  "watch_list": ["things to monitor going forward"]
}"""
    }
}


# ═══════════════════════════════════════════════════════════════
#  字幕抓取 (yt-dlp)
# ═══════════════════════════════════════════════════════════════

def check_ytdlp():
    """检查 yt-dlp 是否可用"""
    try:
        subprocess.run(["yt-dlp", "--version"], capture_output=True, check=True)
        return True
    except (FileNotFoundError, subprocess.CalledProcessError):
        return False


def fetch_video_info(url: str) -> dict:
    """获取视频元信息"""
    cmd = [
        "yt-dlp",
        "--dump-json",
        "--no-download",
        "--no-playlist",
        url
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"yt-dlp 获取视频信息失败:\n{result.stderr}")
    return json.loads(result.stdout)


def fetch_transcript(url: str, lang: str = None) -> dict:
    """用 yt-dlp 下载字幕并解析"""

    print("📡 正在获取视频信息...")
    info = fetch_video_info(url)
    video_title = info.get("title", "Unknown")
    video_id = info.get("id", "unknown")
    duration = info.get("duration", 0)
    channel = info.get("channel", info.get("uploader", "Unknown"))
    upload_date = info.get("upload_date", "")

    # 列出可用字幕
    subs = info.get("subtitles", {})
    auto_subs = info.get("automatic_captions", {})

    available_manual = list(subs.keys())
    available_auto = list(auto_subs.keys())

    print(f"🎬 {video_title}")
    print(f"   频道: {channel} | 时长: {duration // 60}m{duration % 60}s")
    if available_manual:
        print(f"   手动字幕: {', '.join(available_manual)}")
    if available_auto:
        print(f"   自动字幕: {', '.join(available_auto[:10])}{'...' if len(available_auto) > 10 else ''}")

    # 决定用哪个字幕轨道
    sub_lang = None
    is_auto = False

    if lang:
        # 用户指定了语言
        if lang in subs:
            sub_lang = lang
        elif lang in auto_subs:
            sub_lang = lang
            is_auto = True
        else:
            print(f"⚠️  找不到 '{lang}' 字幕，尝试自动选择...")

    if not sub_lang:
        # 优先手动字幕
        for preferred in ["en", "ja", "zh", "zh-Hans", "zh-Hant", "ko"]:
            if preferred in subs:
                sub_lang = preferred
                break
        if not sub_lang and available_manual:
            sub_lang = available_manual[0]
        if not sub_lang:
            # fallback 到自动字幕
            for preferred in ["en", "ja", "zh", "zh-Hans", "ko"]:
                if preferred in auto_subs:
                    sub_lang = preferred
                    is_auto = True
                    break
            if not sub_lang and available_auto:
                sub_lang = available_auto[0]
                is_auto = True

    if not sub_lang:
        raise RuntimeError("❌ 该视频没有任何可用字幕")

    print(f"📝 使用字幕: {sub_lang} ({'自动生成' if is_auto else '手动'})")

    # 下载字幕文件
    with tempfile.TemporaryDirectory() as tmpdir:
        sub_opt = "--write-auto-sub" if is_auto else "--write-sub"
        out_template = os.path.join(tmpdir, "sub")

        cmd = [
            "yt-dlp",
            sub_opt,
            "--sub-lang", sub_lang,
            "--sub-format", "json3",
            "--skip-download",
            "--no-playlist",
            "-o", out_template,
            url
        ]
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            # fallback: try vtt
            cmd[cmd.index("json3")] = "vtt"
            result = subprocess.run(cmd, capture_output=True, text=True)

        # 找到下载的字幕文件
        sub_files = list(Path(tmpdir).glob("sub.*"))
        if not sub_files:
            raise RuntimeError("❌ 字幕下载失败，请确认视频有可用字幕")

        sub_file = sub_files[0]
        transcript_text = parse_subtitle_file(sub_file)

    return {
        "text": transcript_text,
        "language": sub_lang,
        "is_auto": is_auto,
        "video_title": video_title,
        "video_id": video_id,
        "channel": channel,
        "duration": duration,
        "upload_date": upload_date,
        "url": url
    }


def parse_subtitle_file(filepath: Path) -> str:
    """解析字幕文件 (json3 或 vtt)"""
    content = filepath.read_text(encoding="utf-8")

    if filepath.suffix == ".json3":
        data = json.loads(content)
        lines = []
        for event in data.get("events", []):
            segs = event.get("segs", [])
            if not segs:
                continue
            text = "".join(s.get("utf8", "") for s in segs).strip()
            if not text or text == "\n":
                continue
            ts = event.get("tStartMs", 0) // 1000
            mm, ss = divmod(ts, 60)
            lines.append(f"[{mm:02d}:{ss:02d}] {text}")
        return "\n".join(lines)

    else:
        # VTT / SRT fallback
        # Remove headers and timestamps, keep text
        lines = []
        for line in content.split("\n"):
            line = line.strip()
            if not line:
                continue
            if line.startswith("WEBVTT") or line.startswith("Kind:") or line.startswith("Language:"):
                continue
            if re.match(r"^\d{2}:\d{2}", line) or re.match(r"^\d+$", line):
                continue
            # Remove VTT tags
            clean = re.sub(r"<[^>]+>", "", line)
            if clean:
                lines.append(clean)
        # Deduplicate consecutive identical lines (common in auto-subs)
        deduped = []
        for line in lines:
            if not deduped or line != deduped[-1]:
                deduped.append(line)
        return "\n".join(deduped)


# ═══════════════════════════════════════════════════════════════
#  Claude API 分析
# ═══════════════════════════════════════════════════════════════

def analyze_transcript(transcript_text: str, mode: str, custom_instruction: str = None, output_lang: str = None) -> dict:
    """调用 Claude API 分析字幕内容"""

    mode_config = MODES[mode]
    system_prompt = mode_config["prompt"]

    if output_lang:
        lang_map = {"zh": "Chinese (Simplified)", "en": "English", "ja": "Japanese", "ko": "Korean"}
        lang_name = lang_map.get(output_lang, output_lang)
        system_prompt += f"\n\nIMPORTANT: Respond with all text content in {lang_name}."

    if custom_instruction:
        system_prompt += f"\n\nAdditional user instruction: {custom_instruction}"

    # 字幕可能很长，截断到合理长度
    max_chars = 120000  # ~30k tokens
    if len(transcript_text) > max_chars:
        print(f"⚠️  字幕过长 ({len(transcript_text):,} chars)，截断到 {max_chars:,}")
        transcript_text = transcript_text[:max_chars] + "\n\n[... transcript truncated due to length ...]"

    client = anthropic.Anthropic()

    print(f"🤖 Claude 正在分析 ({mode_config['name']})...")

    message = client.messages.create(
        model="claude-sonnet-4-20250514",
        max_tokens=4096,
        system=system_prompt,
        messages=[
            {"role": "user", "content": f"Here is the video transcript:\n\n{transcript_text}"}
        ]
    )

    response_text = "".join(block.text for block in message.content if block.type == "text")
    # Clean markdown fences if present
    clean = re.sub(r"^```json\s*", "", response_text.strip())
    clean = re.sub(r"\s*```$", "", clean)

    try:
        return json.loads(clean)
    except json.JSONDecodeError:
        print("⚠️  JSON 解析失败，返回原始文本")
        return {"raw_response": response_text}


# ═══════════════════════════════════════════════════════════════
#  Markdown 输出
# ═══════════════════════════════════════════════════════════════

def build_markdown(result: dict, mode: str, meta: dict) -> str:
    """将分析结果转换为 Markdown"""

    lines = []

    # Frontmatter
    lines.append("---")
    lines.append(f"video_title: \"{meta.get('video_title', '')}\"")
    lines.append(f"video_url: \"{meta.get('url', '')}\"")
    lines.append(f"channel: \"{meta.get('channel', '')}\"")
    lines.append(f"duration: {meta.get('duration', 0)}s")
    lines.append(f"subtitle_lang: {meta.get('language', '')}")
    lines.append(f"analysis_mode: {mode}")
    lines.append(f"generated_at: \"{datetime.now().isoformat()}\"")
    lines.append("---\n")

    if "raw_response" in result:
        lines.append("# Analysis Result\n")
        lines.append(result["raw_response"])
        return "\n".join(lines)

    # ─── Comprehensive ───
    if mode == "comprehensive":
        lines.append(f"# {result.get('title', meta.get('video_title', 'Video Notes'))}\n")
        if result.get("summary"):
            lines.append(f"> {result['summary']}\n")
        if result.get("main_topics"):
            lines.append("## Main Topics\n")
            for t in result["main_topics"]:
                lines.append(f"- {t}")
            lines.append("")
        if result.get("key_points"):
            lines.append("## Key Points\n")
            for kp in result["key_points"]:
                ts = f" `{kp['timestamp']}`" if kp.get("timestamp") else ""
                lines.append(f"### {kp['point']}{ts}\n")
                lines.append(f"{kp.get('detail', '')}\n")
        if result.get("notable_quotes"):
            lines.append("## Notable Quotes\n")
            for q in result["notable_quotes"]:
                lines.append(f"> \"{q}\"\n")
        if result.get("entities_mentioned"):
            lines.append("## Entities Mentioned\n")
            for e in result["entities_mentioned"]:
                lines.append(f"- {e}")
            lines.append("")
        if result.get("action_items_or_takeaways"):
            lines.append("## Takeaways\n")
            for t in result["action_items_or_takeaways"]:
                lines.append(f"- [ ] {t}")
            lines.append("")
        if result.get("tags"):
            lines.append(f"---\n\nTags: {' '.join('#' + t for t in result['tags'])}\n")

    # ─── Executive ───
    elif mode == "executive":
        lines.append(f"# Executive Briefing: {result.get('title', 'Video')}\n")
        if result.get("executive_summary"):
            lines.append(f"## Summary\n\n{result['executive_summary']}\n")
        if result.get("strategic_implications"):
            lines.append("## Strategic Implications\n")
            for s in result["strategic_implications"]:
                lines.append(f"- {s}")
            lines.append("")
        if result.get("key_data_points"):
            lines.append("## Key Data Points\n")
            for d in result["key_data_points"]:
                lines.append(f"- 📊 {d}")
            lines.append("")
        if result.get("stakeholders_mentioned"):
            lines.append("## Stakeholders\n")
            for s in result["stakeholders_mentioned"]:
                lines.append(f"- {s}")
            lines.append("")
        if result.get("recommended_follow_up"):
            lines.append("## Recommended Follow-Up\n")
            for r in result["recommended_follow_up"]:
                lines.append(f"- [ ] {r}")
            lines.append("")
        if result.get("confidence_level"):
            lines.append(f"\n**Content Confidence:** {result['confidence_level']}\n")

    # ─── Technical ───
    elif mode == "technical":
        lines.append(f"# Technical Deep Dive: {result.get('title', 'Video')}\n")
        if result.get("technical_summary"):
            lines.append(f"## Overview\n\n{result['technical_summary']}\n")
        if result.get("concepts_explained"):
            lines.append("## Concepts\n")
            for c in result["concepts_explained"]:
                lines.append(f"### {c['concept']}\n\n{c.get('explanation', '')}\n")
        if result.get("tools_and_technologies"):
            lines.append("## Tools & Technologies\n")
            for t in result["tools_and_technologies"]:
                lines.append(f"- `{t}`")
            lines.append("")
        if result.get("architecture_or_methodology"):
            lines.append(f"## Architecture / Methodology\n\n{result['architecture_or_methodology']}\n")
        if result.get("code_or_implementations"):
            lines.append("## Implementation Details\n")
            for c in result["code_or_implementations"]:
                lines.append(f"- {c}")
            lines.append("")
        if result.get("prerequisites"):
            lines.append("## Prerequisites\n")
            for p in result["prerequisites"]:
                lines.append(f"- {p}")
            lines.append("")
        if result.get("further_reading"):
            lines.append("## Further Reading\n")
            for f in result["further_reading"]:
                lines.append(f"- {f}")
            lines.append("")

    # ─── Competitive ───
    elif mode == "competitive":
        lines.append(f"# Competitive Intelligence: {result.get('title', 'Video')}\n")
        if result.get("intelligence_summary"):
            lines.append(f"> {result['intelligence_summary']}\n")
        if result.get("companies_analyzed"):
            lines.append("## Companies Analyzed\n")
            for c in result["companies_analyzed"]:
                lines.append(f"### {c.get('name', 'Unknown')}\n")
                if c.get("key_moves"):
                    lines.append(f"**Key Moves:** {c['key_moves']}\n")
                if c.get("strengths"):
                    lines.append(f"**Strengths:** {c['strengths']}\n")
                if c.get("weaknesses"):
                    lines.append(f"**Weaknesses:** {c['weaknesses']}\n")
        if result.get("market_trends"):
            lines.append("## Market Trends\n")
            for t in result["market_trends"]:
                lines.append(f"- 📈 {t}")
            lines.append("")
        if result.get("products_or_launches"):
            lines.append("## Products & Launches\n")
            for p in result["products_or_launches"]:
                lines.append(f"- {p}")
            lines.append("")
        if result.get("partnerships_and_deals"):
            lines.append("## Partnerships & Deals\n")
            for p in result["partnerships_and_deals"]:
                lines.append(f"- {p}")
            lines.append("")
        if result.get("data_points"):
            lines.append("## Data Points\n")
            for d in result["data_points"]:
                lines.append(f"- 📊 {d}")
            lines.append("")
        if result.get("strategic_takeaways"):
            lines.append("## Strategic Takeaways\n")
            for s in result["strategic_takeaways"]:
                lines.append(f"- {s}")
            lines.append("")
        if result.get("watch_list"):
            lines.append("## Watch List\n")
            for w in result["watch_list"]:
                lines.append(f"- 👁️ {w}")
            lines.append("")

    return "\n".join(lines)


# ═══════════════════════════════════════════════════════════════
#  CLI
# ═══════════════════════════════════════════════════════════════

def main():
    parser = argparse.ArgumentParser(
        description="YouTube Catchup — 长视频结构化笔记生成器",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  %(prog)s "https://youtube.com/watch?v=xxx"
  %(prog)s "https://youtube.com/watch?v=xxx" --mode executive
  %(prog)s "https://youtube.com/watch?v=xxx" --mode competitive --lang zh
  %(prog)s "https://youtube.com/watch?v=xxx" --instruct "只提取Physical AI相关内容"
  %(prog)s "https://youtube.com/watch?v=xxx" --mode technical --output ./notes/
        """
    )
    parser.add_argument("url", help="YouTube 视频 URL")
    parser.add_argument(
        "--mode", "-m",
        choices=list(MODES.keys()),
        default="comprehensive",
        help="分析模式 (default: comprehensive)"
    )
    parser.add_argument(
        "--lang", "-l",
        help="指定字幕语言代码 (如 en, ja, zh)"
    )
    parser.add_argument(
        "--output-lang",
        help="输出语言 (zh/en/ja/ko)，默认跟随视频语言"
    )
    parser.add_argument(
        "--instruct", "-i",
        help="自定义分析指令，如 '只提取关于AI Agent的部分'"
    )
    parser.add_argument(
        "--output", "-o",
        default=".",
        help="输出目录 (default: 当前目录)"
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="同时输出原始 JSON 结果"
    )
    parser.add_argument(
        "--transcript-only",
        action="store_true",
        help="仅下载字幕，不分析"
    )
    parser.add_argument(
        "--list-modes",
        action="store_true",
        help="列出所有可用分析模式"
    )

    args = parser.parse_args()

    # 列出模式
    if args.list_modes:
        print("\n📋 可用分析模式:\n")
        for key, val in MODES.items():
            print(f"  {key:<16} {val['name']}  — {val['desc']}")
        print()
        return

    # 检查依赖
    if not check_ytdlp():
        print("❌ 需要安装 yt-dlp: pip install yt-dlp")
        sys.exit(1)

    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key and not args.transcript_only:
        print("❌ 请设置环境变量 ANTHROPIC_API_KEY")
        print("   export ANTHROPIC_API_KEY='sk-ant-...'")
        sys.exit(1)

    # 创建输出目录
    output_dir = Path(args.output)
    output_dir.mkdir(parents=True, exist_ok=True)

    print("\n" + "=" * 56)
    print("  ▶  YouTube Catchup")
    print("=" * 56 + "\n")

    # Step 1: 获取字幕
    try:
        transcript_data = fetch_transcript(args.url, lang=args.lang)
    except RuntimeError as e:
        print(f"\n{e}")
        sys.exit(1)

    # 保存原始字幕
    safe_title = re.sub(r'[\\/*?:"<>|]', '_', transcript_data["video_title"])[:80]
    transcript_path = output_dir / f"{safe_title}_transcript.txt"
    transcript_path.write_text(transcript_data["text"], encoding="utf-8")
    print(f"💾 字幕已保存: {transcript_path}")

    if args.transcript_only:
        print("\n✅ 完成（仅字幕模式）")
        return

    # Step 2: 分析
    try:
        result = analyze_transcript(
            transcript_data["text"],
            mode=args.mode,
            custom_instruction=args.instruct,
            output_lang=args.output_lang
        )
    except Exception as e:
        print(f"\n❌ 分析失败: {e}")
        sys.exit(1)

    # Step 3: 输出
    meta = {
        "video_title": transcript_data["video_title"],
        "url": args.url,
        "channel": transcript_data["channel"],
        "duration": transcript_data["duration"],
        "language": transcript_data["language"],
    }

    markdown = build_markdown(result, args.mode, meta)
    md_path = output_dir / f"{safe_title}_{args.mode}.md"
    md_path.write_text(markdown, encoding="utf-8")
    print(f"📄 Markdown 已保存: {md_path}")

    if args.json:
        json_path = output_dir / f"{safe_title}_{args.mode}.json"
        json_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"📦 JSON 已保存: {json_path}")

    print(f"\n✅ 完成！分析模式: {MODES[args.mode]['name']}")
    print(f"   共 {len(transcript_data['text']):,} 字符的字幕已分析\n")


if __name__ == "__main__":
    main()
