# YouTube Catchup

A Claude Code skill that fetches YouTube video transcripts via `yt-dlp` and produces structured Markdown notes using Claude AI analysis.

## What it does

Give it a YouTube URL (or several), and it generates clean, searchable Markdown notes with YAML frontmatter — ready for Obsidian or any note-taking tool.

## Analysis modes

| Mode | Best for | Output |
|------|----------|--------|
| `comprehensive` | General catch-up / learning | Topics, key points, quotes, entities, takeaways |
| `executive` | Quick briefings / decisions | Summary, strategic implications, key data, follow-ups |
| `technical` | Tech deep dives / tutorials | Concepts, tools, architecture, prerequisites |
| `competitive` | Market / company intelligence | Companies, trends, products, deals, watch list |

## Prerequisites

```bash
pip install yt-dlp anthropic
export ANTHROPIC_API_KEY='sk-ant-...'
```

## Usage

```bash
# Single video — auto-detect best mode
python scripts/yt_catchup.py "https://youtube.com/watch?v=xxx"

# Choose mode
python scripts/yt_catchup.py "https://youtube.com/watch?v=xxx" --mode executive

# Specify subtitle language and output language
python scripts/yt_catchup.py "https://youtube.com/watch?v=xxx" --lang en --output-lang zh

# Custom extraction instruction
python scripts/yt_catchup.py "https://youtube.com/watch?v=xxx" \
  --instruct "只提取关于Agentic AI的部分"

# Transcript only (no AI analysis)
python scripts/yt_catchup.py "https://youtube.com/watch?v=xxx" --transcript-only

# Save output to a specific directory
python scripts/yt_catchup.py "https://youtube.com/watch?v=xxx" --output ./yt-notes/ --json
```

## Output files

Each video produces (in `./yt-notes/` by default):

- `{title}_transcript.txt` — timestamped raw transcript
- `{title}_{mode}.md` — structured Markdown with YAML frontmatter
- `{title}_{mode}.json` — raw JSON from Claude (with `--json` flag)

## As a Claude Code skill

This repo is designed to be dropped into `~/.claude/skills/youtube-catchup/`. Once installed, Claude Code will automatically invoke it whenever you paste a YouTube URL or ask about video content.

See [`SKILL.md`](SKILL.md) for the full Claude skill definition.

## Batch processing

```bash
for url in URL1 URL2 URL3; do
  python scripts/yt_catchup.py "$url" --mode executive --output ./yt-notes/ --json
done
```
