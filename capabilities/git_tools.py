import os

from capabilities.common import run_terminal


GIT_SEARCH_DIRS = [
    "~/Desktop/IrisOS",
    "~/Desktop",
    "~/Documents",
    "~/Projects",
]


def find_git_repo(hint=None):
    """Find a git repo matching an optional name hint."""
    if hint:
        for base in GIT_SEARCH_DIRS:
            path = os.path.expanduser(f"{base}/{hint}")
            if os.path.exists(f"{path}/.git"):
                return path
    iris_path = os.path.expanduser("~/Desktop/IrisOS")
    if os.path.exists(f"{iris_path}/.git"):
        return iris_path
    return None


def git_status(repo_path):
    result = run_terminal(f"git -C {repo_path} status --short")
    branch = run_terminal(f"git -C {repo_path} branch --show-current")
    if not result:
        return f"On branch {branch} — working tree clean."
    return f"On branch {branch}.\nChanges:\n{result}"


def git_log(repo_path, n=5):
    result = run_terminal(f"git -C {repo_path} log --oneline -{n}")
    return result if result else "No commits found."


def git_diff(repo_path):
    result = run_terminal(f"git -C {repo_path} diff --stat")
    return result if result else "No uncommitted changes."


GIT_KEYWORDS = [
    "git",
    "git status",
    "what changed",
    "last commit",
    "recent commit",
    "what did i commit",
    "commit history",
    "branch",
    "working tree",
    "what's different",
    "changes in",
    "uncommitted",
]


def git_action(user_message):
    msg = user_message.lower()
    if not any(kw in msg for kw in GIT_KEYWORDS):
        return None

    project = None
    for base in [os.path.expanduser(d) for d in GIT_SEARCH_DIRS]:
        if os.path.exists(base):
            for name in os.listdir(base):
                if name.lower() in msg and os.path.exists(f"{base}/{name}/.git"):
                    project = f"{base}/{name}"
                    break

    repo = project or find_git_repo()
    if not repo:
        return "Couldn't find a git repository."

    repo_name = os.path.basename(repo)

    if any(w in msg for w in ["log", "history", "commits", "last commit", "recent commit", "what did i commit"]):
        return f"Recent commits in {repo_name}:\n{git_log(repo)}"

    if any(w in msg for w in ["diff", "what changed", "what's different", "changes"]):
        return f"Changes in {repo_name}:\n{git_diff(repo)}"

    return f"Git status for {repo_name}:\n{git_status(repo)}"
