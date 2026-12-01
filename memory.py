import os
import json
import chromadb
from datetime import datetime, timedelta

from capabilities.common import safe_groq_completion

# --- ChromaDB setup ---
chroma_client = chromadb.PersistentClient(path="./iris_memory")

# Tier 1: Important facts and preferences — permanent, always retrieved
facts_collection = chroma_client.get_or_create_collection(
    name="iris_facts",
    metadata={"hnsw:space": "cosine"}
)

# Tier 2: Conversation history — retrievable, expires after 30 days
history_collection = chroma_client.get_or_create_collection(
    name="iris_history",
    metadata={"hnsw:space": "cosine"}
)

RULES_FILE = "iris_rules.json"

# --- Rules ---
def load_rules():
    if os.path.exists(RULES_FILE):
        with open(RULES_FILE, "r") as f:
            return json.load(f)
    return []

def save_rules(rules):
    with open(RULES_FILE, "w") as f:
        json.dump(rules, f, indent=2)

def add_rule(rule):
    rules = load_rules()
    # Avoid duplicates
    if rule not in rules:
        rules.append(rule)
        save_rules(rules)
        print(f"[Iris rule saved: {rule}]")

def get_rules_block():
    rules = load_rules()
    if not rules:
        return ""
    block = "PERMANENT RULES — ALWAYS FOLLOW THESE, NO EXCEPTIONS:\n"
    for rule in rules:
        block += f"- {rule}\n"
    return block

# --- Smart save filtering ---

# Exchanges not worth saving — noise
SKIP_PATTERNS = [
    # Very short responses
    lambda u, r: len(u.split()) < 3 and len(r.split()) < 6,
    # Pure acknowledgements
    lambda u, r: u.lower().strip() in [
        "thanks", "thank you", "okay", "ok", "got it", "sure",
        "sounds good", "perfect", "great", "nice", "cool", "alright",
        "yes", "no", "yep", "nope", "good", "fine"
    ],
    # System/action commands — useful to execute, not to remember
    lambda u, r: any(u.lower().strip().startswith(w) for w in [
        "open ", "play ", "pause", "skip", "connect ", "disconnect",
        "turn on", "turn off", "set the", "dim ", "lock ", "mute",
        "screenshot", "volume", "battery", "wifi", "hey iris",
    ]),
]

# Exchanges that contain facts worth saving to facts tier
FACT_PATTERNS = [
    "i prefer", "i like", "i love", "i hate", "i don't like",
    "i want", "i need", "my goal", "i'm working on", "i am working on",
    "remember that", "remember this", "always remember",
    "my favorite", "i usually", "i always", "i never",
    "i'm studying", "i am studying", "my major", "my class",
    "i live", "i'm from", "i work", "my job",
    "important", "don't forget", "keep in mind",
]

def is_worth_saving(user_message, iris_response):
    """Returns False if the exchange is noise not worth storing."""
    for pattern in SKIP_PATTERNS:
        try:
            if pattern(user_message, iris_response):
                return False
        except:
            pass
    return True

def is_fact(user_message):
    """Returns True if the message contains a personal fact or preference."""
    msg = user_message.lower()
    return any(pattern in msg for pattern in FACT_PATTERNS)

