"""Generate a visual Word document explaining Iris's thought process."""

import io, os, tempfile
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch
import matplotlib.patheffects as pe
import numpy as np

from docx import Document
from docx.shared import Inches, Pt, RGBColor, Emu
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.oxml.ns import qn
from docx.oxml import OxmlElement
import docx.oxml.ns as ns

# ── Color palette ─────────────────────────────────────────────────────────────
IRIS_PURPLE   = "#7C3AED"
IRIS_BLUE     = "#2563EB"
IRIS_TEAL     = "#0D9488"
IRIS_GREEN    = "#16A34A"
IRIS_ORANGE   = "#EA580C"
IRIS_GRAY     = "#374151"
IRIS_LIGHT    = "#F3F0FF"
IRIS_DARK     = "#1E1B4B"


# ── Helpers ───────────────────────────────────────────────────────────────────

def hex_to_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i+2], 16) for i in (0, 2, 4))

def set_cell_bg(cell, hex_color):
    tc = cell._tc
    tcPr = tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:fill"), hex_color.lstrip("#"))
    shd.set(qn("w:val"), "clear")
    tcPr.append(shd)

def set_cell_border(cell, color="7C3AED", width=12):
    tc = cell._tc
    tcPr = tc.get_or_add_tcPr()
    tcBorders = OxmlElement("w:tcBorders")
    for side in ("top", "left", "bottom", "right"):
        border = OxmlElement(f"w:{side}")
        border.set(qn("w:val"), "single")
        border.set(qn("w:sz"), str(width))
        border.set(qn("w:color"), color.lstrip("#"))
        tcBorders.append(border)
    tcPr.append(tcBorders)

def add_para(cell, text, bold=False, size=11, color="#FFFFFF", align=WD_ALIGN_PARAGRAPH.CENTER):
    p = cell.paragraphs[0] if cell.paragraphs else cell.add_paragraph()
    p.clear()
    p.alignment = align
    run = p.add_run(text)
    run.bold = bold
    run.font.size = Pt(size)
    r, g, b = hex_to_rgb(color)
    run.font.color.rgb = RGBColor(r, g, b)
    return p

def img_to_docx(fig, doc, width=6.5):
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=180, bbox_inches="tight", facecolor=fig.get_facecolor())
    buf.seek(0)
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run()
    run.add_picture(buf, width=Inches(width))
    plt.close(fig)

def add_heading(doc, text, level=1, color_hex=IRIS_PURPLE):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.LEFT
    run = p.add_run(text)
    run.bold = True
    r, g, b = hex_to_rgb(color_hex)
    run.font.color.rgb = RGBColor(r, g, b)
    run.font.size = Pt(22 if level == 1 else 16 if level == 2 else 13)
    return p

def add_body(doc, text, size=11, color="#374151", italic=False):
    p = doc.add_paragraph()
    run = p.add_run(text)
    run.font.size = Pt(size)
    r, g, b = hex_to_rgb(color)
    run.font.color.rgb = RGBColor(r, g, b)
    run.italic = italic
    return p


# ── Figure 1: Full pipeline overview ─────────────────────────────────────────

