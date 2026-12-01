from tools_day_one import (
    add_calendar_event,
    add_reminder,
    cancel_screen_task,
    cancel_timer,
    close_tab,
    complete_reminder,
    control_media,
    copy_path,
    create_folder,
    create_or_edit_word_doc,
    create_or_edit_excel_doc,
    transfer_doc_to_excel,
    delete_calendar_event,
    delete_path,
    find_files,
    find_recent_files,
    get_calendar,
    get_cpu_info,
    get_current_tab,
    get_memory_info,
    get_network_speed_info,
    get_reminders,
    get_running_apps_info,
    get_storage_info,
    get_timers,
    get_uptime_info,
    get_weather,
    morning_briefing,
    move_path,
    new_tab,
    open_application,
    open_file,
    open_url,
    quick_reply,
    quit_application,
    read_group_chat,
    read_last_message,
    restart_mac,
    search_google,
    search_web,
    search_youtube,
    send_message,
    set_bluetooth,
    set_dark_mode,
    set_do_not_disturb,
    set_light,
    set_timer,
    set_volume,
    set_voice_rate,
    shutdown_mac,
    sleep_mac,
    summarize_messages,
    analyze_screen,
    take_screenshot,
    write_file,
    click_element,
    type_text,
    scroll_screen,
    press_key,
    press_hotkey,
    spotlight_search,
    get_credential,
    autofill_login,
    complete_2fa,
    watch_for,
    drag_to,
    click_accessible,
    start_monitor,
    stop_monitor,
    list_monitors,
    get_my_memories,
    perform_ui_action,
    execute_screen_task,
    chrome_click_text,
    chrome_fill_by_placeholder,
    chrome_wait_for_load,
    chrome_get_state,
    finder_navigate,
    finder_open_item,
    finder_list_items,
    settings_open_pane,
    settings_toggle_switch,
)
from accessibility import (
    list_ui_elements,
    click_button,
    click_menu_item,
    set_text_field_by_name,
    read_ui_text,
    scroll_down,
    right_click,
    double_click,
    hover,
    press_key,
    chrome_execute_js,
    chrome_fill_input,
    chrome_click_element,
    chrome_get_page_text,
    chrome_get_page_url,
)
from tools_autonomy import (
    start_autonomous_task,
    get_active_task_status,
    cancel_active_task,
    continue_active_task,
    resume_task,
    test_playwright_browser,
)


