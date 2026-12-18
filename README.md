# Buxfer MCP Server

A Model Context Protocol (MCP) server for managing [Buxfer](https://www.buxfer.com/) transactions and accounts. This server allows Claude to interact with your financial data securely, enabling you to add transactions, check balances, and analyze spending using natural language.

## Features

- **Add Transactions**: Record expenses, income, transfers, and loans.
- **Edit Transactions**: Update the description, amount, account, date, tags, type, or status of an existing transaction.
- **List Accounts**: View all your Buxfer accounts with current balances and sync status.
- **List Transactions**: Query your transaction history with powerful filters (date, tag, account, status).
- **List Budgets & Tags**: View your budgets and transaction tags.
- **List Rules**: Read your Buxfer auto-categorisation rules (filters and actions), optionally searching by supplier or tag.
- **Transaction Details**: Add each transaction's memo, currency, split and attachment flags to a listing.
- **Website Sign-in**: Claude can open a Buxfer sign-in window for you; you sign in yourself and the session is kept in your OS keychain.
- **Raw Output**: Get the unmodified Buxfer JSON for transactions, with every field.
- **Secure Authentication**: The API token and website session are kept in the OS keychain (macOS Keychain, Windows Credential Manager, Linux Secret Service), with environment variables as a fallback. The server never handles your password.

## Prerequisites

- **Python 3.11+**: [Get Python](https://www.python.org/downloads/)
- **Buxfer Account**
- **Claude Desktop**: the [Claude Desktop app](https://claude.ai/download)
- **An OS keychain** (recommended): macOS Keychain, Windows Credential Manager, or a Linux Secret Service such as GNOME Keyring or KWallet. Without one, credentials go in the Claude config as plain text.

## Installation

### 1. Install the server

```bash
git clone https://github.com/spurkis/buxfer.git
cd buxfer
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/playwright install chromium
```

The last line installs the browser used for website sign-in (step 5). It is recommended even if you have Chrome or Brave: Playwright's Chromium never tries to update itself, which macOS may block with a "python3 was prevented from modifying apps" notice.

### 2. Get your Buxfer API token

Buxfer only issues an API token in exchange for your email and password. This command asks for the password without showing it or saving it in your shell history:

```bash
read -rsp "Buxfer password: " BUXFER_PASSWORD; echo
curl -s -X POST https://www.buxfer.com/api/login \
  --data-urlencode "email=YOUR_EMAIL" \
  --data-urlencode "password=$BUXFER_PASSWORD"; echo
unset BUXFER_PASSWORD
```

Copy the `token` from the response. **Keep it secret.**

### 3. Save the token in your keychain

```bash
.venv/bin/python -c "import getpass, keyring; keyring.set_password('buxfer-mcp', 'api-token', getpass.getpass('Buxfer API token: '))"
```

This stores it under service `buxfer-mcp`, entry `api-token`. The server reads it from there; nothing goes in the Claude config.

**No keychain?** Put the token in the config instead (step 4) as `"env": {"BUXFER_TOKEN": "YOUR_TOKEN"}`. The server logs a warning that it is stored in plain text. If a keychain becomes available later, the server copies `BUXFER_TOKEN` into it on start, and you can then delete that line.

### 4. Configure Claude Desktop

Add the server to your Claude Desktop config file:

-   **macOS**: `~/Library/Application Support/Claude/claude_desktop_config.json`
-   **Windows**: `%APPDATA%\Claude\claude_desktop_config.json`

Use the absolute paths to the clone from step 1:

```json
{
  "mcpServers": {
    "buxfer": {
      "command": "/absolute/path/to/buxfer/.venv/bin/python",
      "args": ["/absolute/path/to/buxfer/buxfer_server.py"]
    }
  }
}
```

Then completely quit and restart Claude Desktop.

### 5. Sign in to Buxfer's website (for rules and transaction details)

Rules, memos, currencies and split flags come from Buxfer's website, not its public API, so they need a website session. In Claude, ask to **"sign in to Buxfer"** (tool `txSetSession`):

1. A browser window opens on Buxfer's login page, with a fresh, empty profile.
2. Sign in there yourself, including any captcha or verification step.
3. The window closes and the session is saved in your keychain (entry `web-session`). Claude's reply says which browser was used.

Your password is never read or stored by the server, and the session never passes through Claude. When the session expires, the rules tool asks you to sign in again; the other tools keep working with the API token. Ask to "sign out of Buxfer's website" to remove the saved session.

The window uses Playwright's Chromium if installed, otherwise your default browser if it is Chromium-based (Brave, Chrome, Edge, Vivaldi, Arc, Opera), then Chrome or Edge. With only Safari or Firefox, install Playwright's Chromium (step 1). Without a keychain you can set `BUXFER_SESSION_COOKIE` in the config instead (plain text, not recommended).

See [docs/private-api.md](docs/private-api.md) for how Buxfer's website API works, and [docs/design-signin.md](docs/design-signin.md) for the design.

### Updating

```bash
git pull
.venv/bin/pip install -r requirements.txt
```

Then restart Claude Desktop.

## Usage

Once installed, you can interact with your Buxfer data using natural language in Claude.

### Managing Accounts

-   "Show me all my Buxfer accounts"
-   "What is the balance of my Checking account?"
-   "List my accounts and their last sync times"

### Adding Transactions

-   "Add a $50 grocery expense to my Cash account"
-   "Record a $2000 paycheck as income to my Checking account"
-   "Log a $30 lunch expense with tag 'dining'"
-   "Add a pending transfer of $500 from Savings to Checking"

### Editing Transactions

-   "Change the description of transaction 12345 to 'Team lunch'"
-   "Update transaction 12345 to type income"
-   "Add the tag 'travel' to transaction 12345"
-   "Mark transaction 12345 as cleared"

### Rules and Details

-   "Sign in to Buxfer"
-   "Which Buxfer rules tag my electricity bills?"
-   "Show last month's utility transactions with their memos"

### Viewing Transactions

-   "Show me my recent transactions"
-   "List all expenses from last month"
-   "Find all transactions tagged 'travel' from January 2024"
-   "Show me pending transactions in my Credit Card account"
-   "Show last week's transactions as raw JSON"

## Troubleshooting

| Problem | Solution |
| :--- | :--- |
| **Server not showing up** | Restart Claude Desktop. Check `claude_desktop_config.json` syntax. Verify the `command` and `args` paths are absolute and correct. |
| **"No Buxfer API token"** | Save the token in the keychain (Installation step 3), or set `BUXFER_TOKEN` in the config. Check the token is still valid. |
| **"Not signed in to Buxfer's website"** | Ask Claude to sign in to Buxfer (`txSetSession`). Only rules and transaction details need this. |
| **"Couldn't open a browser"** | The message lists why each browser failed. Run `.venv/bin/playwright install chromium`. |
| **"No OS keyring is available"** | Install a keychain service (Linux: GNOME Keyring or KWallet), or set `BUXFER_SESSION_COOKIE` / `BUXFER_TOKEN` in the config. |
| **macOS: "python3 was prevented from modifying apps"** | An installed browser tried to update itself during sign-in; nothing was changed. Install Playwright's Chromium to avoid it. |
| **Connection Refused** | Check your internet connection. |
| **Module not found** | Ensure dependencies are installed (`pip install -r requirements.txt`) into the Python interpreter referenced by `command`. |

## Security

-   **Token Safety**: Your Buxfer token and website session are sensitive. Never share them or commit them to version control.
-   **Local Storage**: Both are kept in your OS keychain when available; otherwise only in your local Claude configuration, as plain text.
-   **No Passwords**: The server never reads or stores your Buxfer password. You type it into Buxfer's own page.
-   **HTTPS**: All communication with Buxfer is encrypted via HTTPS.

## Running Tests

```bash
.venv/bin/pip install pytest
.venv/bin/python -m pytest tests/ -v
```

## Technical Details

-   **Language**: Python 3.11+
-   **Framework**: FastMCP
-   **Transport**: stdio
-   **APIs**: Buxfer's public API v1 (token), and Buxfer's private website API for rules and transaction details (website session, read-only)
-   **Credentials**: `keyring`
-   **Sign-in window**: Playwright

## License

This project is for personal use. Use at your own discretion.