def make_pipeline_fig():
    fig, ax = plt.subplots(figsize=(13, 7))
    fig.patch.set_facecolor(IRIS_DARK)
    ax.set_facecolor(IRIS_DARK)
    ax.set_xlim(0, 13)
    ax.set_ylim(0, 7)
    ax.axis("off")

    steps = [
        ("🎤",  "Wake Word\nDetection",   IRIS_PURPLE, 0.7),
        ("🗣️",  "Speech\nto Text",        "#9333EA",   2.3),
        ("🧹",  "Noise\nFilter",          IRIS_BLUE,   3.9),
        ("🔀",  "Routing\nEngine",        "#1D4ED8",   5.5),
        ("🛠️",  "Tool\nExecution",        IRIS_TEAL,   7.1),
        ("✨",  "Response\nGeneration",   IRIS_GREEN,   8.7),
        ("🔊",  "Text-to-\nSpeech",       IRIS_ORANGE, 10.3),
    ]

    for icon, label, color, x in steps:
        # Box
        box = FancyBboxPatch((x - 0.65, 2.5), 1.3, 2.1,
                             boxstyle="round,pad=0.1", linewidth=2,
                             edgecolor="white", facecolor=color, alpha=0.92)
        ax.add_patch(box)
        ax.text(x, 3.95, icon, ha="center", va="center", fontsize=20)
        ax.text(x, 3.1, label, ha="center", va="center", fontsize=9,
                color="white", fontweight="bold", linespacing=1.4)

        # Arrow to next
        if x < 10.3:
            ax.annotate("", xy=(x + 0.95, 3.55), xytext=(x + 0.65, 3.55),
                        arrowprops=dict(arrowstyle="->", color="white", lw=2))

    # Title
    ax.text(6.5, 6.4, "Iris — Full Processing Pipeline",
            ha="center", va="center", fontsize=16, color="white", fontweight="bold")

    # Bottom note
    ax.text(6.5, 1.8, "Every spoken request flows through all 7 stages in under 2 seconds",
            ha="center", va="center", fontsize=10, color="#A5B4FC", style="italic")

    # Time bar
    ax.barh(1.2, 12, left=0.5, height=0.3, color="#4B5563", alpha=0.5)
    for x_t, label_t in [(1.2, "0ms"), (4.5, "~50ms"), (7.5, "~300ms"), (11.5, "<2s")]:
        ax.text(x_t, 0.85, label_t, ha="center", fontsize=8, color="#9CA3AF")
        ax.axvline(x_t, 0.14, 0.2, color="#9CA3AF", lw=0.8, alpha=0.5)

    ax.text(0.2, 1.35, "Time →", fontsize=8, color="#9CA3AF")

    fig.tight_layout(pad=0.4)
    return fig


# ── Figure 2: Routing decision tree ──────────────────────────────────────────

def draw_box(ax, x, y, w, h, text, color, fontsize=9, text_color="white", icon=""):
    box = FancyBboxPatch((x - w/2, y - h/2), w, h,
                         boxstyle="round,pad=0.08", linewidth=1.5,
                         edgecolor="white", facecolor=color, alpha=0.93)
    ax.add_patch(box)
    full_text = f"{icon}  {text}" if icon else text
    ax.text(x, y, full_text, ha="center", va="center", fontsize=fontsize,
            color=text_color, fontweight="bold", linespacing=1.3,
            wrap=True, multialignment="center")

def arrow(ax, x1, y1, x2, y2, label="", color="white"):
    ax.annotate("", xy=(x2, y2), xytext=(x1, y1),
                arrowprops=dict(arrowstyle="->", color=color, lw=1.8))
    if label:
        mx, my = (x1+x2)/2, (y1+y2)/2
        ax.text(mx + 0.05, my, label, fontsize=8, color="#FCD34D", fontweight="bold")

