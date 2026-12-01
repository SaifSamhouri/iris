import json

from capabilities.common import parse_llm_json, run_applescript, safe_groq_completion


def get_unread_emails(limit=5):
    script = f'''
    tell application "Mail"
        set unread to (messages of inbox whose read status is false)
        set output to ""
        set counter to 0
        repeat with m in unread
            if counter >= {limit} then exit repeat
            set output to output & "From: " & (sender of m) & " | Subject: " & (subject of m) & "\\n"
            set counter to counter + 1
        end repeat
        if output is "" then
            return "No unread emails"
        else
            return output
        end if
    end tell
    '''
    return run_applescript(script)


def read_email_from(contact):
    safe_contact = contact.replace('"', '\\"')
    script = f'''
    tell application "Mail"
        set found to ""
        repeat with m in messages of inbox
            if sender of m contains "{safe_contact}" then
                set found to "From: " & (sender of m) & " | Subject: " & (subject of m) & "\\nMessage: " & (content of m)
                exit repeat
            end if
        end repeat
        if found is "" then
            return "No email found from {safe_contact}"
        else
            return found
        end if
    end tell
    '''
    result = run_applescript(script)
    if len(result) > 1200:
        result = result[:1200] + "... [truncated]"
    return result


def parse_email_command(user_message):
    prompt = f"""Parse this email command.

Message: \"{user_message}\"

Respond with ONLY a JSON object:
{{
    \"action\": \"read_unread\" | \"read_from\" | \"open\",
    \"contact\": \"person name or null\"
}}

Rules:
- \"check my email\", \"unread emails\", \"what emails do I have\" → read_unread
- \"read email from X\", \"last email from X\", \"what did X say\" → read_from, contact = X
- \"open mail\", \"open email\", \"open gmail\", \"open my email\", \"open school email\", \"open outlook\", \"open msu email\" → open
"""
    response = safe_groq_completion(
        model="llama-3.1-8b-instant",
        messages=[{"role": "user", "content": prompt}],
        max_tokens=80,
    )
    return parse_llm_json(response.choices[0].message.content)


EMAIL_KEYWORDS = [
    "email",
    "emails",
    "inbox",
    "unread",
    "what did",
    "read my email",
    "check my email",
    "email from",
    "mail from",
]


def email_action(user_message):
    msg = user_message.lower()

    if not any(kw in msg for kw in EMAIL_KEYWORDS):
        return None

    if any(w in msg for w in ["imessage", "text message", "message me"]):
        return None

    try:
        parsed = parse_email_command(user_message)
        action = parsed.get("action")
        contact = parsed.get("contact")

        if action == "read_unread":
            return get_unread_emails()
        if action == "read_from" and contact:
            return read_email_from(contact)
        if action == "open":
            if any(w in msg for w in ["school", "msu", "outlook", "microsoft"]):
                run_applescript('tell application "Google Chrome" to open location "https://outlook.cloud.microsoft/mail/"')
                run_applescript('tell application "Google Chrome" to activate')
                return "Opened your school email."
            run_applescript('tell application "Google Chrome" to open location "https://mail.google.com"')
            run_applescript('tell application "Google Chrome" to activate')
            return "Opened Gmail."
        return None
    except Exception as e:
        print(f"[Email error: {e}]")
        return None
