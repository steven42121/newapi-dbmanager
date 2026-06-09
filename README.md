# newapi-dbmanager
渠道管理脚本


# Channel Manager

`manage_channels.py` is a small command line tool for managing New API channels
inside a SQLite database.

It was written for the database file in this workspace:

- `E:\dev\中转站\db\one-api.db`

  The script uses only Python standard library modules, so it can run without
  installing extra Python packages.

## What it can do

- Show channel statistics
- List channels with filters
- Import `token_*.json` files as `type=57` channels
- Update channel group
- Update channel tag
- Enable channels
- Disable channels
- Delete channels

## Safety behavior

- Write operations create a timestamped database backup first
- Delete requires `--yes`
- Bulk update and delete refuse to touch all rows unless `--all` is passed
- Most risky commands support `--dry-run`

## Default database

If you do not pass `--db`, the script uses:

```text
E:\dev\中转站\db\one-api.db
```

## Basic usage

```powershell
python E:\dev\中转站\manage_channels.py --help
python E:\dev\中转站\manage_channels.py stats
python E:\dev\中转站\manage_channels.py list --type 57 --limit 20
```

## Import token files

The importer scans a directory for files matching `token_*.json`.

Dry run:

```powershell
python E:\dev\中转站\manage_channels.py import-tokens --tokens-dir E:\tokens --dry-run
```

Real import:

```powershell
python E:\dev\中转站\manage_channels.py import-tokens --tokens-dir E:\tokens
```

Import and update existing channel keys when the channel name already exists:

```powershell
python E:\dev\中转站\manage_channels.py import-tokens --tokens-dir E:\tokens --update-existing
```

Notes:

- Channel name defaults to the email prefix inside each token file
- The importer copies the latest existing `type=57` channel as the template
- You can override the template with `--template-id`
- You can override imported group/tag/models with `--default-group`,
  `--default-tag`, and `--models`

## List channels

Examples:

```powershell
python E:\dev\中转站\manage_channels.py list --type 57 --limit 10
python E:\dev\中转站\manage_channels.py list --names aaiex919,abaud205
python E:\dev\中转站\manage_channels.py list --name-contains edu --limit 30
python E:\dev\中转站\manage_channels.py list --group default --status 1
```

## Change group or tag

Dry run first:

```powershell
python E:\dev\中转站\manage_channels.py set-group --type 57 --name-contains edu --value default --dry-run
python E:\dev\中转站\manage_channels.py set-tag --ids 7,8,9 --value vip --dry-run
```

Then apply:

```powershell
python E:\dev\中转站\manage_channels.py set-group --type 57 --name-contains edu --value default
python E:\dev\中转站\manage_channels.py set-tag --ids 7,8,9 --value vip
```

## Enable or disable channels

```powershell
python E:\dev\中转站\manage_channels.py enable --names aaiex919,abaud205 --dry-run
python E:\dev\中转站\manage_channels.py enable --names aaiex919,abaud205

python E:\dev\中转站\manage_channels.py disable --ids 7,8,9 --dry-run
python E:\dev\中转站\manage_channels.py disable --ids 7,8,9
```

## Delete channels

Preview:

```powershell
python E:\dev\中转站\manage_channels.py delete --type 57 --name-contains teambug --dry-run
```

Delete by name:

```powershell
python E:\dev\中转站\manage_channels.py delete --names aaiex919,abaud205 --yes
```

Delete by id:

```powershell
python E:\dev\中转站\manage_channels.py delete --ids 7,8,9 --yes
```

Delete everything matched by a broad filter:

```powershell
python E:\dev\中转站\manage_channels.py delete --group default --type 57 --yes
```

Important:

- `delete` requires `--yes`
- If you really want to target all rows, also pass `--all`

## Backup files

Each write command creates a backup like this in the same directory as the
database:

```text
one-api.import-tokens.YYYYMMDD-HHMMSS.db
one-api.set-group.YYYYMMDD-HHMMSS.db
one-api.delete.YYYYMMDD-HHMMSS.db
```

## Build exe

If `PyInstaller` is available:

```powershell
pyinstaller --onefile --name manage_channels E:\dev\中转站\manage_channels.py
```

The output executable will be created under:

```text
E:\dev\中转站\dist\manage_channels.exe
```

## Recommended workflow

1. Run `--dry-run`
2. Confirm the matched rows are correct
3. Run the real command
4. Replace the database on the server
5. Restart the service if needed
