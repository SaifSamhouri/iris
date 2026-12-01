from capabilities.common import run_terminal, run_applescript


def get_storage():
    result = run_terminal(
        "df -h / | tail -1 | awk '{print $3\" used of \"$2\", \"$4\" available, \"$5\" full\"}'"
    )
    return f"Storage: {result}"


def get_memory():
    pressure = run_terminal("memory_pressure | head -1")
    top_apps = run_terminal(
        "ps aux --sort=-%mem | awk 'NR>1 && NR<=6 {printf \"%s %.1f%%\\n\", $11, $4}' | sed 's|.*/||'"
    )
    return f"{pressure}\nTop memory users:\n{top_apps}"


def get_cpu():
    top_cpu = run_terminal(
        "ps aux --sort=-%cpu | awk 'NR>1 && NR<=6 {printf \"%s %.1f%%\\n\", $11, $3}' | sed 's|.*/||'"
    )
    return f"Top CPU users:\n{top_cpu}"


def get_uptime():
    result = run_terminal("uptime | awk -F',' '{print $1}' | sed 's/.*up /Up /'")
    return result


def get_running_apps():
    script = '''
    tell application "System Events"
        set appList to name of every application process whose background only is false
        return appList
    end tell
    '''
    result = run_applescript(script)
    return f"Open apps: {result}"


def get_network_speed():
    result = run_terminal("networksetup -getinfo Wi-Fi | grep 'Link Speed'")
    if not result or "Link Speed" not in result:
        result = run_terminal(
            "ping -c 3 8.8.8.8 | tail -1 | awk '{print \"Avg ping: \" $4}' | cut -d'/' -f2 | xargs -I{} echo 'Avg ping: {}ms'"
        )
    return result


SYSTEM_KEYWORDS = [
    "storage",
    "disk",
    "space",
    "how much space",
    "memory",
    "ram",
    "using the most",
    "cpu",
    "processor",
    "performance",
    "running slow",
    "slow down",
    "lagging",
    "uptime",
    "how long",
    "running for",
    "what apps",
    "open apps",
    "running apps",
    "network speed",
    "internet speed",
    "ping",
    "system",
    "health",
    "performance check",
]


def system_action(user_message):
    msg = user_message.lower()

    if not any(kw in msg for kw in SYSTEM_KEYWORDS):
        return None

    results = []

    if any(w in msg for w in ["storage", "disk", "space", "how much space"]):
        results.append(get_storage())

    if any(w in msg for w in ["memory", "ram"]):
        results.append(get_memory())

    if any(w in msg for w in ["cpu", "processor"]):
        results.append(get_cpu())

    if any(w in msg for w in ["running slow", "slow", "lagging", "performance check", "health"]):
        results.append(get_storage())
        results.append(get_memory())
        results.append(get_cpu())

    if any(w in msg for w in ["uptime", "how long", "running for"]):
        results.append(get_uptime())

    if any(w in msg for w in ["what apps", "open apps", "running apps"]):
        results.append(get_running_apps())

    if any(w in msg for w in ["network speed", "internet speed", "ping"]):
        results.append(get_network_speed())

    if results:
        seen = set()
        unique = []
        for r in results:
            if r not in seen:
                seen.add(r)
                unique.append(r)
        return "\n".join(unique)

    return None