TOOL_SPECS = [
    {
        "name": "send_message",
        "description": "Send an iMessage text to a contact. Use this for requests to text, message, reply, hit someone up, send something to a person, 'get X back', 'let X know', 'tell X that', 'shoot X a message', or 'hit up X'. Examples: 'get Jake back and tell him I'm downstairs' → send_message(contact='Jake', content=\"I'm downstairs\") | 'let mom know I'm on the way' → send_message(contact='Mom', content=\"I'm on the way\").",
        "parameters": {
            "type": "object",
            "properties": {
                "contact": {"type": "string", "description": "The contact name to message."},
                "content": {"type": "string", "description": "The exact message to send."},
                "platform": {"type": "string", "enum": ["imessage"], "description": "Messaging platform."},
            },
            "required": ["contact", "content"],
            "additionalProperties": False,
        },
        "executor": send_message,
    },
    {
        "name": "quick_reply",
        "description": "Reply to the latest incoming texter, or to a specified contact if one is provided.",
        "parameters": {
            "type": "object",
            "properties": {
                "content": {"type": "string", "description": "The reply to send."},
                "contact": {"type": "string", "description": "Optional explicit contact name."},
            },
            "required": ["content"],
            "additionalProperties": False,
        },
        "executor": quick_reply,
    },
    {
        "name": "read_last_message",
        "description": "Read the most recent message from a contact, or the last thing the user sent if sent_by_me is true.",
        "parameters": {
            "type": "object",
            "properties": {
                "contact": {"type": "string"},
                "sent_by_me": {"type": "boolean", "description": "True when the user asked for the last thing they sent."},
            },
            "required": ["contact"],
            "additionalProperties": False,
        },
        "executor": read_last_message,
    },
    {
        "name": "summarize_messages",
        "description": "Summarize a DM conversation with a contact. Use when the user says 'summarize my conversation with X', 'what did X and I talk about', 'recap my chat with X', 'what's been going on with X', 'catch me up on my messages with X'.",
        "parameters": {
            "type": "object",
            "properties": {
                "contact": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100},
            },
            "required": ["contact"],
            "additionalProperties": False,
        },
        "executor": summarize_messages,
    },
    {
        "name": "read_group_chat",
        "description": "Read a named iMessage group chat transcript for today, yesterday, or the past week.",
        "parameters": {
            "type": "object",
            "properties": {
                "chat_name": {"type": "string"},
                "period": {"type": "string", "enum": ["today", "yesterday", "week"]},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100},
            },
            "required": ["chat_name"],
            "additionalProperties": False,
        },
        "executor": read_group_chat,
    },
    {
        "name": "get_calendar",
        "description": "Read calendar events for today, tomorrow, next event, upcoming week, or a specific custom date range.",
        "parameters": {
            "type": "object",
            "properties": {
                "timeframe": {"type": "string", "enum": ["today", "tomorrow", "next_event", "upcoming", "range"]},
                "start_date": {"type": "string", "description": "YYYY-MM-DD for range queries."},
                "end_date": {"type": "string", "description": "YYYY-MM-DD for range queries."},
                "keyword": {"type": "string", "description": "Optional event keyword filter."},
            },
            "required": ["timeframe"],
            "additionalProperties": False,
        },
        "executor": get_calendar,
    },
    {
        "name": "add_calendar_event",
        "description": "Create a new calendar event. Use for 'add to my calendar', 'schedule', 'put on my calendar', 'block off time', or 'create an event'. Extract: title (clean event name from context), date (parse 'tomorrow', 'next Monday', 'April 20' → 'Month DD, YYYY'), time (parse '7pm', '7 in the morning' → 'H:MM AM/PM'), duration (default 60 min if not mentioned). Do NOT use to read events — use get_calendar. Do NOT use for personal reminders without attendees — use add_reminder. Example: 'add dinner with Omar tomorrow at 7' → add_calendar_event(title='Dinner with Omar', date='April 16, 2026', time='7:00 PM')",
        "parameters": {
            "type": "object",
            "properties": {
                "title": {"type": "string"},
                "date": {"type": "string", "description": "Month DD, YYYY"},
                "time": {"type": "string", "description": "H:MM AM/PM"},
                "duration_minutes": {"type": "integer", "minimum": 1, "maximum": 1440},
                "calendar": {"type": "string"},
            },
            "required": ["title", "date"],
            "additionalProperties": False,
        },
        "executor": add_calendar_event,
    },
    {
        "name": "delete_calendar_event",
        "description": "Delete a calendar event by title match.",
        "parameters": {
            "type": "object",
            "properties": {
                "title": {"type": "string"},
            },
            "required": ["title"],
            "additionalProperties": False,
        },
        "executor": delete_calendar_event,
    },
    {
        "name": "get_reminders",
        "description": "List pending reminders, optionally limited to a time window in hours.",
        "parameters": {
            "type": "object",
            "properties": {
                "window_hours": {"type": "number", "minimum": 0},
            },
            "additionalProperties": False,
        },
        "executor": get_reminders,
    },
    {
        "name": "add_reminder",
        "description": "Create a reminder in the Reminders app. Use for 'remind me', 'set a reminder', 'don't let me forget', 'I need to be reminded', 'remind me before X', 'add a reminder to do X'. Extract: title (the thing to remember — concise), date (parse natural dates → 'Month DD, YYYY'), time (parse natural language → 'H:MM AM/PM'). Preserve the user's reminder wording as closely as possible instead of rewriting it — if they say 'recreate it' or 'turn it off', keep that phrasing in the title. When time is ambiguous (e.g. 'at 8'), default to AM for morning context, PM for evening context. Do NOT use for calendar events involving other people or meetings — use add_calendar_event. Do NOT use to list existing reminders — use get_reminders. Do NOT call get_calendar when the user says 'remind me' — they want a reminder created, not a calendar lookup. Example: 'remind me to call the dentist tomorrow at 10' → add_reminder(title='Call the dentist', date='April 16, 2026', time='10:00 AM') | 'delete X and remind me tomorrow to recreate it' → add_reminder(title='recreate it', date='April 16, 2026') | 'set do not disturb and remind me at 8 to turn it off' → add_reminder(title='turn it off', time='8:00 PM') | 'add dinner to the calendar' → add_calendar_event, not this tool",
        "parameters": {
            "type": "object",
            "properties": {
                "title": {"type": "string"},
                "date": {"type": "string", "description": "Month DD, YYYY"},
                "time": {"type": "string", "description": "H:MM AM/PM"},
                "list_name": {"type": "string"},
            },
            "required": ["title"],
            "additionalProperties": False,
        },
        "executor": add_reminder,
    },
    {
        "name": "complete_reminder",
        "description": "Mark a reminder complete by title match.",
        "parameters": {
            "type": "object",
            "properties": {"title": {"type": "string"}},
            "required": ["title"],
            "additionalProperties": False,
        },
        "executor": complete_reminder,
    },
    {
        "name": "set_light",
        "description": "Set the room light color and/or brightness. Pass color and brightness separately when both are requested (e.g. 'red bright' → color='red', brightness='bright'). Pass only one if only one is requested.",
        "parameters": {
            "type": "object",
            "properties": {
                "preset": {"type": "string", "enum": ["on", "off", "dim", "medium", "bright", "red", "orange", "yellow", "green", "teal", "blue", "purple", "pink", "white", "normal"], "description": "Color or on/off/brightness preset. If user specifies both a color AND a brightness, put the color here."},
                "brightness": {"type": "string", "enum": ["dim", "medium", "bright"], "description": "Brightness level — only set this when user explicitly specifies both a color AND a brightness level together."},
            },
            "required": ["preset"],
            "additionalProperties": False,
        },
        "executor": set_light,
    },
    {
        "name": "search_web",
        "description": "Run a live web search and return results for Iris to synthesize. Use for any real-time information: news, headlines, sports scores, stock prices, current events, recent releases, live status updates, or anything requiring freshness the model cannot know. Do NOT use for weather — always prefer get_weather for that. Do NOT use when the user explicitly says 'search Google' — use search_google (which opens Chrome). Do NOT use for YouTube searches — use search_youtube. Examples: 'Apple stock news' → search_web | 'who won the Lions game' → search_web | 'what's the weather' → get_weather, not this tool",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
        "executor": search_web,
    },
    {
        "name": "get_weather",
        "description": "Fetch live weather data for a city or region. Use for any weather question: 'what's the weather', 'what's the vibe outside', 'should I bring a jacket', 'how cold is it in X', 'is it raining', 'how's the weather'. If no location is given, default to Lansing, Michigan. Always prefer this over search_web for weather — never use search_web for weather. Do NOT use for news or current events. Examples: 'what's the weather in Detroit' → get_weather(location='Detroit, Michigan') | 'what's the vibe outside' → get_weather() | 'Apple stock price' → search_web, not this tool",
        "parameters": {
            "type": "object",
            "properties": {
                "location": {"type": "string", "description": "City and state or region."},
            },
            "additionalProperties": False,
        },
        "executor": get_weather,
    },
    {
        "name": "morning_briefing",
        "description": "Generate the full daily briefing with weather, calendar, reminders, and news.",
        "parameters": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        "executor": morning_briefing,
    },
    {
        "name": "open_url",
        "description": "Navigate to a website or web app in Chrome for simple one-step navigation only. Use when the user just wants to open or go to a site: 'open YouTube', 'go to GitHub', 'take me to Gmail', 'pull up Reddit', 'open twitter'. Infer the URL from a site name when possible. Do NOT use for launching native Mac apps like Chrome, Finder, Spotify, or Messages — use open_application for those. Do NOT use when opening the site is only the first step of a larger workflow like finding something, searching within the site, clicking through pages, logging in, filling forms, or submitting content — use start_autonomous_task for those multi-step web goals. Do NOT use when the user wants to summarize or analyze a URL without navigating to it. URL mappings to use exactly: Gmail → https://mail.google.com | YouTube → https://youtube.com | GitHub → https://github.com | Reddit → https://reddit.com | Twitter/X → https://x.com | Google Docs → https://docs.google.com | Google Drive → https://drive.google.com. Examples: 'open YouTube' → open_url(url='https://youtube.com') | 'pull up Gmail' → open_url(url='https://mail.google.com') | 'go to github.com' → open_url(url='https://github.com') | 'go to github.com and find trending Python repos' → start_autonomous_task, not this tool | 'open Chrome' → open_application, not this tool",
        "parameters": {
            "type": "object",
            "properties": {"url": {"type": "string"}},
            "required": ["url"],
            "additionalProperties": False,
        },
        "executor": open_url,
    },
    {
        "name": "search_google",
        "description": "Open a Google search results page for the given query in Chrome. Use when the user explicitly says 'search Google for X', 'Google X for me', 'look it up on Google', or 'Google search X'. Do NOT use for general live data lookups where results are returned to Iris — use search_web for that (search_web fetches and returns data; this tool opens Chrome). Do NOT use for YouTube searches — use search_youtube. Examples: 'search Google for best sushi in Detroit' → search_google(query='best sushi in Detroit') | 'Google the Lions score' → search_google | 'what's the weather' → get_weather, not this tool",
        "parameters": {
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "required": ["query"],
            "additionalProperties": False,
        },
        "executor": search_google,
    },
    {
        "name": "search_youtube",
        "description": "Open a YouTube search results page for the given query.",
        "parameters": {
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "required": ["query"],
            "additionalProperties": False,
        },
        "executor": search_youtube,
    },
    {
        "name": "new_tab",
        "description": "Open a new Chrome tab, optionally to a URL.",
        "parameters": {
            "type": "object",
            "properties": {"url": {"type": "string"}},
            "additionalProperties": False,
        },
        "executor": new_tab,
    },
    {
        "name": "close_tab",
        "description": "Close the current Chrome tab. Use when the user says 'close this tab', 'exit YouTube', 'close the browser tab', or similar. Do NOT just say the tab was closed — call this tool.",
        "parameters": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        "executor": close_tab,
    },
    {
        "name": "get_current_tab",
        "description": "Get the title and URL of the current Chrome tab.",
        "parameters": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        "executor": get_current_tab,
    },
    {
        "name": "find_files",
        "description": "Search for files or folders by name using Spotlight and return matching paths. Use when the user wants to locate a file without necessarily opening it: 'find my resume', 'where is the taxes file', 'look for budget.xlsx', 'search for files named X'. Do NOT use when the user says 'open' a file — use open_file for that. When user says 'find X and open it', call BOTH find_files AND open_file in the same response. Argument rules: query is the filename or keyword to search; location defaults to ~ (home) — specify a subdirectory if the user names one. Examples: 'find my resume' → find_files(query='resume') | 'where is the project folder' → find_files(query='project') | 'open my resume' → open_file, not this tool",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "location": {"type": "string"},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
        "executor": find_files,
    },
    {
        "name": "find_recent_files",
        "description": "List recent files in a location, optionally filtered by extension. When the user says 'find recent X files and open the newest one', call BOTH find_recent_files AND open_file in the same response. Do NOT wait for find_recent_files to complete — call both simultaneously.",
        "parameters": {
            "type": "object",
            "properties": {
                "extension": {"type": "string"},
                "location": {"type": "string"},
            },
            "additionalProperties": False,
        },
        "executor": find_recent_files,
    },
    {
        "name": "open_file",
        "description": "Open a file in its default macOS app using its full path or the Spotlight best match for a name. Use when the user says 'open', 'launch', or 'show me' a specific file. Also use after locating a file when the user wants to open it. Do NOT use just to search for a file's location — use find_files for that. Do NOT use for creating or writing new files — use write_file or create_folder. When the user says 'take a screenshot and open my resume', call BOTH take_screenshot AND open_file together. Examples: 'open my resume' → open_file(path='resume') | 'open the budget spreadsheet' → open_file(path='budget') | 'find my resume' → find_files, not this tool",
        "parameters": {
            "type": "object",
            "properties": {"path": {"type": "string"}},
            "required": ["path"],
            "additionalProperties": False,
        },
        "executor": open_file,
    },
    {
        "name": "create_folder",
        "description": "Create a folder inside the user's home directory or /tmp. When the user says 'make a folder and put/drop/write something in it', call BOTH create_folder AND write_file in the same response.",
        "parameters": {
            "type": "object",
            "properties": {"path": {"type": "string"}},
            "required": ["path"],
            "additionalProperties": False,
        },
        "executor": create_folder,
    },
    {
        "name": "write_file",
        "description": "Write text content to a file inside the user's home directory or /tmp.",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "content": {"type": "string"},
            },
            "required": ["path", "content"],
            "additionalProperties": False,
        },
        "executor": write_file,
    },
    {
        "name": "create_or_edit_word_doc",
        "description": "Create a new Word document with generated content, or edit an existing one. Use when the user asks to write, draft, or create a Word/Office document, OR when they ask to edit, reorganize, rewrite, or update an existing document. Always prefer this over screen automation for anything Word-related.",
        "parameters": {
            "type": "object",
            "properties": {
                "instruction": {
                    "type": "string",
                    "description": "What to write (for new docs) or how to edit (for existing docs). E.g. 'write a short story about a dog' or 'reorganize everything so it flows better'"
                },
                "filename": {
                    "type": "string",
                    "description": "Optional. Name or partial name of an existing file to edit. Leave null for new documents."
                }
            },
            "required": ["instruction"]
        },
        "executor": create_or_edit_word_doc,
    },
    {
        "name": "create_or_edit_excel_doc",
        "description": "Create a new Excel spreadsheet with structured data, or edit an existing one. Use when the user asks to create, write, or build a spreadsheet or Excel file, OR when they ask to edit, update, or reorganize an existing Excel file. Always prefer this over screen automation for anything Excel-related.",
        "parameters": {
            "type": "object",
            "properties": {
                "instruction": {
                    "type": "string",
                    "description": "What to create (e.g. 'a monthly budget with income and expenses') or how to edit (e.g. 'sort by revenue descending')"
                },
                "filename": {
                    "type": "string",
                    "description": "Optional. Name or partial name of an existing Excel file to edit. Omit for new files."
                }
            },
            "required": ["instruction"]
        },
        "executor": create_or_edit_excel_doc,
    },
    {
        "name": "transfer_doc_to_excel",
        "description": "Read an existing document (Word, text, CSV) and transfer its data into a structured Excel spreadsheet. Use when the user says things like 'put this document into Excel', 'transfer my revenue doc to a spreadsheet', 'take my notes and make an Excel sheet', or 'convert this to Excel'. The tool reads the source document, uses AI to extract structured data, and writes it into a properly formatted .xlsx file with headers and rows.",
        "parameters": {
            "type": "object",
            "properties": {
                "source_filename": {
                    "type": "string",
                    "description": "Name or partial name of the source document to read from (e.g. 'revenue', 'daily notes', 'budget doc')"
                },
                "instruction": {
                    "type": "string",
                    "description": "How to structure the Excel sheet (e.g. 'separate by day and revenue', 'one row per item with name and price')"
                }
            },
            "required": ["source_filename", "instruction"]
        },
        "executor": transfer_doc_to_excel,
    },
    {
        "name": "move_path",
        "description": "Move a file or folder to a new path.",
        "parameters": {
            "type": "object",
            "properties": {
                "source": {"type": "string"},
                "destination": {"type": "string"},
            },
            "required": ["source", "destination"],
            "additionalProperties": False,
        },
        "executor": move_path,
    },
    {
        "name": "copy_path",
        "description": "Copy a file or folder to a new path.",
        "parameters": {
            "type": "object",
            "properties": {
                "source": {"type": "string"},
                "destination": {"type": "string"},
            },
            "required": ["source", "destination"],
            "additionalProperties": False,
        },
        "executor": copy_path,
    },
    {
        "name": "delete_path",
        "description": "Delete a file or folder inside the user's home directory or /tmp. When the user says 'delete X and remind me to Y', call BOTH delete_path AND add_reminder in the same response.",
        "parameters": {
            "type": "object",
            "properties": {"path": {"type": "string"}},
            "required": ["path"],
            "additionalProperties": False,
        },
        "executor": delete_path,
    },
    {
        "name": "get_storage",
        "description": "Get storage usage for the Mac.",
        "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        "executor": get_storage_info,
    },
    {
        "name": "get_memory",
        "description": "Get memory pressure and top memory-consuming apps.",
        "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        "executor": get_memory_info,
    },
    {
        "name": "get_cpu",
        "description": "Get top CPU-consuming processes.",
        "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        "executor": get_cpu_info,
    },
    {
        "name": "get_uptime",
        "description": "Get how long the Mac has been running.",
        "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        "executor": get_uptime_info,
    },
    {
        "name": "get_running_apps",
        "description": "Get the currently open applications.",
        "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        "executor": get_running_apps_info,
    },
    {
        "name": "get_network_speed",
        "description": "Get current network link speed or average ping.",
        "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        "executor": get_network_speed_info,
    },
    {
        "name": "analyze_screen",
        "description": "Look at and describe what is currently on the user's screen using vision AI. Use this for any request to look at, read, describe, or analyze the screen — e.g. 'look at my screen', 'what am I looking at', 'what's on my screen', 'show me what I'm looking at', 'read my screen', 'what does this say', 'what is this', 'describe what I'm seeing', 'can you see this'. Do NOT use take_screenshot for these requests. When user says 'take a screenshot and tell me what's on my screen' — call BOTH take_screenshot AND analyze_screen.",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "What the user wants to know about the screen"},
            },
            "additionalProperties": False,
        },
        "executor": analyze_screen,
        "response_mode": "direct",
    },
    {
        "name": "take_screenshot",
        "description": "Save a screenshot file to Desktop, Downloads, or a custom path. Use ONLY when the user explicitly asks to save or capture a screenshot as a file. Do NOT use for 'look at my screen' or screen analysis — use analyze_screen for that. When user says 'take a screenshot and open X' or 'screenshot and do Y', call BOTH take_screenshot AND the second tool in the same response.",
        "parameters": {
            "type": "object",
            "properties": {"destination": {"type": "string"}},
            "additionalProperties": False,
        },
        "executor": take_screenshot,
    },
    {
        "name": "open_application",
        "description": "Open or bring to front any macOS application by name — browsers (Chrome, Safari, Firefox), media (Spotify, VLC, Apple Music), productivity (VS Code, Slack, Notion, Xcode, Figma), and system apps (Finder, Messages, Mail, Terminal, Calendar, Notes). Use for 'open', 'launch', 'start', or 'pull up' an app. Do NOT use for navigating to websites — use open_url. Do NOT use for YouTube or Google searches — use search_youtube or search_google. Examples: 'open Spotify' → open_application(name='Spotify') | 'launch Finder' → open_application(name='Finder') | 'open Chrome' → open_application(name='Google Chrome') | 'open youtube.com' → open_url, not this tool",
        "parameters": {
            "type": "object",
            "properties": {"name": {"type": "string"}},
            "required": ["name"],
            "additionalProperties": False,
        },
        "executor": open_application,
    },
    {
        "name": "quit_application",
        "description": "Quit a macOS application by name. Use when the user says 'quit', 'close', or 'exit' a specific app. Do NOT just say the app was closed — call this tool.",
        "parameters": {
            "type": "object",
            "properties": {"name": {"type": "string"}},
            "required": ["name"],
            "additionalProperties": False,
        },
        "executor": quit_application,
    },
    {
        "name": "control_media",
        "description": "Control Apple Music playback. Use for play, pause, skip, go back, shuffle, or checking what's playing. Covers slangy requests — map these: 'kill the music' / 'stop the music' / 'pause it' → pause; 'skip' / 'next song' / 'next track' → next; 'go back' / 'previous song' → previous; 'what's playing' / 'what song is this' / 'what's this song' → current_track; 'shuffle' / 'shuffle it' → shuffle. Do NOT use for volume — use set_volume. Do NOT use for opening Spotify — use open_application. Examples: 'kill the music' → control_media(action='pause') | 'next track' → control_media(action='next') | 'what's playing' → control_media(action='current_track') | 'turn down the volume' → set_volume, not this tool",
        "parameters": {
            "type": "object",
            "properties": {"action": {"type": "string", "enum": ["play", "pause", "next", "previous", "current_track", "shuffle"]}},
            "required": ["action"],
            "additionalProperties": False,
        },
        "executor": control_media,
    },
    {
        "name": "set_volume",
        "description": "Change the system output volume or mute/unmute audio. Use for any request to raise, lower, set, crank, or mute volume. Do NOT just say the volume was changed — call this tool with the exact level (0-100), a delta, or mute=true/false.",
        "parameters": {
            "type": "object",
            "properties": {
                "level": {"type": "integer", "minimum": 0, "maximum": 100},
                "delta": {"type": "integer", "minimum": -100, "maximum": 100},
                "mute": {"type": "boolean"},
            },
            "additionalProperties": False,
        },
        "executor": set_volume,
    },
    {
        "name": "set_dark_mode",
        "description": "Enable or disable macOS dark mode. Use for any request to turn dark mode on or off, switch appearance, or toggle light/dark. Do NOT just say it was done — call this tool with enabled=true or enabled=false.",
        "parameters": {
            "type": "object",
            "properties": {"enabled": {"type": "boolean"}},
            "required": ["enabled"],
            "additionalProperties": False,
        },
        "executor": set_dark_mode,
    },
    {
        "name": "set_do_not_disturb",
        "description": "Enable or disable Do Not Disturb / Focus mode. Use when the user says 'turn on do not disturb', 'enable DND', 'turn off DND', 'focus mode on/off', 'kill the distractions', 'don't disturb me', 'I need to focus', or similar. Do NOT just say it was done — call this tool. When user says 'set do not disturb and remind me at X to turn it off', call BOTH set_do_not_disturb AND add_reminder in the same response.",
        "parameters": {
            "type": "object",
            "properties": {"enabled": {"type": "boolean"}},
            "required": ["enabled"],
            "additionalProperties": False,
        },
        "executor": set_do_not_disturb,
    },
    {
        "name": "set_bluetooth",
        "description": "Enable or disable Bluetooth. Requires blueutil on the Mac.",
        "parameters": {
            "type": "object",
            "properties": {"enabled": {"type": "boolean"}},
            "required": ["enabled"],
            "additionalProperties": False,
        },
        "executor": set_bluetooth,
    },
    {
        "name": "sleep_mac",
        "description": "Put the Mac to sleep.",
        "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        "executor": sleep_mac,
    },
    {
        "name": "restart_mac",
        "description": "Restart the Mac.",
        "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        "executor": restart_mac,
    },
    {
        "name": "shutdown_mac",
        "description": "Shut down the Mac.",
        "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        "executor": shutdown_mac,
    },
    {
        "name": "set_timer",
        "description": "Set a countdown timer. When it expires Iris speaks aloud. Use for 'set a timer for X minutes', 'remind me in X minutes', 'timer for X'.",
        "executor": set_timer,
        "parameters": {
            "type": "object",
            "properties": {
                "duration_minutes": {
                    "type": "number",
                    "description": "Duration in minutes (can be fractional, e.g. 1.5 for 90 seconds)"
                },
                "duration_seconds": {
                    "type": "number",
                    "description": "Additional seconds to add to duration_minutes"
                },
                "label": {
                    "type": "string",
                    "description": "Optional label for the timer, e.g. 'pasta', 'laundry'"
                }
            },
            "required": []
        }
    },
    {
        "name": "cancel_timer",
        "description": "Cancel an active timer. Pass label to cancel a specific one, or leave empty to cancel all.",
        "executor": cancel_timer,
        "parameters": {
            "type": "object",
            "properties": {
                "label": {
                    "type": "string",
                    "description": "Label or partial name of the timer to cancel. Leave empty to cancel all timers."
                }
            },
            "required": []
        }
    },
    {
        "name": "get_timers",
        "description": "Check how much time is left on active timers. Use for 'how much time is left', 'what timers do I have'.",
        "executor": get_timers,
        "parameters": {
            "type": "object",
            "properties": {},
            "required": []
        }
    },
    {
        "name": "set_voice_rate",
        "description": "Adjust Iris's speech speed.",
        "parameters": {
            "type": "object",
            "properties": {"mode": {"type": "string", "enum": ["faster", "fast", "slower", "slow", "normal", "default"]}},
            "required": ["mode"],
            "additionalProperties": False,
        },
        "executor": set_voice_rate,
    },
    {
        "name": "click_element",
        "description": "Click a UI element on screen described in plain English. Use when user says 'click X', 'tap X', 'open the X', 'select X', 'click on the email from X', 'click the X row', 'click the message from X'. For Chrome browser tasks, prefer chrome_click_element (DOM selector) over this tool when the selector is known. For native macOS apps with known button names, prefer click_button (Accessibility API) over this tool. Use this tool as a fallback when DOM/AX methods are unavailable or the element cannot be reliably targeted by name/selector. Do NOT use open_url for clicking something already on screen — use this tool. Examples: 'click the email from Discover Card' → click_element(description='Discover Card email row') | 'click the submit button' → click_element(description='submit button') | 'click the search bar' → click_element(description='search bar'). Requires Accessibility permission.",
        "parameters": {
            "type": "object",
            "properties": {"description": {"type": "string"}},
            "required": ["description"],
            "additionalProperties": False,
        },
        "executor": click_element,
    },
    {
        "name": "type_text",
        "description": "Type text at the current cursor position. Use after clicking an input field. For native macOS apps with known field descriptions, prefer set_text_field_by_name (Accessibility API) over this tool. For Chrome forms with known selectors, prefer chrome_fill_input (DOM) over this tool. Use this tool as a fallback when field names/selectors are unknown. Arg: text (what to type).",
        "parameters": {
            "type": "object",
            "properties": {"text": {"type": "string"}},
            "required": ["text"],
            "additionalProperties": False,
        },
        "executor": type_text,
    },
    {
        "name": "scroll_screen",
        "description": "Scroll the screen in a direction. For native macOS apps, prefer scroll_down (Accessibility API) over this tool when possible. Use this tool for general screen scrolling or when Accessibility is unavailable. Args: direction (up/down/left/right), amount (scroll clicks — default 10 for a normal scroll, use 20 for 'scroll a lot' or 'scroll to the bottom', use 5 for 'scroll a little').",
        "parameters": {
            "type": "object",
            "properties": {
                "direction": {"type": "string", "enum": ["up", "down", "left", "right"]},
                "amount": {"type": "integer", "minimum": 1, "maximum": 50},
            },
            "required": ["direction"],
            "additionalProperties": False,
        },
        "executor": scroll_screen,
    },
    {
        "name": "press_key",
        "description": "Press a keyboard key. Use for enter, tab, escape, space, or arrow keys. Arg: key.",
        "parameters": {
            "type": "object",
            "properties": {"key": {"type": "string"}},
            "required": ["key"],
            "additionalProperties": False,
        },
        "executor": press_key,
    },
    {
        "name": "get_credential",
        "description": "Look up saved credentials for a service from macOS Keychain. Use ONLY to check whether credentials exist — do NOT use this to actually log into a web service (use start_autonomous_task for that). Returns username only — never exposes password directly. Arg: service (domain like 'github.com' or app name).",
        "parameters": {
            "type": "object",
            "properties": {"service": {"type": "string"}},
            "required": ["service"],
            "additionalProperties": False,
        },
        "executor": get_credential,
    },
    {
        "name": "autofill_login",
        "description": "Vision-based login for native macOS apps using screen automation. Use ONLY for desktop apps (not websites). For web logins like D2L, Gmail, GitHub — use start_autonomous_task instead, which handles browser navigation and SSO flows reliably. Args: service (keychain service name), url (optional login page URL).",
        "parameters": {
            "type": "object",
            "properties": {
                "service": {"type": "string"},
                "url": {"type": "string"},
            },
            "required": ["service"],
            "additionalProperties": False,
        },
        "executor": autofill_login,
    },
    {
        "name": "complete_2fa",
        "description": "Enter a two-factor authentication code after a login prompt. Use when autofill_login returns a 2FA prompt and you have the code from the user. Arg: code (the numeric or alphanumeric verification code).",
        "parameters": {
            "type": "object",
            "properties": {"code": {"type": "string"}},
            "required": ["code"],
            "additionalProperties": False,
        },
        "executor": complete_2fa,
    },
    {
        "name": "watch_for",
        "description": "Watch the screen and wait until a condition becomes visible. Use for waiting for downloads to finish, pages to load, UI changes, or any screen state. Args: description (what to wait for), interval (seconds between checks, default 2), max_checks (max checks before giving up, default 10).",
        "parameters": {
            "type": "object",
            "properties": {
                "description": {"type": "string"},
                "interval": {"type": "number"},
                "max_checks": {"type": "integer"},
            },
            "required": ["description"],
            "additionalProperties": False,
        },
        "executor": watch_for,
    },
    {
        "name": "drag_to",
        "description": "Drag a UI element to another location on screen. Use for drag-and-drop operations: moving files between folders in Finder, reordering items, resizing elements. Args: from_description (element to drag), to_description (where to drag it).",
        "parameters": {
            "type": "object",
            "properties": {
                "from_description": {"type": "string"},
                "to_description": {"type": "string"},
            },
            "required": ["from_description", "to_description"],
            "additionalProperties": False,
        },
        "executor": drag_to,
    },
    {
        "name": "click_accessible",
        "description": "Click a UI element via AppleScript Accessibility API (bypass for automation-blocking apps). Use when click_element fails due to app restrictions. Args: app_name (target app), element_description (button/element text).",
        "parameters": {
            "type": "object",
            "properties": {
                "app_name": {"type": "string"},
                "element_description": {"type": "string"},
            },
            "required": ["app_name", "element_description"],
            "additionalProperties": False,
        },
        "executor": click_accessible,
    },
    {
        "name": "list_ui_elements",
        "description": "List all UI elements of a specific type in an app's front window. Use when you need to discover available buttons, text fields, or other controls. Prefer this over vision-based discovery for native apps. Args: app_name (target app), element_type (button, text field, checkbox, etc., default 'button').",
        "parameters": {
            "type": "object",
            "properties": {
                "app_name": {"type": "string"},
                "element_type": {"type": "string"},
            },
            "required": ["app_name"],
            "additionalProperties": False,
        },
        "executor": list_ui_elements,
    },
    {
        "name": "click_button",
        "description": "Click a named UI button in a native macOS app via Accessibility API. Use this for native app buttons instead of vision-based clicking when the button name is known. More reliable than pixel clicking. Args: app_name (target app), button_name (exact or partial button text).",
        "parameters": {
            "type": "object",
            "properties": {
                "app_name": {"type": "string"},
                "button_name": {"type": "string"},
            },
            "required": ["app_name", "button_name"],
            "additionalProperties": False,
        },
        "executor": click_button,
    },
    {
        "name": "click_menu_item",
        "description": "Click a menu item in a native macOS app via Accessibility API. Use for File > Save, Edit > Copy, etc. More reliable than vision-based menu clicking. Args: app_name (target app), menu_name (menu bar menu like 'File'), item_name (menu item like 'Save').",
        "parameters": {
            "type": "object",
            "properties": {
                "app_name": {"type": "string"},
                "menu_name": {"type": "string"},
                "item_name": {"type": "string"},
            },
            "required": ["app_name", "menu_name", "item_name"],
            "additionalProperties": False,
        },
        "executor": click_menu_item,
    },
    {
        "name": "set_text_field_by_name",
        "description": "Set text in a named text field in a native macOS app via Accessibility API. Use this when you know the field description (label). More reliable than vision-based field clicking. Args: app_name (target app), field_description (field label/description), text (text to enter).",
        "parameters": {
            "type": "object",
            "properties": {
                "app_name": {"type": "string"},
                "field_description": {"type": "string"},
                "text": {"type": "string"},
            },
            "required": ["app_name", "field_description", "text"],
            "additionalProperties": False,
        },
        "executor": set_text_field_by_name,
    },
    {
        "name": "read_ui_text",
        "description": "Read all visible text content from a native macOS app's front window via Accessibility API. Use this to understand what's on screen in native apps without screenshots. More reliable than OCR for native apps. Args: app_name (target app).",
        "parameters": {
            "type": "object",
            "properties": {
                "app_name": {"type": "string"},
            },
            "required": ["app_name"],
            "additionalProperties": False,
        },
        "executor": read_ui_text,
    },
    {
        "name": "scroll_down",
        "description": "Scroll down in a native macOS app via Accessibility API. Use this for native app scrolling instead of pixel-based scrolling. More reliable for scrollable native windows. Args: app_name (target app), amount (scroll amount, default 3).",
        "parameters": {
            "type": "object",
            "properties": {
                "app_name": {"type": "string"},
                "amount": {"type": "integer"},
            },
            "required": ["app_name"],
            "additionalProperties": False,
        },
        "executor": scroll_down,
    },
    {
        "name": "right_click",
        "description": "Right-click a named UI element in a native macOS app via Accessibility API. Use for context menus. More reliable than vision-based right-clicking. Args: app_name (target app), element_name (button/element text).",
        "parameters": {
            "type": "object",
            "properties": {
                "app_name": {"type": "string"},
                "element_name": {"type": "string"},
            },
            "required": ["app_name", "element_name"],
            "additionalProperties": False,
        },
        "executor": right_click,
    },
    {
        "name": "double_click",
        "description": "Double-click a named UI element in a native macOS app via Accessibility API. Use for opening files, activating items, or actions requiring double-clicks. More reliable than vision-based double-clicking. Args: app_name (target app), element_name (button/element text).",
        "parameters": {
            "type": "object",
            "properties": {
                "app_name": {"type": "string"},
                "element_name": {"type": "string"},
            },
            "required": ["app_name", "element_name"],
            "additionalProperties": False,
        },
        "executor": double_click,
    },
    {
        "name": "hover",
        "description": "Hover over a named UI element in a native macOS app via Accessibility API. Use for revealing tooltips, hover states, or context-sensitive actions. More reliable than vision-based hovering. Args: app_name (target app), element_name (button/element text).",
        "parameters": {
            "type": "object",
            "properties": {
                "app_name": {"type": "string"},
                "element_name": {"type": "string"},
            },
            "required": ["app_name", "element_name"],
            "additionalProperties": False,
        },
        "executor": hover,
    },
    {
        "name": "press_hotkey",
        "description": "Press a keyboard shortcut with modifiers via Accessibility API. Use for shortcuts like cmd+s (save), cmd+c (copy), cmd+shift+t (reopen closed tab). More reliable than simulating key presses. Args: key (single key character like 's', 'c', 't'), modifiers (list of modifiers like ['command'], ['command', 'shift'], ['option']).",
        "parameters": {
            "type": "object",
            "properties": {
                "key": {"type": "string"},
                "modifiers": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["key"],
            "additionalProperties": False,
        },
        "executor": press_hotkey,
    },
    {
        "name": "spotlight_search",
        "description": "Type a query into the currently open Spotlight search and press Return to open the top result. Only call this right after Spotlight has been opened. Args: query (what to search for, e.g. 'Terminal', 'System Preferences').",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
        "executor": spotlight_search,
    },
    {
        "name": "chrome_execute_js",
        "description": "Execute arbitrary JavaScript in the active Chrome tab. Use this for advanced browser control when other Chrome tools are insufficient. Prefer chrome_click_element and chrome_fill_input when possible. Args: script (JavaScript code to execute).",
        "parameters": {
            "type": "object",
            "properties": {
                "script": {"type": "string"},
            },
            "required": ["script"],
            "additionalProperties": False,
        },
        "executor": chrome_execute_js,
    },
    {
        "name": "chrome_fill_input",
        "description": "Fill an input field in Chrome using DOM selector and JavaScript. Use this for browser form filling instead of vision-based clicking. Much more reliable than pixel clicking. Args: selector (CSS selector like '#email' or 'input[name=\"password\"]'), value (text to enter).",
        "parameters": {
            "type": "object",
            "properties": {
                "selector": {"type": "string"},
                "value": {"type": "string"},
            },
            "required": ["selector", "value"],
            "additionalProperties": False,
        },
        "executor": chrome_fill_input,
    },
    {
        "name": "chrome_click_element",
        "description": "Click a DOM element in Chrome using CSS selector and JavaScript. Use this for browser button/link clicking instead of vision-based clicking. Much more reliable than pixel clicking. Args: selector (CSS selector like '#submit' or 'button[type=\"submit\"]').",
        "parameters": {
            "type": "object",
            "properties": {
                "selector": {"type": "string"},
            },
            "required": ["selector"],
            "additionalProperties": False,
        },
        "executor": chrome_click_element,
    },
    {
        "name": "chrome_get_page_text",
        "description": "Get visible text from the current Chrome tab using JavaScript. Use this to read page content without screenshots. More reliable than vision-based text extraction. No args.",
        "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        "executor": chrome_get_page_text,
    },
    {
        "name": "chrome_get_page_url",
        "description": "Get the current URL of the active Chrome tab. Use this to verify page state without screenshots. No args.",
        "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        "executor": chrome_get_page_url,
    },
    {
        "name": "perform_ui_action",
        "description": "Execute a UI action using an automatic strategy ladder (DOM → Accessibility → shortcuts → OCR → vision). This tool automatically chooses the best control method instead of requiring manual tool selection. Use for general UI interactions when you don't know which specific tool to use. Args: action (click, type, menu, drag, submit, verify), target (button name, selector, field description, etc.), context (optional dict with app_name, selector, text/value).",
        "parameters": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["click", "type", "menu", "drag", "submit", "verify"]},
                "target": {"type": "string"},
                "context": {"type": "object"},
            },
            "required": ["action", "target"],
            "additionalProperties": False,
        },
        "executor": perform_ui_action,
    },
    {
        "name": "cancel_screen_task",
        "description": "Cancel the currently running multi-step screen task. Use when the user says 'stop', 'cancel', 'never mind', 'abort', 'quit', or 'stop what you're doing' while execute_screen_task is active. Safe to call even if no task is running — returns a status message.",
        "parameters": {
            "type": "object",
            "properties": {},
            "required": [],
            "additionalProperties": False,
        },
        "executor": cancel_screen_task,
    },
    {
        "name": "chrome_click_text",
        "description": "Click a visible button or link in Chrome by its text label using JavaScript DOM — no CSS selector needed. Use when you can see the text on a button or link (e.g. 'Compose', 'Sign in', 'Search', 'Submit') but don't know its selector. Prefers this over click_element for Chrome pages. Args: text (the visible label of the element).",
        "parameters": {
            "type": "object",
            "properties": {"text": {"type": "string"}},
            "required": ["text"],
            "additionalProperties": False,
        },
        "executor": chrome_click_text,
    },
    {
        "name": "chrome_fill_by_placeholder",
        "description": "Fill a browser input field by its placeholder text, aria-label, or name attribute. More robust than CSS selectors when the field's exact selector is unknown. E.g. fill the field with placeholder 'Email' or 'Search'. Args: placeholder (the placeholder/label text), value (text to enter).",
        "parameters": {
            "type": "object",
            "properties": {
                "placeholder": {"type": "string"},
                "value": {"type": "string"},
            },
            "required": ["placeholder", "value"],
            "additionalProperties": False,
        },
        "executor": chrome_fill_by_placeholder,
    },
    {
        "name": "chrome_wait_for_load",
        "description": "Wait until the current Chrome tab has fully loaded. Use after navigating to a URL with open_url before clicking elements. Returns immediately if already loaded.",
        "parameters": {
            "type": "object",
            "properties": {},
            "required": [],
            "additionalProperties": False,
        },
        "executor": chrome_wait_for_load,
    },
    {
        "name": "chrome_get_state",
        "description": "Return the current Chrome tab URL, page title, and ready state. Use to confirm navigation succeeded or identify what page is open before taking action.",
        "parameters": {
            "type": "object",
            "properties": {},
            "required": [],
            "additionalProperties": False,
        },
        "executor": chrome_get_state,
    },
    {
        "name": "finder_navigate",
        "description": "Open a specific folder path in Finder. Use for 'go to ~/Downloads', 'open my Documents folder', 'navigate to /Applications'. Args: path (absolute or ~ path).",
        "parameters": {
            "type": "object",
            "properties": {"path": {"type": "string"}},
            "required": ["path"],
            "additionalProperties": False,
        },
        "executor": finder_navigate,
    },
    {
        "name": "finder_open_item",
        "description": "Open (double-click) a file or folder by name in the frontmost Finder window. Use after finder_navigate to open a specific item. Partial name match is fine. Args: name (file/folder name).",
        "parameters": {
            "type": "object",
            "properties": {"name": {"type": "string"}},
            "required": ["name"],
            "additionalProperties": False,
        },
        "executor": finder_open_item,
    },
    {
        "name": "finder_list_items",
        "description": "List all files and folders in the frontmost Finder window. Use before finder_open_item when you need to see what's available in the current directory.",
        "parameters": {
            "type": "object",
            "properties": {},
            "required": [],
            "additionalProperties": False,
        },
        "executor": finder_list_items,
    },
    {
        "name": "settings_open_pane",
        "description": "Open a specific System Settings pane directly by name. Use for 'open Bluetooth settings', 'go to Display settings', 'open Notifications', 'open Privacy & Security'. Much faster and more reliable than searching. Args: pane_name (e.g. 'Bluetooth', 'Display', 'Notifications', 'Network', 'Sound', 'Appearance', 'Battery', 'Focus', 'Privacy', 'Keyboard', 'Accessibility').",
        "parameters": {
            "type": "object",
            "properties": {"pane_name": {"type": "string"}},
            "required": ["pane_name"],
            "additionalProperties": False,
        },
        "executor": settings_open_pane,
    },
    {
        "name": "settings_toggle_switch",
        "description": "Toggle a named switch or checkbox in System Settings via Accessibility API. Use after settings_open_pane to enable or disable a specific setting. Args: label (visible text label of the switch, e.g. 'Bluetooth', 'AirDrop', 'Allow Notifications').",
        "parameters": {
            "type": "object",
            "properties": {"label": {"type": "string"}},
            "required": ["label"],
            "additionalProperties": False,
        },
        "executor": settings_toggle_switch,
    },
    {
        "name": "execute_screen_task",
        "description": "Execute a multi-step screen goal using a closed observe→act→verify→recover loop. Use when the user asks Iris to complete a sequence of UI actions on the current desktop or in a native app that spans more than one click — e.g. 'open System Settings and enable dark mode' or 'open Finder and rename this file'. Iris will automatically observe the screen, plan steps, execute them through DOM/AX/vision, verify each step, and recover from failures. Prefer this over individual screen tools for non-web UI goals that need 2 or more UI steps. For web-first browser tasks where Iris must open a site and continue autonomously inside it, prefer start_autonomous_task instead. Args: goal (full plain-English task), app_hint (optional app name like 'Chrome' or 'Finder'), max_steps (integer step budget, default 8).",
        "parameters": {
            "type": "object",
            "properties": {
                "goal": {"type": "string"},
                "app_hint": {"type": "string"},
                "max_steps": {"type": "integer"},
            },
            "required": ["goal"],
            "additionalProperties": False,
        },
        "executor": execute_screen_task,
    },
    {
        "name": "start_autonomous_task",
        "description": "Start a new autonomous multi-step task that persists across turns and restarts. Use when opening a website or web app is only the first step and Iris must continue autonomously inside it — for example navigating through pages, finding something on the site, searching within the site, logging in, filling forms, or submitting content. This is the preferred tool for multi-step web-first browser tasks like 'go to github.com and find trending Python repos', 'log into D2L, go to CSE 232, and do the homework', or 'open Gmail, compose a message to Jake, and send it'. Do NOT use this for simple one-step navigation like 'open github.com' — use open_url for that. Iris will decompose the goal into phases, execute steps autonomously, pause for approvals when needed, and resume on 'continue'. Args: goal (full task description), timeout_seconds (max execution time, default 300s), max_steps (step budget, default 50).",
        "parameters": {
            "type": "object",
            "properties": {
                "goal": {"type": "string"},
                "timeout_seconds": {"type": "number"},
                "max_steps": {"type": "integer"},
            },
            "required": ["goal"],
            "additionalProperties": False,
        },
        "executor": start_autonomous_task,
    },
    {
        "name": "get_active_task_status",
        "description": "Get the status of the currently active autonomous task. Shows goal, current phase, progress, blockers, and time remaining. Use when the user asks 'what's the task status', 'where are we', or 'what's happening with the task'.",
        "parameters": {
            "type": "object",
            "properties": {},
            "required": [],
            "additionalProperties": False,
        },
        "executor": get_active_task_status,
    },
    {
        "name": "cancel_active_task",
        "description": "Cancel the currently active autonomous task. Use when the user says 'cancel the task', 'stop', 'abort', or 'never mind'.",
        "parameters": {
            "type": "object",
            "properties": {
                "session_id": {"type": "string"},
            },
            "required": [],
            "additionalProperties": False,
        },
        "executor": cancel_active_task,
    },
    {
        "name": "continue_active_task",
        "description": "Continue or resume the currently active autonomous task. Use when the user says 'continue', 'keep going', 'proceed', or 'resume'. If task is paused for approval, this approves it.",
        "parameters": {
            "type": "object",
            "properties": {
                "note": {"type": "string"},
            },
            "required": [],
            "additionalProperties": False,
        },
        "executor": continue_active_task,
    },
    {
        "name": "resume_task",
        "description": "Resume an incomplete autonomous task session that was previously started. Use when the user says 'yes resume', 'resume it', 'continue from where I left off', or accepts a resume offer from start_autonomous_task. Optionally pass session_id to target a specific session; otherwise resumes the current active session.",
        "parameters": {
            "type": "object",
            "properties": {
                "session_id": {"type": "string"},
            },
            "required": [],
            "additionalProperties": False,
        },
        "executor": resume_task,
    },
    {
        "name": "test_playwright_browser",
        "description": "Test Playwright browser session by opening a URL in headed mode (visible browser window). Use for testing or demonstrating browser automation. Args: url (default google.com), headless (default False for visibility).",
        "parameters": {
            "type": "object",
            "properties": {
                "url": {"type": "string"},
                "headless": {"type": "boolean"},
            },
            "required": [],
            "additionalProperties": False,
        },
        "executor": test_playwright_browser,
    },
    {
        "name": "start_monitor",
        "description": "Start a background screen monitor that watches for a condition and speaks aloud when it's met. Non-blocking — Iris keeps responding while this runs. Use for 'tell me when my download finishes', 'alert me when the build is done', 'watch for X and notify me'. Args: description (what to look for on screen), message_when_met (what Iris should say when found), interval (seconds between checks, default 5), max_wait (max seconds to wait, default 300).",
        "parameters": {
            "type": "object",
            "properties": {
                "description": {"type": "string"},
                "message_when_met": {"type": "string"},
                "interval": {"type": "number"},
                "max_wait": {"type": "number"},
            },
            "required": ["description", "message_when_met"],
            "additionalProperties": False,
        },
        "executor": start_monitor,
    },
    {
        "name": "stop_monitor",
        "description": "Stop all active background screen monitors immediately.",
        "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        "executor": stop_monitor,
    },
    {
        "name": "list_monitors",
        "description": "List all active background screen monitors that are currently running. Use when user asks 'what are you watching', 'what monitors are running', 'are you still watching X'.",
        "parameters": {"type": "object", "properties": {}, "required": [], "additionalProperties": False},
        "executor": list_monitors,
    },
    {
        "name": "get_my_memories",
        "description": "Show everything Iris currently remembers about the user — saved facts and how many conversation exchanges are stored. Use when user asks 'what do you remember about me', 'what do you know about me', 'show me my memory', 'what have you saved'.",
        "parameters": {"type": "object", "properties": {}, "required": [], "additionalProperties": False},
        "executor": get_my_memories,
    },
]


