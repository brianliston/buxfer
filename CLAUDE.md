# BUXFER MCP SERVER - CLAUDE INTEGRATION GUIDE

## Overview
This MCP server provides Claude with the ability to manage Buxfer financial transactions and accounts through seven tools: txSetTransaction, txAccounts, txTransactions, txBudgets, txTags, txRules and txSetSession. Tool names follow the admin repo's connector standard (`docs/connector-tool-names.md`): a read is `tx` + a plural noun, and a write is one create-or-change `txSet<Thing>` where the key decides. The server uses the public Buxfer API with a token, plus Buxfer's private website API (`/apix`, read-only) with a website session for rules and transaction details. Both credentials live in the OS keyring (`credentials.py`), with environment variables as a fallback. See docs/private-api.md and docs/design-signin.md. Rules for changes here: never read, store or log the Buxfer password, session cookie or token; private-API calls stay in `buxfer_apix.py`; a missing or expired website session must never break the public-API tools.

## Architecture

### Technology Stack
- **Language**: Python 3.11
- **Framework**: FastMCP (MCP SDK)
- **HTTP Client**: httpx (async)
- **Execution**: Run directly via Python (no Docker required)
- **Transport**: stdio (standard input/output)

### Security Features
- **Keyring Credentials**: API token and website session in the OS keyring (`credentials.py`); `BUXFER_TOKEN` / `BUXFER_SESSION_COOKIE` env vars are a plain-text fallback
- **No Password Handling**: the server never reads or stores the Buxfer password; the person types it into Buxfer's own page (`buxfer_login.py`)
- **HTTPS Only**: All API communications encrypted

## Implementation Details

### Authentication Flow
1. User obtains a token via POST to `/api/login` (README step 4) and saves it in the OS keyring (service `buxfer-mcp`, entry `api-token`)
2. Server reads it on every request (so keyring changes apply without a restart) from the keyring, else from `BUXFER_TOKEN` (copied into the keyring once on start when possible)
3. Token appended as query parameter to all public API requests
4. Website session: `txSetSession` runs `buxfer_login.py` in its own process; it opens a Playwright browser window, waits for `GET /apix/session` to succeed, and saves the cookies to the keyring (entry `web-session`). `buxfer_apix.py` sends them as a `Cookie` header. `txSetSession` then checks the API token (`GET /api/tags`) and reports where it comes from

### API Communication Pattern
```python
# Token passed as query parameter (not header)
GET https://www.buxfer.com/api/accounts?token=YOUR_TOKEN
POST https://www.buxfer.com/api/transaction_add?token=YOUR_TOKEN
```

### Tool Implementations

#### 1. txSetTransaction
**Purpose**: Create or change a financial transaction in Buxfer. With `transaction_id` it patches that transaction (only the fields passed); without it, it creates one

**Key Features**:
- Supports all transaction types (expense, income, transfer, loan, etc.)
- Flexible account specification (by ID or name)
- Optional date, tags, and status parameters
- Returns formatted confirmation with transaction details

**Validation**:
- Requires: description, amount, account identifier (transfers: either that, or both `from_account_id` and `to_account_id`)
- Amount can be string (API handles conversion)
- Date format: YYYY-MM-DD
- Status: cleared or pending

**API Endpoint**: `POST /api/transaction_add` (create), `POST /api/transaction_edit` (change)

#### 2. txAccounts
**Purpose**: Retrieve all user accounts with current balances

**Key Features**:
- No parameters needed
- Returns all accounts with IDs, names, banks, balances
- No currency symbol or grand total: the API does not give currencies, and accounts may differ
- Shows last sync timestamp for connected accounts

**Response Format**:
- Emoji indicators for visual clarity
- Formatted currency values
- Account grouping by type
- Summary statistics

**API Endpoint**: `GET /api/accounts`

#### 3. txTransactions
**Purpose**: Query transactions with extensive filtering options

**Key Features**:
- Multiple filter types (account, tag, date, status)
- Pagination support (100 transactions per page)
- Flexible date ranges (start/end or month)
- Status filtering (pending/cleared/reconciled)
- Transfers show as `From --> To`; expenses show as negative
- `raw=true` returns the unmodified Buxfer JSON
- The public API does not return the memo seen in the Buxfer web UI; `details=true` adds it (with currency, split and attachment flags) from the private API