def make_routing_fig():
    fig, ax = plt.subplots(figsize=(14, 10))
    fig.patch.set_facecolor(IRIS_DARK)
    ax.set_facecolor(IRIS_DARK)
    ax.set_xlim(0, 14)
    ax.set_ylim(0, 10)
    ax.axis("off")

    ax.text(7, 9.5, "Iris — Routing Engine (How She Picks What To Do)",
            ha="center", va="center", fontsize=14, color="white", fontweight="bold")

    # Input
    draw_box(ax, 7, 8.8, 3.5, 0.6, "User message received", IRIS_PURPLE, icon="📥")

    arrow(ax, 7, 8.5, 7, 8.05)

    # Fast path check
    draw_box(ax, 7, 7.7, 4, 0.6, "Fast-path cache? (battery, time, etc.)", IRIS_BLUE, fontsize=8.5)
    arrow(ax, 5.0, 7.7, 3.2, 7.7, "✅ Yes")
    draw_box(ax, 2.2, 7.7, 2.2, 0.5, "Instant answer\n(no LLM needed)", IRIS_GREEN, fontsize=8)

    arrow(ax, 7, 7.4, 7, 6.95, "❌ No")

    # Deterministic regex
    draw_box(ax, 7, 6.65, 4.5, 0.6, "Matches a deterministic regex?", "#7C3AED", fontsize=8.5)

    # Regex yes branches
    arrow(ax, 4.75, 6.65, 2.8, 5.8, "✅ Yes")
    draw_box(ax, 2.0, 5.5, 3.2, 0.9,
             "Direct tool call\n(lights, DND, volume,\ntimers, wake word…)", IRIS_TEAL, fontsize=8)

    arrow(ax, 7, 6.35, 7, 5.85, "❌ No")

    # Stage 1: Domain classification
    draw_box(ax, 7, 5.55, 4.8, 0.6,
             "Stage 1: Domain classifier\n(llama-3.1-8b, fast)", "#9333EA", fontsize=8)

    arrow(ax, 7, 5.25, 7, 4.75)

    # Conversation check
    draw_box(ax, 7, 4.45, 4.2, 0.6, "Domain = conversation?", IRIS_BLUE, fontsize=8.5)
    arrow(ax, 4.9, 4.45, 3.5, 4.45, "✅ Yes")
    draw_box(ax, 2.2, 4.45, 2.4, 0.5, "Direct to Claude\n(no tools)", IRIS_ORANGE, fontsize=8)

    arrow(ax, 7, 4.15, 7, 3.65, "❌ No")

    # Tool selection
    draw_box(ax, 7, 3.35, 5.2, 0.6,
             "Stage 2: Claude Haiku selects tool\n(from domain's tool subset)", "#0E7490", fontsize=8)

    arrow(ax, 7, 3.05, 7, 2.55)

    # Tool call check
    draw_box(ax, 7, 2.25, 4.2, 0.6, "Tool selected?", IRIS_BLUE, fontsize=8.5)
    arrow(ax, 9.1, 2.25, 10.5, 2.25, "❌ No")
    draw_box(ax, 11.8, 2.25, 2.4, 0.5, "Direct Claude\nfull tool set", IRIS_ORANGE, fontsize=8)

    arrow(ax, 7, 1.95, 7, 1.45, "✅ Yes")

    # Execute
    draw_box(ax, 7, 1.15, 4.8, 0.6, "Execute tool → synthesize response → speak", IRIS_GREEN, icon="🛠️", fontsize=8)

    # Regex examples on right
    examples = [
        ('🔆 "turn off the lights"', 6.65),
        ('🔇 "kill the music"', 6.2),
        ('🌙 "turn on DND"', 5.75),
        ('⏱️ "set a 5 min timer"', 5.3),
        ('📅 "what do I have today"', 4.85),
    ]
    ax.text(11.5, 7.0, "Regex examples:", fontsize=8.5, color="#FCD34D", fontweight="bold")
    for ex_text, ex_y in examples:
        ax.text(11.5, ex_y, ex_text, fontsize=8, color="#D1FAE5")

    fig.tight_layout(pad=0.3)
    return fig


# ── Figure 3: Voice input pipeline detail ────────────────────────────────────

