---
name: youtube-catchup
description: >
  Fetch YouTube video transcripts and produce structured Markdown notes using AI analysis.
  Use this skill whenever the user wants to: analyze a YouTube video, extract key points or summaries
  from a video, get notes from a YouTube link, catch up on a video they haven't watched, pull insights
  from a YouTube channel's recent uploads, batch-analyze multiple video URLs, or anything involving
  "YouTube" + understanding/summarizing/extracting content. Also trigger when the user pastes a
  youtube.com or youtu.be link and asks what it's about, or says things like "what did this video
  talk about", "summarize this video", "video notes", "video分析", "この動画をまとめて",
  "帮我看看这个视频讲了什么". Even if the user doesn't explicitly say "YouTube", if they paste a
  YouTube URL and ask a question about it, use this skill.
---

# YouTube Catchup

Analyze YouTube videos by fetching their transcripts and producing structured Markdown notes.

## Prerequisites

The script at `scripts/yt_catchup.py` handles all transcript fetching and AI analysis.
Before first use, ensure dependencies are installed:

```bash
pip install yt-dlp anthropic
```

The user must have `ANTHROPIC_API_KEY` set in their environment. If it's missing, remind them:
```bash
export ANTHROPIC_API_KEY='sk-ant-...'
```

## Core Workflow

For every YouTube analysis request, follow these steps:

1. **Identify the task type** from the user's message (see Task Types below)
2. **Run the script** with appropriate flags
3. **Read the generated Markdown file** and present a brief summary to the user
4. **Tell the user where the file is saved**

## Task Types

### Single Video Analysis

The user gives one YouTube URL and wants it analyzed.

Determine the best analysis mode from context:
- If the user asks about strategy, business implications, market trends → `executive`
- If the user asks about technical details, architecture, how something works → `technical`
- If the user asks about companies, competition, products, M&A → `competitive`
- If unclear or the user wants general notes → `comprehensive`

```bash
python <skill_path>/scripts/yt_catchup.py "VIDEO_URL" \
  --mode MODE \
  --output ./yt-notes/ \
  --json
```

Add `--output-lang zh` or `--output-lang ja` or `--output-lang en` if the user indicates a language preference (detect from conversation language if not explicit).

Add `--instruct "CUSTOM"` if the user gave specific extraction instructions like "只看AI Agent相关的部分" or "focus on the robotics market data".

### Batch Analysis (Multiple URLs)

The user provides several URLs. Run the script once per URL in sequence.
Save all outputs to the same directory so they're organized together.

```bash
for url in URL1 URL2 URL3; do
  python <skill_path>/scripts/yt_catchup.py "$url" --mode MODE --output ./yt-notes/ --json
done
```

After all complete, list the generated files and offer a cross-video summary if relevant.

### Channel Recent Videos

The user wants to analyze recent videos from a specific YouTube channel.

Step 1 — Use yt-dlp to list the channel's recent videos:
```bash
yt-dlp --flat-playlist --playlist-end N --print "%(id)s %(title)s" "CHANNEL_URL"
```

Step 2 — Show the user the list and confirm which ones to analyze (or all).

Step 3 — Run the script on each confirmed video.

Step 4 — Optionally produce a summary-of-summaries across all analyzed videos.

### Transcript Only

If the user just wants the raw transcript without AI analysis:
```bash
python <skill_path>/scripts/yt_catchup.py "VIDEO_URL" --transcript-only --output ./yt-notes/
```

## Analysis Modes

| Mode | Best For | Extracts |
|------|----------|----------|
| `comprehensive` | General catch-up, learning | Topics, key points, quotes, entities, takeaways, tags |
| `executive` | Quick decisions, briefings | Summary, strategic implications, data points, follow-ups |
| `technical` | Tech deep dives, tutorials | Concepts, tools, architecture, prerequisites |
| `competitive` | Company/market intelligence | Companies, market trends, products, deals, watch list |

## Output

All files go to `./yt-notes/` by default (create if needed). Each video produces:
- `{title}_transcript.txt` — Raw timestamped transcript
- `{title}_{mode}.md` — Structured Markdown with YAML frontmatter
- `{title}_{mode}.json` — Raw analysis data (when `--json` is passed)

The Markdown files include YAML frontmatter with video metadata (title, URL, channel, duration, language, timestamp) making them searchable and organizable in Obsidian or similar tools.

## Language Handling

- Detect the user's conversation language and match output language accordingly
- If the video is in language A but the user speaks language B, add `--output-lang B`
- The transcript language is auto-detected; use `--lang CODE` only if the wrong subtitle track is selected

## Presenting Results

After the script completes:
1. Read the generated `.md` file
2. Present a **concise 3-5 line summary** to the user — don't dump the entire file
3. Mention the file path so they know where to find the full notes
4. Ask if they want to dive deeper into any specific section

Example response style:
> This video covers three main areas: [topic1], [topic2], and [topic3].
> The key takeaway is [X]. Full notes saved to `./yt-notes/VideoTitle_comprehensive.md`.
> Want me to dig into any particular section?

## Error Handling

- If `yt-dlp` is not installed → tell user to run `pip install yt-dlp`
- If `ANTHROPIC_API_KEY` is missing → show the export command
- If video has no subtitles → inform user, suggest trying `--lang` with a different code
- If transcript is extremely long (>120k chars) → the script auto-truncates, but mention it