**Filter Combinations**:
- Account + Date Range
- Tag + Month
- Status + Account
- Any combination supported by API

**API Endpoint**: `GET /api/transactions`

### Error Handling

The server implements comprehensive error handling:

1. **Token Validation**: Checks for token presence before API calls
2. **HTTP Errors**: Catches and reports connection/timeout issues
3. **API Errors**: Parses Buxfer API error responses
4. **Parameter Validation**: Validates required parameters
5. **Graceful Degradation**: Returns user-friendly error messages

### Response Formatting

All tools return formatted strings with:
- **Emoji Indicators**: ✅ Success, ❌ Error, ℹ️ Info, 📊 Data, 📋 Lists
- **Structured Data**: Hierarchical display with clear sections
- **Currency Formatting**: Proper decimal places and thousand separators
- **Status Badges**: Clear indication of transaction/account states

## Claude Desktop Configuration

### Configuration File Location
- **MacOS**: `~/Library/Application Support/Claude/claude_desktop_config.json`
- **Windows**: `%APPDATA%\Claude\claude_desktop_config.json`

### Configuration Structure
```json
{
  "mcpServers": {
    "buxfer": {
      "command": "/absolute/path/to/buxfer-mcp-server/.venv/bin/python",
      "args": [
        "/absolute/path/to/buxfer-mcp-server/buxfer_server.py"
      ]
    }
  }
}
```

### Configuration Notes
- The server runs directly via Python; Docker is not used.
- `command` should point at the Python interpreter that has the dependencies installed (a `.venv` is recommended).
- No `env` is needed when the token is in the keyring; `"env": {"BUXFER_TOKEN": "..."}` is the plain-text fallback.
- Server name "buxfer" can be customized.

## Usage Patterns

### Natural Language Examples

**Account Management**:
- "Show me all my Buxfer accounts"
- "What's my total balance across all accounts?"
- "List my checking account details"

**Transaction Creation**:
- "Add a $50 grocery expense to my Cash account"
- "Record a $2000 paycheck as income to my checking account"
- "Log a $30 restaurant expense with tag 'dining out'"

**Transaction Queries**:
- "Show my recent transactions"
- "List all expenses from last month"
- "Find all pending transactions in my credit card account"
- "Show page 2 of my transactions"

### Parameter Combinations

**Date Filtering Options**:
1. Specific range: `start_date="2024-01-01", end_date="2024-01-31"`
2. Month shorthand: `month="jan 2024"`
3. Partial month: `month="jan"`

**Account Filtering Options**:
1. By name: `account_name="Checking"`
2. By ID: `account_id="abc123def456"`

**Transaction Types**:
- expense, income, transfer, refund, payment
- loan, investment_buy, investment_sell
- sharedBill, paidForFriend, settlement

## Best Practices for Claude

### When to Use Each Tool

**Use txSetTransaction when**:
- User wants to record a new expense or income
- User mentions spending, earning, or financial activity
- User describes a transaction that needs logging

**Use txAccounts when**:
- User asks about their financial accounts
- User wants to see balances
- User needs account IDs for transaction creation

**Use txTransactions when**:
- User wants to review past transactions
- User asks about spending history
- User needs to find specific transactions
- User wants spending analysis by category/time

### Conversation Flow Recommendations

1. **Account Discovery First**: 
   - When adding transactions, first list accounts if user doesn't specify
   - Confirm account names before creating transactions

2. **Progressive Filtering**:
   - Start with broad queries, then narrow down
   - Use pagination for large result sets

3. **Date Handling**:
   - Default to recent data if no date specified
   - Suggest date ranges for better results

4. **Error Recovery**:
   - If transaction fails, suggest checking account names
   - Offer to list accounts if identifier invalid

## Limitations and Constraints

### API Limitations
- Maximum 100 transactions per page
- Token may expire (require refresh)
- Rate limiting may apply (not documented)

### Server Limitations
- Read-only for most endpoints (except txSetTransaction); the private API is read-only
- No transaction deletion in current version
- No reminder management
- No loan/group/contact management