def make_voice_fig():
    fig, axes = plt.subplots(1, 2, figsize=(13, 5))
    fig.patch.set_facecolor(IRIS_DARK)

    # Left: Whisper pipeline
    ax = axes[0]
    ax.set_facecolor(IRIS_DARK)
    ax.set_xlim(0, 6)
    ax.set_ylim(0, 8)
    ax.axis("off")
    ax.set_title("Voice Input & Noise Filtering", color="white", fontsize=12, fontweight="bold", pad=8)

    stages = [
        ("🎤 Microphone", "96kHz audio stream", "#6D28D9", 7.2),
        ("👂 Wake Word", "\"Hey Iris\" / \"Iris\"\ndetected via keyword match", "#7C3AED", 5.9),
        ("📊 Whisper STT", "OpenAI Whisper 'small'\ntranscribes audio", "#2563EB", 4.6),
        ("🧹 Noise Filter", "no_speech_prob < 0.6\navg_logprob > -1.0\nLatin chars > 70%", "#0D9488", 3.3),
        ("💬 Clean Text", "\"What do I have today?\"", "#16A34A", 2.1),
    ]

    for label, desc, color, y in stages:
        box = FancyBboxPatch((0.3, y - 0.45), 5.4, 0.85,
                             boxstyle="round,pad=0.08", linewidth=1.5,
                             edgecolor="white", facecolor=color, alpha=0.9)
        ax.add_patch(box)
        ax.text(0.7, y + 0.1, label, fontsize=9.5, color="white", fontweight="bold", va="center")
        ax.text(0.7, y - 0.18, desc, fontsize=8, color="#E0E7FF", va="center")

        if y > 2.1:
            ax.annotate("", xy=(3, y - 0.46), xytext=(3, y - 0.7),
                        arrowprops=dict(arrowstyle="->", color="white", lw=1.5))

    ax.text(3, 0.8, "✅ Clean command passed to routing engine",
            ha="center", fontsize=8.5, color="#6EE7B7", style="italic")
    ax.text(4.9, 3.3, "❌ Noise\nrejected", fontsize=8, color="#FCA5A5",
            ha="center", va="center")
    ax.annotate("", xy=(5.7, 3.3), xytext=(5.7, 3.3),
                arrowprops=dict(arrowstyle="->", color="#FCA5A5", lw=1.5))

    # Right: Response synthesis
    ax2 = axes[1]
    ax2.set_facecolor(IRIS_DARK)
    ax2.set_xlim(0, 6)
    ax2.set_ylim(0, 8)
    ax2.axis("off")
    ax2.set_title("Response Generation & Speech", color="white", fontsize=12, fontweight="bold", pad=8)

    r_stages = [
        ("🛠️ Tool Result", "Raw data from OS / APIs", "#0E7490", 7.2),
        ("🧠 Claude Sonnet", "Synthesizes a natural\nlanguage response", "#7C3AED", 5.9),
        ("🧽 Sanitizer", "Strips function call XML,\nmarkdown, JSON artifacts", "#2563EB", 4.6),
        ("📝 Sentence Split", "Splits into sentences\nfor streaming playback", "#0D9488", 3.3),
        ("🔊 macOS TTS", "Spoken aloud in real-time\n(streaming, interruptible)", "#16A34A", 2.1),
    ]

    for label, desc, color, y in r_stages:
        box = FancyBboxPatch((0.3, y - 0.45), 5.4, 0.85,
                             boxstyle="round,pad=0.08", linewidth=1.5,
                             edgecolor="white", facecolor=color, alpha=0.9)
        ax2.add_patch(box)
        ax2.text(0.7, y + 0.1, label, fontsize=9.5, color="white", fontweight="bold", va="center")
        ax2.text(0.7, y - 0.18, desc, fontsize=8, color="#E0E7FF", va="center")

        if y > 2.1:
            ax2.annotate("", xy=(3, y - 0.46), xytext=(3, y - 0.7),
                         arrowprops=dict(arrowstyle="->", color="white", lw=1.5))

    ax2.text(3, 0.8, "🎙️ Saif hears the answer",
             ha="center", fontsize=8.5, color="#6EE7B7", style="italic")

    fig.tight_layout(pad=0.5)
    return fig


# ── Figure 4: Memory & context ────────────────────────────────────────────────