def extract_facts_with_ai(user_message, iris_response):
    """Use Groq to extract any memorable facts from a conversation exchange."""
    try:
        prompt = f"""You are analyzing what a user said to their AI. Extract facts worth remembering long-term — ONLY from what the USER explicitly stated about themselves.

User said: "{user_message}"

Rules:
- Only extract facts the user DIRECTLY stated: preferences, opinions, goals, deadlines, relationships, habits they described
- Do NOT infer behavior from tool usage — if they turned on a light, do NOT save "uses smart lights"
- Do NOT save system commands: "connect X", "open X", "turn on X", "play X", "set a timer"
- Do NOT save one-word replies, acknowledgements, or corrections
- Do NOT save things like "explores X", "tries X", "uses X" — these are actions, not stated facts
- Do NOT save vague inferences like "values familiarity" or "sticks with settings"
- If the user didn't explicitly state a personal fact, return []

Respond with ONLY a JSON array of short fact strings (under 15 words each).
Good facts: ["prefers dark roast coffee", "has a final exam on April 20th", "working on a machine learning project", "hates unsolicited advice"]
Bad facts — do NOT save: ["uses Chrome", "connected Microsoft", "exploring Edge", "tends to check weather at night", "values tool familiarity"]

Facts:"""

        response = safe_groq_completion(
            model="llama-3.1-8b-instant",
            messages=[{"role": "user", "content": prompt}],
            max_tokens=200,
        )
        content = response.choices[0].message.content.strip()
        if "```" in content:
            content = content.split("```")[1]
            if content.startswith("json"):
                content = content[4:]
        content = content.strip().strip("`")
        facts = json.loads(content)
        return [f for f in facts if isinstance(f, str) and len(f) > 5]
    except Exception as e:
        print(f"[Memory] Fact extraction error: {e}")
        return []

# --- Save memory ---
def save_memory(user_message, iris_response):
    if not is_worth_saving(user_message, iris_response):
        print("[Memory] Skipped — not worth saving")
        return

    timestamp = datetime.now().isoformat()

    # Only run AI fact extraction if the message is substantial enough to contain a fact
    extracted_facts = []
    if len(user_message.split()) >= 5 and any(p in user_message.lower() for p in FACT_PATTERNS):
        extracted_facts = extract_facts_with_ai(user_message, iris_response)

    # Also catch explicit fact patterns as a fallback
    if not extracted_facts and is_fact(user_message):
        extracted_facts = [f"Saif: {user_message.strip()}"]

    for fact_text in extracted_facts:
        # Skip near-duplicates (0.30 threshold catches paraphrases of the same fact)
        existing = facts_collection.count()
        if existing > 0:
            results = facts_collection.query(query_texts=[fact_text], n_results=1)
            if results["distances"] and results["distances"][0] and results["distances"][0][0] < 0.30:
                print(f"[Memory] Skipped duplicate fact: {fact_text}")
                continue

        fact_id = f"fact_{timestamp}_{extracted_facts.index(fact_text)}"
        facts_collection.add(
            documents=[fact_text],
            ids=[fact_id],
            metadatas=[{
                "timestamp": timestamp,
                "type": "fact",
                "user_message": user_message
            }]
        )
        print(f"[Memory] Fact saved: {fact_text}")

    # Always save to history tier
    history_id = f"history_{timestamp}"
    combined = f"Saif: {user_message.strip()}\nIris: {iris_response.strip()}"

    history_collection.add(
        documents=[combined],
        ids=[history_id],
        metadatas=[{
            "timestamp": timestamp,
            "user_message": user_message,
            "iris_response": iris_response
        }]
    )
    print(f"[Memory] History saved")

# Cosine distance thresholds — only inject memories genuinely close to the query.
# ChromaDB cosine distance: 0 = identical, 1 = orthogonal, 2 = opposite.
# Data shows relevant facts cluster below 0.60, relevant history below 0.70.
_FACT_THRESHOLD    = 0.60
_HISTORY_THRESHOLD = 0.70