### Runtime Limitations
- Requires Python 3.11+ with dependencies installed
- Network access required for API calls

## Troubleshooting Guide

### Common Issues

**"No Buxfer API token"**
- Check the keyring entry (service `buxfer-mcp`, entry `api-token`) or `BUXFER_TOKEN` in the config
- Verify no extra spaces in token
- Confirm token hasn't expired

**"Connection refused"**
- Check internet connectivity
- Test Buxfer API availability

**"Unexpected response format"**
- May indicate API changes
- Check Buxfer API status
- Verify token is still valid

**"Module not found" / import errors**
- Ensure dependencies are installed (`pip install -r requirements.txt`)
- Confirm `command` points at the interpreter where they were installed

### Debugging Steps

1. **Check Dependencies**:
   ```bash
   .venv/bin/python -c "import mcp, httpx; print('ok')"
   ```

2. **Test API Manually**:
   ```bash
   curl "https://www.buxfer.com/api/accounts?token=YOUR_TOKEN"
   ```

3. **View Server Logs**:
   - Check Claude Desktop developer console
   - Look for stderr output from container

4. **Validate Token**:
   ```bash
   curl -X POST https://www.buxfer.com/api/login \
     -d "email=YOUR_EMAIL" \
     -d "password=YOUR_PASSWORD"
   ```

## Extension Possibilities

### Potential Future Features
1. **Transaction Editing**: Add edit and delete capabilities
2. **Budget Management**: Tools for budget CRUD operations
3. **Tag Management**: Create and manage transaction tags
4. **Loan Tracking**: Manage IOUs and group expenses
5. **Report Generation**: Generate spending reports
6. **Recurring Transactions**: Set up automatic transaction rules
7. **Statement Upload**: Upload bank statements via API

### Adding New Tools

To add a new tool:

1. **Define the tool function**:
```python
@mcp.tool()
async def new_tool(param: str = "") -> str:
    """Single-line description of the tool."""
    # Implementation
    return "Formatted result"
```

2. **Add API call**:
```python
result = await make_buxfer_request("GET", "endpoint", params={})
```

3. **Format response**:
```python
return format_new_data(result)
```

4. **Restart Claude Desktop** to pick up the new tool.

## Security Considerations

### Token Management
- **Storage**: OS keyring; plain-text Claude config only as a fallback
- **Transmission**: Only via HTTPS to Buxfer API
- **Exposure**: Never logged or displayed
- **Rotation**: Regenerate periodically for security

### Data Privacy
- All data stays between user, Claude, and Buxfer
- No third-party data sharing
- No data persistence (no local storage of financial data)
- Logs contain no sensitive information

### Best Practices
1. Use strong Buxfer password
2. Regenerate token if compromised
3. Don't share Claude config file
4. Keep Python dependencies updated
5. Monitor API usage for anomalies

## Performance Considerations

### Optimization Strategies
- **Pagination**: Use page parameter for large datasets
- **Filtering**: Apply filters to reduce data transfer
- **Caching**: Consider caching account list (rarely changes)
- **Async**: All API calls are async for better performance

### Expected Response Times
- List accounts: < 1 second
- Add transaction: < 2 seconds
- List transactions (100): < 2 seconds
- List transactions (paginated): < 2 seconds per page

## Maintenance

### Regular Tasks
1. **Token Refresh**: When expired or compromised
2. **Dependency Updates**: Update Python packages
3. **API Monitoring**: Watch for Buxfer API changes

### Update Procedure
```bash
# Pull latest code
cd buxfer-mcp-server

# Update dependencies if needed
source .venv/bin/activate
pip install -r requirements.txt

# Restart Claude Desktop
# No config changes needed if token unchanged
```

## Support Resources

### Documentation
- Buxfer API: https://www.buxfer.com/help/api/
- FastMCP: https://github.com/modelcontextprotocol/python-sdk
- Python: https://docs.python.org/3/

### Community
- MCP Discord: For MCP-related questions
- Buxfer Support: For API-specific issues

---

**Version**: 1.0.0  
**Last Updated**: 2024  
**Compatibility**: Claude Desktop with MCP support  
**Python Version**: 3.11+  
**MCP Version**: 1.2.0+