def make_memory_fig():
    fig, ax = plt.subplots(figsize=(13, 5.5))
    fig.patch.set_facecolor(IRIS_DARK)
    ax.set_facecolor(IRIS_DARK)
    ax.set_xlim(0, 14)
    ax.set_ylim(0, 6)
    ax.axis("off")

    ax.text(7, 5.6, "Iris — Memory & Context System",
            ha="center", fontsize=14, color="white", fontweight="bold")

    # Boxes
    boxes = [
        (2.0, 3.5, 3.2, 1.6, "💬 Conversation History",
         "Rolling window of\nrecent messages\nsent to Claude", "#6D28D9"),
        (6.0, 3.5, 3.2, 1.6, "🧠 Long-Term Memory",
         "Saved facts about Saif\n(preferences, habits)\nRetrieved by relevance", "#2563EB"),
        (10.0, 3.5, 3.2, 1.6, "🌍 World Model",
         "Current time, weather,\nbattery, running apps,\nactive context", "#0D9488"),
        (2.0, 1.3, 3.2, 1.4, "⚡ Fast-Path Cache",
         "Battery, time, volume\nanswered instantly\nno LLM needed", "#16A34A"),
        (6.0, 1.3, 3.2, 1.4, "📋 Rule Store",
         "\"Don't mention X\"\n\"Always say Y\"\nLearned from commands", IRIS_ORANGE),
        (10.0, 1.3, 3.2, 1.4, "🔒 Session Tracker",
         "Tracks conversation state\nTimeout: 45s idle\nMulti-turn context", "#9333EA"),
    ]

    for x, y, w, h, title, desc, color in boxes:
        box = FancyBboxPatch((x - w/2, y - h/2), w, h,
                             boxstyle="round,pad=0.1", linewidth=1.5,
                             edgecolor="white", facecolor=color, alpha=0.88)
        ax.add_patch(box)
        ax.text(x, y + h/2 - 0.25, title, ha="center", fontsize=9.5,
                color="white", fontweight="bold")
        ax.text(x, y - 0.1, desc, ha="center", fontsize=8,
                color="#E0E7FF", linespacing=1.4, multialignment="center")

    # Central "Context Builder" node
    cx, cy = 7, 4.85
    circ = plt.Circle((cx, cy), 0.38, color=IRIS_PURPLE, zorder=5)
    ax.add_patch(circ)
    ax.text(cx, cy, "Context\nBuilder", ha="center", va="center",
            fontsize=7.5, color="white", fontweight="bold", zorder=6)

    # Arrows pointing to context builder
    for src_x, src_y in [(2, 3.5), (6, 3.5), (10, 3.5)]:
        ax.annotate("", xy=(cx + (src_x - cx) * 0.38 / abs(src_x - cx + 0.001),
                             cy + (src_y - cy) * 0.38 / max(abs(src_y - cy), 0.01)),
                    xytext=(src_x, src_y + 0.8),
                    arrowprops=dict(arrowstyle="->", color="#A5B4FC", lw=1.3))

    fig.tight_layout(pad=0.4)
    return fig


# ── Figure 5: Example request trace ──────────────────────────────────────────

