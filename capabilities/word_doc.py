"""Word document creation and editing using python-docx."""

import os
import re
import subprocess
import logging

logger = logging.getLogger("iris.word_doc")


def create_word_doc(content: str, filename: str = None) -> str:
    """Create a new .docx file and open it in Word."""
    try:
        from docx import Document
    except ImportError:
        return "python-docx not installed. Run: pip install python-docx"

    # Generate filename if not provided
    if not filename:
        first_words = re.sub(r'[^a-zA-Z0-9\s]', '', content)[:50]
        words = first_words.split()[:5]
        filename = "_".join(words).lower() + ".docx"
        if not filename.endswith(".docx"):
            filename += ".docx"

    # Ensure .docx extension
    if not filename.lower().endswith(".docx"):
        filename += ".docx"

    # Save to Desktop
    desktop = os.path.expanduser("~/Desktop")
    filepath = os.path.join(desktop, filename)

    # Create document
    doc = Document()
    for line in content.split("\n"):
        if line.strip():
            doc.add_paragraph(line)

    doc.save(filepath)

    # Open in Word
    subprocess.run(["open", filepath])

    return f"Created and opened {filename} on your Desktop."


def edit_word_doc(filepath: str, instruction: str, llm_caller) -> str:
    """Edit an existing .docx file using LLM and reopen it."""
    try:
        from docx import Document
    except ImportError:
        return "python-docx not installed. Run: pip install python-docx"

    # Read existing document
    try:
        doc = Document(filepath)
        text = "\n".join([p.text for p in doc.paragraphs if p.text.strip()])
    except Exception as e:
        return f"Could not read document: {e}"

    if not text:
        return "Document is empty or unreadable."

    # Call LLM to rewrite
    prompt = f"Here is a document:\n\n{text}\n\nInstruction: {instruction}\n\nRewrite the full document applying the instruction. Return only the document content, no commentary."
    
    try:
        response = llm_caller([{"role": "user", "content": prompt}])
        new_content = response.strip()
    except Exception as e:
        return f"LLM edit failed: {e}"

    if not new_content:
        return "LLM returned empty content."

    # Write new content
    doc = Document()
    for line in new_content.split("\n"):
        if line.strip():
            doc.add_paragraph(line)

    doc.save(filepath)

    # Reopen
    subprocess.run(["open", filepath])

    filename = os.path.basename(filepath)
    return f"Edited and reopened {filename}."