_DIRECT_RESPONSE_TOOLS = {
    "send_message",
    "quick_reply",
    "read_last_message",
    "add_calendar_event",
    "delete_calendar_event",
    "add_reminder",
    "complete_reminder",
    "set_light",
    "morning_briefing",
    "open_url",
    "search_google",
    "search_youtube",
    "new_tab",
    "close_tab",
    "open_file",
    "create_folder",
    "write_file",
    "move_path",
    "copy_path",
    "delete_path",
    "analyze_screen",
    "take_screenshot",
    "open_application",
    "quit_application",
    "control_media",
    "set_volume",
    "set_dark_mode",
    "set_do_not_disturb",
    "set_bluetooth",
    "sleep_mac",
    "restart_mac",
    "shutdown_mac",
    "set_voice_rate",
    "click_element",
    "type_text",
    "scroll_screen",
    "press_key",
    "get_credential",
    "autofill_login",
    "complete_2fa",
    "watch_for",
    "drag_to",
    "click_accessible",
    "start_monitor",
    "stop_monitor",
    "list_monitors",
    "get_my_memories",
    "list_ui_elements",
    "click_button",
    "click_menu_item",
    "set_text_field_by_name",
    "read_ui_text",
    "scroll_down",
    "right_click",
    "double_click",
    "hover",
    "press_hotkey",
    "spotlight_search",
    "chrome_execute_js",
    "chrome_fill_input",
    "chrome_click_element",
    "chrome_get_page_text",
    "chrome_get_page_url",
    "perform_ui_action",
    "execute_screen_task",
    "start_autonomous_task",
    "get_active_task_status",
    "cancel_active_task",
    "continue_active_task",
    "resume_task",
    "test_playwright_browser",
    "chrome_click_text",
    "chrome_fill_by_placeholder",
    "chrome_wait_for_load",
    "chrome_get_state",
    "finder_navigate",
    "finder_open_item",
    "finder_list_items",
    "settings_open_pane",
    "settings_toggle_switch",
    "cancel_screen_task",
}

for spec in TOOL_SPECS:
    spec["response_mode"] = "direct" if spec["name"] in _DIRECT_RESPONSE_TOOLS else "llm"

_TOOL_SPEC_BY_NAME = {spec["name"]: spec for spec in TOOL_SPECS}
_TOOL_EXECUTORS = {spec["name"]: spec["executor"] for spec in TOOL_SPECS}


def get_tool_definitions():
    return [
        {
            "type": "function",
            "function": {
                "name": spec["name"],
                "description": spec["description"],
                "parameters": spec["parameters"],
            },
        }
        for spec in TOOL_SPECS
    ]


def get_tool_executor(name):
    return _TOOL_EXECUTORS.get(name)


def get_tool_names():
    return list(_TOOL_EXECUTORS.keys())


def has_tool(name):
    return name in _TOOL_EXECUTORS


def get_tool_spec(name):
    return _TOOL_SPEC_BY_NAME.get(name)


def get_tool_response_mode(name):
    spec = get_tool_spec(name)
    if not spec:
        return "llm"
    return spec.get("response_mode", "llm")