def make_trace_fig():
    fig, ax = plt.subplots(figsize=(13, 6))
    fig.patch.set_facecolor(IRIS_DARK)
    ax.set_facecolor(IRIS_DARK)
    ax.set_xlim(0, 14)
    ax.set_ylim(0, 7)
    ax.axis("off")

    ax.text(7, 6.6, 'Live Trace — "Hey Iris, what do I have today?"',
            ha="center", fontsize=13, color="white", fontweight="bold")

    timeline = [
        (0,    "🎤",  "Wake word detected\n\"Hey Iris\"",                     IRIS_PURPLE),
        (2,    "🗣️",  "Whisper STT\n→ \"what do I have today?\"",             "#7C3AED"),
        (3.5,  "🧹",  "Noise check passed\n(logprob −0.31, no_speech 0.01)", IRIS_BLUE),
        (5.5,  "🔀",  "Regex match!\n_CALENDAR_TODAY_RE triggered",           "#1D4ED8"),
        (7.5,  "🛠️",  "get_calendar(timeframe='today')\n→ tool executes",     IRIS_TEAL),
        (9.5,  "🧠",  "Claude Sonnet summarizes\ncalendar result",            "#6D28D9"),
        (11.5, "🔊",  "\"You have one thing:\nAfter-Class-18 at 11:59 PM.\"", IRIS_GREEN),
    ]

    for x, icon, desc, color in timeline:
        # Dot
        circ = plt.Circle((x + 0.7, 3.8), 0.35, color=color, zorder=4)
        ax.add_patch(circ)
        ax.text(x + 0.7, 3.8, icon, ha="center", va="center", fontsize=14, zorder=5)

        # Connecting line
        if x < 11.5:
            ax.plot([x + 1.05, x + 2.35], [3.8, 3.8], color="#6B7280", lw=1.8, zorder=3)

        # Label above/below alternating
        above = (timeline.index((x, icon, desc, color)) % 2 == 0)
        y_label = 5.1 if above else 2.4
        y_line = 4.15 if above else 3.45
        y_end = 4.7 if above else 2.7

        ax.plot([x + 0.7, x + 0.7], [y_line, y_end], color=color, lw=1, linestyle="--", alpha=0.6)
        ax.text(x + 0.7, y_label, desc, ha="center", fontsize=7.8,
                color="#E0E7FF", linespacing=1.3, multialignment="center")

    # Timeline bar
    ax.barh(3.8, 12.5, left=0.35, height=0.08, color="#374151", zorder=2)

    # Time labels
    ax.text(0.7, 1.5, "0 ms", fontsize=8, color="#9CA3AF", ha="center")
    ax.text(13.2, 1.5, "< 2s", fontsize=8, color="#9CA3AF", ha="center")
    ax.annotate("", xy=(13.4, 1.7), xytext=(0.2, 1.7),
                arrowprops=dict(arrowstyle="->", color="#6B7280", lw=1.2))
    ax.text(7, 1.7, "time", fontsize=8, color="#6B7280", ha="center")

    fig.tight_layout(pad=0.4)
    return fig


# ── Build the Word document ───────────────────────────────────────────────────

