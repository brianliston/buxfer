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
- **Secure Authentication**: The API token and website session are kept in the OS keychain (macOS Keychain, Windows Credential Manager, Linux Secret Service), with environment variables as a fallback.

## Prerequisites

- **Python 3.11+**: Ensure Python is installed on your system. [Get Python](https://www.python.org/downloads/)
- **Buxfer Account**: You need a Buxfer account.
- **Claude Desktop**: The [Claude Desktop app](https://claude.ai/download) is required to use this MCP server.

## Installation

### 1. Get Your Buxfer Token

You need an API token to authenticate with Buxfer.

1.  Open your terminal.
2.  Run the following command (replace with your actual email and password):

    ```bash
    curl -X POST https://www.buxfer.com/api/login \
      -d "email=YOUR_EMAIL" \
      -d "password=YOUR_PASSWORD"
    ```

3.  Copy the `token` from the response. **Keep this secure.**

### 2. Install Dependencies

Navigate to the project directory and install the Python dependencies. Using a virtual environment is recommended:

```bash
cd buxfer-mcp-server
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 3. Configure Claude Desktop

Add the server configuration to your Claude Desktop config file.

-   **MacOS**: `~/Library/Application Support/Claude/claude_desktop_config.json`
-   **Windows**: `%APPDATA%\Claude\claude_desktop_config.json`

Add the following to the `mcpServers` object. Replace `YOUR_BUXFER_TOKEN` with the token from Step 1, and use the absolute paths to the Python interpreter and `buxfer_server.py` on your machine (if you created the `.venv` above, point `command` at `.venv/bin/python`):

```json
{
  "mcpServers": {
    "buxfer": {
      "command": "/absolute/path/to/buxfer-mcp-server/.venv/bin/python",
      "args": [
        "/absolute/path/to/buxfer-mcp-server/buxfer_server.py"
      ],
      "env": {
        "BUXFER_TOKEN": "YOUR_BUXFER_TOKEN"
      }
    }
  }
}
```

### Optional: keep the token in your keychain

When the server starts with `BUXFER_TOKEN` set and the `keyring` package installed, it copies the token into your OS keychain (service `buxfer-mcp`, entry `api-token`) and logs that the `BUXFER_TOKEN` line can be removed from the config. After that the token is read from the keychain only.

### Optional: website sign-in (rules and transaction details)

Rules, memos, currencies and split flags come from Buxfer's website, not its public API, so they need a website session. Ask Claude to "sign in to Buxfer" (tool `txSetSession`). A browser window opens on Buxfer's login page; sign in there yourself. The window closes and the session is saved in your keychain (entry `web-session`). Your password is never read or stored. When the session expires, the rules tool asks you to sign in again; the other tools keep working with the API token.

The window uses Playwright's own Chromium if installed (`.venv/bin/playwright install chromium`, recommended: it never tries to update itself, which macOS may block with a "python3 was prevented from modifying" notice). Otherwise it uses your default browser if it is Chromium-based (Brave, Chrome, Edge, Vivaldi, Arc, Opera), then Chrome or Edge, always with a fresh, empty profile. With only Safari or Firefox, install Playwright's Chromium. On a machine without a keychain you can set `BUXFER_SESSION_COOKIE` instead (plain text, not recommended).

See [docs/private-api.md](docs/private-api.md) for how Buxfer's website API works, and [docs/design-signin.md](docs/design-signin.md) for the design.

### 4. Restart Claude Desktop

Completely quit and restart the Claude Desktop application for the changes to take effect.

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

## Troubleshooting

| Problem | Solution |
| :--- | :--- |
| **Server not showing up** | Restart Claude Desktop. Check `claude_desktop_config.json` syntax. Verify the `command` and `args` paths are absolute and correct. |
| **"No Buxfer API token"** | Set `BUXFER_TOKEN` in the config (it moves to the keychain on next start), or add it to the keychain yourself. Verify token validity. |
| **"Not signed in to Buxfer's website"** | Ask Claude to sign in to Buxfer (`txSetSession`). Only rules and transaction details need this. |
| **Connection Refused** | Check your internet connection. |
| **Module not found** | Ensure dependencies are installed (`pip install -r requirements.txt`) into the Python interpreter referenced by `command`. |

## Security

-   **Token Safety**: Your Buxfer token and website session are sensitive. Never share them or commit them to version control.
-   **Local Storage**: Both are kept in your OS keychain when available; otherwise only in your local Claude configuration.
-   **No Passwords**: The server never reads or stores your Buxfer password. You type it into Buxfer's own page.
-   **HTTPS**: All communication with Buxfer is encrypted via HTTPS.

## Running Tests

```bash
pip install pytest
python -m pytest tests/ -v
```

## Technical Details

-   **Language**: Python 3.11
-   **Framework**: FastMCP
-   **Transport**: stdio
-   **API**: Buxfer API v1

## License

This project is for personal use. Use at your own discretion.
