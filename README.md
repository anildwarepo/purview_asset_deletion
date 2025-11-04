# Purview Power BI Report Cleanup

This tool scans Microsoft Purview for Power BI report assets that are missing in Microsoft Fabric and optionally deletes them from Purview to keep the catalog clean and synchronized.

## Overview

The script connects to both Microsoft Purview and Microsoft Fabric to:
1. **Scan mode**: Identify Power BI report assets in Purview that no longer exist in Fabric
2. **Delete mode**: Remove these orphaned assets from Purview after confirmation

## Prerequisites

### 1. Python Environment
- Python 3.12 or higher
- uv package manager (recommended) or pip

### 2. Azure Authentication
You need one of the following authentication methods:

#### Option A: Azure CLI Authentication (Recommended for local development)
```powershell
# Install Azure CLI if not already installed
# https://docs.microsoft.com/en-us/cli/azure/install-azure-cli

# Login to Azure
az login
```

#### Option B: Service Principal Authentication (Optional)
Create a `.env` file in the project root with the following variables:
```env
AZURE_TENANT_ID=your-tenant-id
AZURE_CLIENT_ID=your-client-id
AZURE_CLIENT_SECRET=your-client-secret
PURVIEW_ACCOUNT_NAME=your-purview-account-name
```

### 3. Azure Permissions
The authenticated principal (user or service principal) needs:
- **Purview Data Reader** role on the Data Map collection in the Purview account.
- **Purview Data Curator** role on the Data Map collection in the Purview account (for delete operations).
- **Fabric Admin** or appropriate permissions to read Fabric workspaces and reports.

## Installation

### Using uv (Recommended)

1. **Install uv** if you haven't already:
   ```powershell
   # Install uv using pip
   pip install uv
   
   # Or using scoop on Windows
   scoop install uv
   ```

2. **Install dependencies**:
   ```powershell
   
   # git clone the repository if you haven't already
   git clone https://github.com/anildwarepo/purview_asset_deletion

   # Navigate to the project directory
   cd c:\source\repos\purview_asset_deletion
   
   # Install dependencies using uv
   uv sync
   ```

### Using pip (Alternative)

```powershell
# Navigate to the project directory
cd c:\source\repos\purview_asset_deletion

# Create a virtual environment
python -m venv venv

# Activate the virtual environment
.\venv\Scripts\Activate.ps1

# Install dependencies
pip install -r requirements.txt
```

## Usage

### Command Line Arguments

```
python purview_powerbi_report_cleanup.py <mode> [options]
```

**Required Arguments:**
- `mode`: Operation mode
  - `scanonly` - Only scan and report assets that would be deleted
  - `delete` - Scan and delete the identified assets

**Optional Arguments:**
- `--out <path>` - Custom output file path (default: `assets_to_delete_<mode>_<timestamp>.jsonl`)
- `-y, --yes` - Assume 'yes' to all prompts and run non-interactively (for delete mode)

### Examples

#### 1. Scan Only (Safe Operation)
```powershell
# Using uv
uv run python purview_powerbi_report_cleanup.py scanonly

# Using activated virtual environment
python purview_powerbi_report_cleanup.py scanonly
```

This will:
- Scan Purview for Power BI report assets
- Check if they exist in Fabric
- Generate a report file: `assets_to_delete_scanonly_<timestamp>.jsonl`
- **No deletion occurs**

#### 2. Scan Only with Custom Output File
```powershell
uv run python purview_powerbi_report_cleanup.py scanonly --out my_scan_results.jsonl
```

#### 3. Delete Mode (Interactive)
```powershell
uv run python purview_powerbi_report_cleanup.py delete
```

This will:
- Perform the same scan as `scanonly`
- Prompt for confirmation before deleting each asset
- Generate a report file: `assets_to_delete_delete_<timestamp>.jsonl`

#### 4. Delete Mode (Non-Interactive)
```powershell
uv run python purview_powerbi_report_cleanup.py delete --yes
```

This will:
- Perform the scan and delete operations without prompting
- **Use with caution** - this will automatically delete all identified assets

## Output Files

The script generates JSONL (JSON Lines) files containing information about the assets processed:

- **Filename format**: `assets_to_delete_<mode>_<timestamp>.jsonl`
- **Content**: Each line contains a JSON object with asset information
- **Location**: Current working directory (unless `--out` is specified)

Example output file names:
- `assets_to_delete_scanonly_20251104T210149Z.jsonl`
- `assets_to_delete_delete_20251104T210413Z.jsonl`

## Environment Variables

| Variable | Description | Required |
|----------|-------------|----------|
| `AZURE_TENANT_ID` | Azure Active Directory tenant ID | Only if not using Azure CLI |
| `AZURE_CLIENT_ID` | Service principal client ID | Only if not using Azure CLI |
| `AZURE_CLIENT_SECRET` | Service principal client secret | Only if not using Azure CLI |
| `PURVIEW_ACCOUNT_NAME` | Name of your Purview account | Yes |

## Authentication Flow

The script uses the following authentication precedence:

1. **DefaultAzureCredential** (Azure CLI, Managed Identity, Environment Variables)
2. **ClientSecretCredential** (if environment variables are provided)
3. **Direct AAD token request** (fallback for service principal)

## Safety Features

- **Scan-only mode**: Test the script safely without making any changes
- **Interactive prompts**: Confirmation required before deletion (unless `--yes` is used)
- **Detailed logging**: Timestamped logs for all operations
- **Output files**: Complete record of all operations performed

## Troubleshooting

### Common Issues

1. **Authentication Errors**
   - Ensure you're logged in with `az login` or have correct environment variables
   - Verify your permissions in both Purview and Fabric

2. **Missing Purview Account**
   - Set the `PURVIEW_ACCOUNT_NAME` environment variable
   - Verify the account name is correct

3. **Permission Denied**
   - Check your Azure role assignments
   - Ensure you have the required Purview and Fabric permissions

### Debug Information

The script provides detailed logging with timestamps. Look for:
- `[INFO]` - General information
- `[STEP]` - Major operation steps
- `[WARN]` - Warnings that don't stop execution
- `[ERROR]` - Errors that may cause failure

## Development

### Project Structure
```
purview_asset_deletion/
├── purview_powerbi_report_cleanup.py  # Main script
├── pyproject.toml                     # Project configuration
├── requirements.txt                   # Pip dependencies
├── .env                              # Environment variables (create this)
├── *.jsonl                          # Output files (generated)
└── README.md                        # This file
```

### Dependencies
- `requests` - HTTP client for API calls
- `python-dotenv` - Environment variable loading
- `azure-identity` - Azure authentication

## License

This project is for internal use. Please ensure compliance with your organization's policies when using this tool.