def build_doc():
    doc = Document()

    # Page margins
    for section in doc.sections:
        section.top_margin    = Inches(0.6)
        section.bottom_margin = Inches(0.6)
        section.left_margin   = Inches(0.7)
        section.right_margin  = Inches(0.7)

    # ── Cover ────────────────────────────────────────────────────────────────
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run("\n\nIris AI")
    run.bold = True
    run.font.size = Pt(42)
    r, g, b = hex_to_rgb(IRIS_PURPLE)
    run.font.color.rgb = RGBColor(r, g, b)

    p2 = doc.add_paragraph()
    p2.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run2 = p2.add_run("How She Thinks")
    run2.font.size = Pt(24)
    r, g, b = hex_to_rgb(IRIS_TEAL)
    run2.font.color.rgb = RGBColor(r, g, b)

    p3 = doc.add_paragraph()
    p3.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run3 = p3.add_run(
        "A visual walkthrough of the internal processing pipeline\n"
        "that runs every time Saif asks Iris a question.\n\n"
    )
    run3.font.size = Pt(12)
    r, g, b = hex_to_rgb("#6B7280")
    run3.font.color.rgb = RGBColor(r, g, b)
    run3.italic = True

    doc.add_page_break()

    # ── Section 1: Pipeline overview ─────────────────────────────────────────
    add_heading(doc, "1.  The Full Processing Pipeline", color_hex=IRIS_PURPLE)
    add_body(doc,
        "Every time you say something to Iris, your voice travels through 7 distinct stages "
        "before an answer comes back. The entire round-trip takes under 2 seconds.",
        color="#374151")
    doc.add_paragraph()
    img_to_docx(make_pipeline_fig(), doc, width=6.5)

    # Stage breakdown table
    doc.add_paragraph()
    add_heading(doc, "Stage breakdown", level=2, color_hex=IRIS_BLUE)

    stages_info = [
        ("🎤  Wake Word Detection", IRIS_PURPLE,
         "Listens continuously in the background using a keyword engine. "
         "Triggers on 'Hey Iris' or 'Iris'. Does not record anything until the wake word fires."),
        ("🗣️  Speech-to-Text (Whisper)", "#9333EA",
         "OpenAI's Whisper 'small' model converts your audio to text. "
         "Runs locally — nothing leaves your Mac."),
        ("🧹  Noise Filter", IRIS_BLUE,
         "Rejects transcriptions where no_speech_prob > 0.6, avg_logprob < −1.0, "
         "or fewer than 70% of characters are Latin. Prevents random sounds from becoming commands."),
        ("🔀  Routing Engine", "#1D4ED8",
         "The brain of the system. Determines what Iris should do. "
         "Multiple layers: fast-path cache → regex → domain classifier → Claude."),
        ("🛠️  Tool Execution", IRIS_TEAL,
         "Runs the selected tool: OS API calls, web searches, calendar, lights, timers, files, etc. "
         "Results stream back to Claude."),
        ("✨  Response Generation", IRIS_GREEN,
         "Claude Sonnet synthesizes a natural, concise spoken response from the tool result. "
         "Responses are streamed sentence by sentence."),
        ("🔊  Text-to-Speech", IRIS_ORANGE,
         "macOS built-in TTS speaks the response in real time. "
         "Interruptible — speaking a new command stops Iris mid-sentence."),
    ]

    tbl = doc.add_table(rows=len(stages_info), cols=2)
    tbl.style = "Table Grid"
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER

    for i, (title, color, desc) in enumerate(stages_info):
        c0 = tbl.rows[i].cells[0]
        c1 = tbl.rows[i].cells[1]
        c0.width = Inches(1.9)
        c1.width = Inches(4.6)
        set_cell_bg(c0, color)
        r_, g_, b_ = hex_to_rgb(color)
        light_bg = f"{min(r_+180,255):02X}{min(g_+180,255):02X}{min(b_+180,255):02X}"
        set_cell_bg(c1, "F8F7FF")
        add_para(c0, title, bold=True, size=9.5, color="#FFFFFF")
        p_desc = c1.paragraphs[0]
        p_desc.alignment = WD_ALIGN_PARAGRAPH.LEFT
        run_d = p_desc.add_run(desc)
        run_d.font.size = Pt(9)
        r2, g2, b2 = hex_to_rgb(IRIS_GRAY)
        run_d.font.color.rgb = RGBColor(r2, g2, b2)
        c1._tc.get_or_add_tcPr()

    doc.add_page_break()

    # ── Section 2: Routing engine ─────────────────────────────────────────────
    add_heading(doc, "2.  The Routing Engine", color_hex=IRIS_BLUE)
    add_body(doc,
        "The routing engine decides what action to take for any given input. "
        "It runs through multiple decision layers, fastest first, to avoid unnecessary LLM calls.",
        color="#374151")
    doc.add_paragraph()
    img_to_docx(make_routing_fig(), doc, width=6.5)

    doc.add_paragraph()
    add_heading(doc, "Why multiple layers?", level=2, color_hex=IRIS_TEAL)
    add_body(doc,
        "LLM calls are expensive and slow (~300–800ms). By handling common patterns with "
        "instant regex rules, Iris can respond in milliseconds for everyday commands like "
        "'turn off the lights' or 'set a timer'. Only genuinely ambiguous requests reach Claude.",
        color="#374151")

    doc.add_page_break()

    # ── Section 3: Voice input ────────────────────────────────────────────────
    add_heading(doc, "3.  Voice Input  →  Speech Output", color_hex=IRIS_ORANGE)
    add_body(doc,
        "The left side shows how your voice becomes a clean command. "
        "The right side shows how a tool result becomes spoken English.",
        color="#374151")
    doc.add_paragraph()
    img_to_docx(make_voice_fig(), doc, width=6.5)

    doc.add_page_break()

    # ── Section 4: Memory ─────────────────────────────────────────────────────
    add_heading(doc, "4.  Memory & Context System", color_hex=IRIS_GREEN)
    add_body(doc,
        "Iris doesn't just answer in isolation — she builds context from six different sources "
        "before sending anything to Claude.",
        color="#374151")
    doc.add_paragraph()
    img_to_docx(make_memory_fig(), doc, width=6.5)

    doc.add_paragraph()
    add_heading(doc, "How memory works", level=2, color_hex=IRIS_GREEN)
    add_body(doc,
        "After every conversation turn, Iris decides whether the exchange is worth saving. "
        "If yes, it extracts a short factual summary and stores it in a local vector-like store. "
        "On the next query, relevant memories are retrieved by semantic similarity and injected "
        "into Claude's context — giving Iris a persistent sense of who you are and what you prefer.",
        color="#374151")

    doc.add_page_break()

    # ── Section 5: Live trace ─────────────────────────────────────────────────
    add_heading(doc, "5.  Live Request Trace", color_hex="#7C3AED")
    add_body(doc,
        'Here is exactly what happens internally when you say "Hey Iris, what do I have today?"',
        color="#374151")
    doc.add_paragraph()
    img_to_docx(make_trace_fig(), doc, width=6.5)

    # Step-by-step log box
    doc.add_paragraph()
    add_heading(doc, "What you'd see in the logs", level=2, color_hex=IRIS_GRAY)

    log_lines = [
        ("[Brain] [Heard: hey iris, what do i have today?]  confidence: no_speech=0.01 logprob=−0.31",  IRIS_PURPLE),
        ("[Brain] [You] what do i have today?",                                                           "#9333EA"),
        ("[Brain] [Memory] No facts above relevance threshold — skipping",                                IRIS_BLUE),
        ("[Brain] [Route] deterministic → get_calendar(timeframe='today')",                               IRIS_TEAL),
        ("[Brain] [Tool]  ✓ get_calendar → After-Class-18 - Due at 11:59 PM",                            IRIS_GREEN),
        ("[Brain] [Synth] streaming  [balanced mode]",                                                    IRIS_ORANGE),
        ("[Brain] [Iris] You have one thing: After-Class-18 is due at 11:59 PM tonight.",                 "#16A34A"),
    ]

    tbl2 = doc.add_table(rows=len(log_lines), cols=1)
    tbl2.style = "Table Grid"
    set_cell_bg(tbl2.rows[0].cells[0], "1E1B4B")  # prime the first cell

    for i, (line, color) in enumerate(log_lines):
        cell = tbl2.rows[i].cells[0]
        set_cell_bg(cell, "1E1B4B")
        p_l = cell.paragraphs[0]
        p_l.alignment = WD_ALIGN_PARAGRAPH.LEFT
        run_l = p_l.add_run(line)
        run_l.font.name = "Courier New"
        run_l.font.size = Pt(8.5)
        r_, g_, b_ = hex_to_rgb(color)
        run_l.font.color.rgb = RGBColor(r_, g_, b_)

    # ── Final note ────────────────────────────────────────────────────────────
    doc.add_paragraph()
    doc.add_paragraph()
    p_end = doc.add_paragraph()
    p_end.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run_end = p_end.add_run(
        "Iris processes every request in under 2 seconds.\n"
        "No data leaves your Mac. Everything runs locally."
    )
    run_end.font.size = Pt(11)
    run_end.italic = True
    r_, g_, b_ = hex_to_rgb(IRIS_PURPLE)
    run_end.font.color.rgb = RGBColor(r_, g_, b_)

    out = os.path.expanduser("~/Desktop/Iris_Thought_Process.docx")
    doc.save(out)
    print(f"Saved: {out}")
    return out


if __name__ == "__main__":
    path = build_doc()
    os.system(f'open "{path}"')