# --- Retrieve memory ---
def retrieve_memory(query, num_history=3):
    memory_block = ""

    # Relevant facts — only inject if semantically close to the query
    fact_count = facts_collection.count()
    if fact_count > 0:
        fact_results = facts_collection.query(
            query_texts=[query],
            n_results=min(5, fact_count),
            include=["documents", "distances"]
        )
        relevant_facts = [
            doc for doc, dist in zip(
                fact_results["documents"][0],
                fact_results["distances"][0]
            )
            if dist < _FACT_THRESHOLD
        ]
        if relevant_facts:
            memory_block += "WHAT I KNOW ABOUT HIM:\n"
            for doc in relevant_facts:
                memory_block += f"- {doc}\n"
            memory_block += "\n"
            print(f"[Memory] Injecting {len(relevant_facts)} relevant fact(s)")
        else:
            print("[Memory] No facts above relevance threshold — skipping")

    # Relevant conversation history — only inject if semantically close
    history_count = history_collection.count()
    if history_count > 0:
        history_results = history_collection.query(
            query_texts=[query],
            n_results=min(num_history, history_count),
            include=["documents", "distances", "metadatas"]
        )
        relevant_history = [
            (doc, dist) for doc, dist in zip(
                history_results["documents"][0],
                history_results["distances"][0]
            )
            if dist < _HISTORY_THRESHOLD
        ]
        if relevant_history:
            memory_block += "RELEVANT PAST CONVERSATIONS:\n"
            for doc, _ in relevant_history:
                lines = doc.split("\n")
                saif_line = lines[0] if lines else ""
                iris_line = (lines[1][:120] + "...") if len(lines) > 1 and len(lines[1]) > 120 else (lines[1] if len(lines) > 1 else "")
                memory_block += f"- {saif_line} | {iris_line}\n"

    return memory_block.strip()

def get_memory_summary() -> str:
    """Return a human-readable summary of all stored facts and recent history."""
    lines = []

    fact_count = facts_collection.count()
    if fact_count > 0:
        results = facts_collection.get(include=["documents"])
        lines.append("What I remember about you:")
        for doc in results["documents"]:
            lines.append(f"  - {doc}")
    else:
        lines.append("I don't have any saved facts about you yet.")

    history_count = history_collection.count()
    lines.append(f"\nConversation history: {history_count} exchanges stored.")

    return "\n".join(lines)

# --- Cleanup old history ---
def cleanup_old_memories(days=30):
    """Remove history entries older than X days."""
    cutoff = (datetime.now() - timedelta(days=days)).isoformat()
    total = history_collection.count()
    if total == 0:
        return

    results = history_collection.get(include=["metadatas"])
    ids_to_delete = []

    for i, metadata in enumerate(results["metadatas"]):
        timestamp = metadata.get("timestamp", "")
        if timestamp and timestamp < cutoff:
            ids_to_delete.append(results["ids"][i])

    if ids_to_delete:
        history_collection.delete(ids=ids_to_delete)
        print(f"[Memory] Cleaned up {len(ids_to_delete)} old memories")
    else:
        print("[Memory] No old memories to clean up")

# --- Save explicit fact ---
def save_fact(fact):
    timestamp = datetime.now().isoformat()
    fact_id = f"fact_{timestamp}"
    facts_collection.add(
        documents=[fact],
        ids=[fact_id],
        metadatas=[{
            "timestamp": timestamp,
            "type": "fact"
        }]
    )
    print(f"[Iris remembered: {fact}]")

# --- Load recent session context ---
def load_recent_context(num_exchanges=5):
    """Return last N exchanges as a list of {role, content} dicts for conversation_history."""
    total = history_collection.count()
    if total == 0:
        return []

    results = history_collection.get(include=["documents", "metadatas"])
    # Sort by timestamp descending, take last N
    paired = list(zip(results["metadatas"], results["documents"]))
    paired.sort(key=lambda x: x[0].get("timestamp", ""), reverse=True)
    recent = paired[:num_exchanges]
    recent.reverse()  # oldest first

    messages = []
    for meta, doc in recent:
        user_msg = meta.get("user_message", "")
        iris_msg = meta.get("iris_response", "")
        if user_msg and iris_msg:
            messages.append({"role": "user", "content": user_msg})
            messages.append({"role": "assistant", "content": iris_msg})
    return messages

# --- Wipe memory ---
def wipe_memory():
    # Wipe history
    history_total = history_collection.count()
    if history_total > 0:
        results = history_collection.get()
        history_collection.delete(ids=results["ids"])

    # Wipe facts
    facts_total = facts_collection.count()
    if facts_total > 0:
        results = facts_collection.get()
        facts_collection.delete(ids=results["ids"])

    print("[Memory wiped]")

def wipe_history_only():
    history_total = history_collection.count()
    if history_total > 0:
        results = history_collection.get()
        history_collection.delete(ids=results["ids"])
    print("[History wiped — facts preserved]")