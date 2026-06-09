#!/usr/bin/env python3
"""
Manage New API channels stored in a SQLite database.

Default database:
    E:\dev\中转站\db\one-api.db

Examples:
    python manage_channels.py stats
    python manage_channels.py list --type 57 --limit 20
    python manage_channels.py import-tokens --tokens-dir E:\dev\中转站
    python manage_channels.py import-tokens --tokens-dir E:\dev\中转站 --dry-run
    python manage_channels.py set-group --type 57 --name-contains edu --value default
    python manage_channels.py set-tag --ids 7,8,9 --value vip
    python manage_channels.py enable --names aaiex919,abaud205
    python manage_channels.py delete --names aaiex919 --yes
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import shutil
import sqlite3
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable


def resolve_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.argv[0]).resolve().parent
    return Path(__file__).resolve().parent


SCRIPT_DIR = resolve_base_dir()


def resolve_default_db_path() -> Path:
    candidates = [
        Path.cwd() / "db" / "one-api.db",
        Path.cwd() / "one-api.db",
        SCRIPT_DIR / "db" / "one-api.db",
        SCRIPT_DIR / "one-api.db",
        SCRIPT_DIR.parent / "db" / "one-api.db",
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[0]


DEFAULT_DB_PATH = resolve_default_db_path()
DEFAULT_TOKEN_GLOB = "token_*.json"
DEFAULT_EXPORT_DIR = Path.cwd() / "exported_tokens"
STATUS_LABELS = {
    1: "enabled",
    2: "disabled",
    3: "auto_banned",
}
CODex_CHANNEL_TYPE = 57


class ChannelManagerError(RuntimeError):
    pass


@dataclass
class Filters:
    ids: list[int]
    names: list[str]
    name_contains: str | None
    group_value: str | None
    tag_value: str | None
    status: int | None
    channel_type: int | None


def parse_csv_ints(raw: str | None) -> list[int]:
    if not raw:
        return []
    values: list[int] = []
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        values.append(int(part))
    return values


def parse_csv_strings(raw: str | None) -> list[str]:
    if not raw:
        return []
    return [part.strip() for part in raw.split(",") if part.strip()]


def json_dumps_compact(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def connect_db(db_path: Path) -> sqlite3.Connection:
    if not db_path.exists():
        raise ChannelManagerError(f"database not found: {db_path}")
    con = sqlite3.connect(str(db_path))
    con.row_factory = sqlite3.Row
    return con


def ensure_channels_table(con: sqlite3.Connection) -> None:
    row = con.execute(
        "select name from sqlite_master where type='table' and name='channels'"
    ).fetchone()
    if row is None:
        raise ChannelManagerError("table 'channels' not found")


def backup_db(db_path: Path, label: str) -> Path:
    timestamp = time.strftime("%Y%m%d-%H%M%S")
    backup_path = db_path.with_name(f"{db_path.stem}.{label}.{timestamp}{db_path.suffix}")
    shutil.copy2(db_path, backup_path)
    return backup_path


def build_filters(args: argparse.Namespace) -> Filters:
    return Filters(
        ids=parse_csv_ints(args.ids),
        names=parse_csv_strings(args.names),
        name_contains=args.name_contains,
        group_value=args.group,
        tag_value=args.tag,
        status=args.status,
        channel_type=args.type,
    )


def filters_to_where(filters: Filters) -> tuple[str, list[object]]:
    clauses: list[str] = []
    params: list[object] = []

    if filters.ids:
        clauses.append("id in ({})".format(",".join("?" for _ in filters.ids)))
        params.extend(filters.ids)
    if filters.names:
        clauses.append("name in ({})".format(",".join("?" for _ in filters.names)))
        params.extend(filters.names)
    if filters.name_contains:
        clauses.append("name like ?")
        params.append(f"%{filters.name_contains}%")
    if filters.group_value is not None:
        clauses.append("`group` = ?")
        params.append(filters.group_value)
    if filters.tag_value is not None:
        clauses.append("ifnull(tag, '') = ?")
        params.append(filters.tag_value)
    if filters.status is not None:
        clauses.append("status = ?")
        params.append(filters.status)
    if filters.channel_type is not None:
        clauses.append("type = ?")
        params.append(filters.channel_type)

    if not clauses:
        return "", []
    return " where " + " and ".join(clauses), params


def require_targeting(filters: Filters, allow_all: bool) -> None:
    has_filter = any(
        [
            filters.ids,
            filters.names,
            filters.name_contains,
            filters.group_value is not None,
            filters.tag_value is not None,
            filters.status is not None,
            filters.channel_type is not None,
        ]
    )
    if not has_filter and not allow_all:
        raise ChannelManagerError(
            "refusing to modify all channels without filters; pass --all to confirm"
        )


def find_template_row(
    con: sqlite3.Connection,
    template_id: int | None,
    channel_type: int = CODex_CHANNEL_TYPE,
) -> sqlite3.Row:
    if template_id is not None:
        row = con.execute("select * from channels where id = ?", (template_id,)).fetchone()
        if row is None:
            raise ChannelManagerError(f"template channel id not found: {template_id}")
        return row

    row = con.execute(
        "select * from channels where type = ? order by id desc limit 1", (channel_type,)
    ).fetchone()
    if row is None:
        raise ChannelManagerError(f"no template channel found for type={channel_type}")
    return row


def validate_token_payload(token_path: Path, payload: object) -> dict[str, object]:
    if not isinstance(payload, dict):
        raise ChannelManagerError(f"{token_path.name}: token JSON must be an object")
    access_token = str(payload.get("access_token", "")).strip()
    account_id = str(payload.get("account_id", "")).strip()
    if not access_token:
        raise ChannelManagerError(f"{token_path.name}: missing access_token")
    if not account_id:
        raise ChannelManagerError(f"{token_path.name}: missing account_id")
    return payload


def derive_channel_name(token_path: Path, payload: dict[str, object]) -> str:
    email = str(payload.get("email", "")).strip()
    if email and "@" in email:
        return email.split("@", 1)[0]
    name = token_path.stem
    if name.startswith("token_"):
        name = name[len("token_") :]
    if "_" in name:
        name = name.split("_", 1)[0]
    return name


def iter_token_files(tokens_dir: Path, pattern: str) -> Iterable[Path]:
    if not tokens_dir.exists():
        raise ChannelManagerError(f"tokens directory not found: {tokens_dir}")
    if not tokens_dir.is_dir():
        raise ChannelManagerError(f"tokens path is not a directory: {tokens_dir}")

    for path in sorted(tokens_dir.iterdir()):
        if path.is_file() and fnmatch.fnmatch(path.name, pattern):
            yield path


def load_token_files(tokens_dir: Path, pattern: str, limit: int | None = None) -> list[Path]:
    files = list(iter_token_files(tokens_dir, pattern))
    if limit is not None:
        files = files[:limit]
    return files


def load_token_file(token_path: Path) -> tuple[dict[str, object], str]:
    key_text = token_path.read_text("utf-8")
    payload = validate_token_payload(token_path, json.loads(key_text))
    return payload, key_text


def collect_token_names(tokens_dir: Path, pattern: str, limit: int | None = None) -> tuple[list[Path], set[str]]:
    files = load_token_files(tokens_dir, pattern, limit)
    names: set[str] = set()
    for token_path in files:
        payload, _ = load_token_file(token_path)
        names.add(derive_channel_name(token_path, payload))
    return files, names


def normalize_token_export_stem(name: str) -> str:
    safe = name.strip().replace("@", "_").replace(":", "_").replace("/", "_").replace("\\", "_")
    return "".join(ch if ch.isalnum() or ch in ("-", "_", ".") else "_" for ch in safe)


def choose_export_filename(
    output_dir: Path,
    row: sqlite3.Row,
    payload: dict[str, object],
    used_names: set[str],
    include_id: bool,
) -> Path:
    email = str(payload.get("email", "")).strip()
    if email:
        stem = normalize_token_export_stem(email)
    else:
        stem = normalize_token_export_stem(str(row["name"]))

    if include_id:
        base_name = f"token_{stem}_{row['id']}.json"
    else:
        base_name = f"token_{stem}.json"

    candidate = base_name
    index = 2
    while candidate.lower() in used_names or (output_dir / candidate).exists():
        suffix = f"_{index}"
        if include_id:
            candidate = f"token_{stem}_{row['id']}{suffix}.json"
        else:
            candidate = f"token_{stem}{suffix}.json"
        index += 1
    used_names.add(candidate.lower())
    return output_dir / candidate


def row_to_insert_values(
    template: sqlite3.Row,
    channel_id: int,
    name: str,
    key_text: str,
    created_time: int,
    group_override: str | None,
    tag_override: str | None,
    models_override: str | None,
) -> dict[str, object]:
    row = dict(template)
    row["id"] = channel_id
    row["name"] = name
    row["key"] = key_text
    row["created_time"] = created_time
    row["test_time"] = 0
    row["response_time"] = 0
    row["balance"] = 0.0
    row["balance_updated_time"] = 0
    row["used_quota"] = 0
    row["status"] = 1
    row["open_ai_organization"] = None
    row["test_model"] = ""
    row["base_url"] = ""
    row["other"] = ""
    row["other_info"] = ""
    row["remark"] = None

    if group_override is not None:
        row["group"] = group_override
    if tag_override is not None:
        row["tag"] = tag_override
    if models_override is not None:
        row["models"] = models_override

    return row


def print_table(rows: list[sqlite3.Row], show_key: bool = False) -> None:
    if not rows:
        print("no rows")
        return

    columns = ["id", "name", "type", "status", "group", "tag", "created_time"]
    if show_key:
        columns.append("key")

    prepared: list[dict[str, str]] = []
    widths = {col: len(col) for col in columns}

    for row in rows:
        item: dict[str, str] = {}
        for col in columns:
            value = row[col]
            if col == "status":
                value = f"{value}({STATUS_LABELS.get(value, 'unknown')})"
            elif value is None:
                value = ""
            else:
                value = str(value)
            if col == "key" and len(value) > 60:
                value = value[:57] + "..."
            item[col] = value
            widths[col] = max(widths[col], len(value))
        prepared.append(item)

    header = "  ".join(col.ljust(widths[col]) for col in columns)
    print(header)
    print("  ".join("-" * widths[col] for col in columns))
    for item in prepared:
        print("  ".join(item[col].ljust(widths[col]) for col in columns))


def cmd_stats(args: argparse.Namespace) -> int:
    db_path = Path(args.db)
    with connect_db(db_path) as con:
        ensure_channels_table(con)
        total = con.execute("select count(*) from channels").fetchone()[0]
        type57 = con.execute("select count(*) from channels where type = 57").fetchone()[0]
        print(f"database: {db_path}")
        print(f"total_channels: {total}")
        print(f"type_57_channels: {type57}")
        print()

        print("status_counts:")
        for status, count in con.execute(
            "select status, count(*) from channels group by status order by status"
        ):
            print(f"  {status} ({STATUS_LABELS.get(status, 'unknown')}): {count}")
        print()

        print("top_groups:")
        for group_name, count in con.execute(
            "select `group`, count(*) from channels group by `group` order by count(*) desc, `group` asc limit 20"
        ):
            print(f"  {group_name}: {count}")
        return 0


def cmd_list(args: argparse.Namespace) -> int:
    db_path = Path(args.db)
    filters = build_filters(args)
    where_sql, params = filters_to_where(filters)
    sql = (
        "select id, name, type, status, `group`, ifnull(tag, '') as tag, created_time, key "
        "from channels"
        f"{where_sql} order by id asc limit ?"
    )
    params.append(args.limit)

    with connect_db(db_path) as con:
        ensure_channels_table(con)
        rows = con.execute(sql, params).fetchall()
        print_table(rows, show_key=args.show_key)
        print()
        print(f"rows: {len(rows)}")
        return 0


def cmd_import_tokens(args: argparse.Namespace) -> int:
    db_path = Path(args.db)
    tokens_dir = Path(args.tokens_dir)

    with connect_db(db_path) as con:
        ensure_channels_table(con)
        template = find_template_row(con, args.template_id)
        print(
            f"template_channel: id={template['id']} name={template['name']} type={template['type']}"
        )

        existing_by_name = {
            row["name"]: dict(row)
            for row in con.execute("select id, name from channels").fetchall()
        }
        next_id = con.execute("select ifnull(max(id), 0) from channels").fetchone()[0] + 1
        created_time = int(time.time())

        files = load_token_files(tokens_dir, args.pattern, args.limit)

        cols = [info[1] for info in con.execute("pragma table_info(channels)").fetchall()]
        insert_sql = "insert into channels ({}) values ({})".format(
            ",".join(f"`{c}`" for c in cols),
            ",".join("?" for _ in cols),
        )

        to_insert: list[tuple[object, ...]] = []
        to_update: list[tuple[str, int]] = []
        skipped = 0

        for token_path in files:
            payload, key_text = load_token_file(token_path)
            name = derive_channel_name(token_path, payload)
            existing = existing_by_name.get(name)

            if existing and not args.update_existing:
                skipped += 1
                continue

            if existing and args.update_existing:
                to_update.append((key_text, existing["id"]))
                continue

            row = row_to_insert_values(
                template=template,
                channel_id=next_id,
                name=name,
                key_text=key_text,
                created_time=created_time,
                group_override=args.default_group,
                tag_override=args.default_tag,
                models_override=args.models,
            )
            to_insert.append(tuple(row[col] for col in cols))
            existing_by_name[name] = {"id": next_id, "name": name}
            next_id += 1

        print(f"token_files_scanned: {len(files)}")
        print(f"to_insert: {len(to_insert)}")
        print(f"to_update: {len(to_update)}")
        print(f"skipped_existing: {skipped}")

        if args.dry_run:
            print("dry_run: no database changes written")
            return 0

        if not to_insert and not to_update:
            print("no changes")
            return 0

        backup_path = backup_db(db_path, "import-tokens")
        print(f"backup_created: {backup_path}")

        if to_insert:
            con.executemany(insert_sql, to_insert)
        if to_update:
            con.executemany("update channels set key = ? where id = ?", to_update)
        con.commit()

        final_total = con.execute("select count(*) from channels").fetchone()[0]
        print(f"final_total_channels: {final_total}")
        return 0


def cmd_export_tokens(args: argparse.Namespace) -> int:
    db_path = Path(args.db)
    filters = build_filters(args)
    where_sql, params = filters_to_where(filters)
    output_dir = Path(args.output_dir)

    with connect_db(db_path) as con:
        ensure_channels_table(con)
        rows = con.execute(
            f"select id, name, type, status, `group`, key from channels{where_sql} order by id asc",
            params,
        ).fetchall()
        if args.limit is not None:
            rows = rows[: args.limit]
        if not rows:
            print("matched_rows: 0")
            return 0

        plans: list[tuple[sqlite3.Row, dict[str, object], str, Path]] = []
        used_names: set[str] = set()
        skipped_invalid = 0

        for row in rows:
            try:
                payload = validate_token_payload(
                    Path(f"channel-{row['id']}.json"),
                    json.loads(row["key"]),
                )
            except Exception:
                skipped_invalid += 1
                continue
            export_path = choose_export_filename(
                output_dir=output_dir,
                row=row,
                payload=payload,
                used_names=used_names,
                include_id=args.include_id,
            )
            plans.append((row, payload, row["key"], export_path))

        print(f"matched_rows: {len(rows)}")
        print(f"exportable_rows: {len(plans)}")
        print(f"skipped_invalid_keys: {skipped_invalid}")
        if plans:
            print(
                "sample_files:",
                ", ".join(plan[3].name for plan in plans[: min(10, len(plans))]),
            )

        if args.dry_run:
            print("dry_run: no files written")
            return 0

        output_dir.mkdir(parents=True, exist_ok=True)
        written = 0
        for _, _, key_text, export_path in plans:
            export_path.write_text(key_text, encoding="utf-8")
            written += 1

        print(f"output_dir: {output_dir}")
        print(f"written_files: {written}")
        return 0


def run_update(
    args: argparse.Namespace,
    assignments: dict[str, object],
    command_label: str,
) -> int:
    db_path = Path(args.db)
    filters = build_filters(args)
    require_targeting(filters, allow_all=args.all)
    where_sql, where_params = filters_to_where(filters)

    with connect_db(db_path) as con:
        ensure_channels_table(con)
        rows = con.execute(
            f"select id, name from channels{where_sql} order by id asc", where_params
        ).fetchall()
        if not rows:
            print("matched_rows: 0")
            return 0

        print(f"matched_rows: {len(rows)}")
        if args.dry_run:
            print("sample:", ", ".join(f"{row['id']}:{row['name']}" for row in rows[:10]))
            print("dry_run: no database changes written")
            return 0

        backup_path = backup_db(db_path, command_label)
        print(f"backup_created: {backup_path}")

        set_sql = ", ".join(f"`{col}` = ?" for col in assignments)
        params = list(assignments.values()) + where_params
        con.execute(f"update channels set {set_sql}{where_sql}", params)
        con.commit()
        print("updated_rows:", len(rows))
        return 0


def cmd_prune_tokens(args: argparse.Namespace) -> int:
    db_path = Path(args.db)
    tokens_dir = Path(args.tokens_dir)
    filters = build_filters(args)
    require_targeting(filters, allow_all=args.all)
    where_sql, where_params = filters_to_where(filters)

    files, token_names = collect_token_names(tokens_dir, args.pattern, args.limit)

    with connect_db(db_path) as con:
        ensure_channels_table(con)
        rows = con.execute(
            f"select id, name from channels{where_sql} order by id asc", where_params
        ).fetchall()
        to_delete = [row for row in rows if row["name"] not in token_names]

        print(f"token_files_scanned: {len(files)}")
        print(f"token_names: {len(token_names)}")
        print(f"matched_rows: {len(rows)}")
        print(f"rows_to_delete: {len(to_delete)}")
        if to_delete:
            print(
                "sample:",
                ", ".join(f"{row['id']}:{row['name']}" for row in to_delete[:10]),
            )

        if args.dry_run:
            print("dry_run: no database changes written")
            return 0
        if not args.yes:
            raise ChannelManagerError("prune-tokens requires --yes")
        if not to_delete:
            print("no changes")
            return 0

        backup_path = backup_db(db_path, "prune-tokens")
        print(f"backup_created: {backup_path}")

        ids = [row["id"] for row in to_delete]
        sql = "delete from channels where id in ({})".format(",".join("?" for _ in ids))
        con.execute(sql, ids)
        con.commit()
        print(f"deleted_rows: {len(ids)}")
        return 0


def cmd_set_group(args: argparse.Namespace) -> int:
    return run_update(args, {"group": args.value}, "set-group")


def cmd_set_tag(args: argparse.Namespace) -> int:
    return run_update(args, {"tag": args.value}, "set-tag")


def cmd_set_status(args: argparse.Namespace, status: int, label: str) -> int:
    return run_update(args, {"status": status}, label)


def cmd_delete(args: argparse.Namespace) -> int:
    db_path = Path(args.db)
    filters = build_filters(args)
    require_targeting(filters, allow_all=args.all)
    where_sql, where_params = filters_to_where(filters)

    with connect_db(db_path) as con:
        ensure_channels_table(con)
        rows = con.execute(
            f"select id, name from channels{where_sql} order by id asc", where_params
        ).fetchall()
        if not rows:
            print("matched_rows: 0")
            return 0

        print(f"matched_rows: {len(rows)}")
        print("sample:", ", ".join(f"{row['id']}:{row['name']}" for row in rows[:10]))
        if args.dry_run:
            print("dry_run: no database changes written")
            return 0
        if not args.yes:
            raise ChannelManagerError("delete requires --yes")

        backup_path = backup_db(db_path, "delete")
        print(f"backup_created: {backup_path}")

        con.execute(f"delete from channels{where_sql}", where_params)
        con.commit()
        print("deleted_rows:", len(rows))
        return 0


def add_common_filter_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--ids", help="comma separated channel ids")
    parser.add_argument("--names", help="comma separated channel names")
    parser.add_argument("--name-contains", help="substring match on channel name")
    parser.add_argument("--group", help="filter by exact group value")
    parser.add_argument("--tag", help="filter by exact tag value")
    parser.add_argument("--status", type=int, help="filter by status code")
    parser.add_argument("--type", type=int, help="filter by channel type")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Manage channels stored in one-api.db",
    )
    parser.add_argument(
        "--db",
        default=str(DEFAULT_DB_PATH),
        help=f"path to SQLite database (default: {DEFAULT_DB_PATH})",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    stats_parser = subparsers.add_parser("stats", help="show channel statistics")
    stats_parser.set_defaults(func=cmd_stats)

    list_parser = subparsers.add_parser("list", help="list channels")
    add_common_filter_args(list_parser)
    list_parser.add_argument("--limit", type=int, default=50)
    list_parser.add_argument("--show-key", action="store_true")
    list_parser.set_defaults(func=cmd_list)

    import_parser = subparsers.add_parser(
        "import-tokens",
        help="import token_*.json files as channels",
    )
    import_parser.add_argument("--tokens-dir", default=str(SCRIPT_DIR))
    import_parser.add_argument("--pattern", default=DEFAULT_TOKEN_GLOB)
    import_parser.add_argument("--template-id", type=int)
    import_parser.add_argument("--default-group")
    import_parser.add_argument("--default-tag")
    import_parser.add_argument("--models", help="override models string")
    import_parser.add_argument("--update-existing", action="store_true")
    import_parser.add_argument("--limit", type=int)
    import_parser.add_argument("--dry-run", action="store_true")
    import_parser.set_defaults(func=cmd_import_tokens)

    export_parser = subparsers.add_parser(
        "export-tokens",
        help="export token-like channel keys to token_*.json files",
    )
    add_common_filter_args(export_parser)
    export_parser.add_argument(
        "--output-dir",
        default=str(DEFAULT_EXPORT_DIR),
        help=f"directory to write exported token files (default: {DEFAULT_EXPORT_DIR})",
    )
    export_parser.add_argument("--limit", type=int)
    export_parser.add_argument("--include-id", action="store_true")
    export_parser.add_argument("--dry-run", action="store_true")
    export_parser.set_defaults(func=cmd_export_tokens)

    prune_parser = subparsers.add_parser(
        "prune-tokens",
        help="delete channels whose names are not present in a token directory",
    )
    add_common_filter_args(prune_parser)
    prune_parser.add_argument("--tokens-dir", default=str(SCRIPT_DIR))
    prune_parser.add_argument("--pattern", default=DEFAULT_TOKEN_GLOB)
    prune_parser.add_argument("--limit", type=int)
    prune_parser.add_argument("--all", action="store_true")
    prune_parser.add_argument("--yes", action="store_true")
    prune_parser.add_argument("--dry-run", action="store_true")
    prune_parser.set_defaults(
        func=cmd_prune_tokens,
        type=CODex_CHANNEL_TYPE,
    )

    set_group_parser = subparsers.add_parser("set-group", help="update group")
    add_common_filter_args(set_group_parser)
    set_group_parser.add_argument("--value", required=True, help="new group value")
    set_group_parser.add_argument("--all", action="store_true")
    set_group_parser.add_argument("--dry-run", action="store_true")
    set_group_parser.set_defaults(func=cmd_set_group)

    set_tag_parser = subparsers.add_parser("set-tag", help="update tag")
    add_common_filter_args(set_tag_parser)
    set_tag_parser.add_argument("--value", required=True, help="new tag value")
    set_tag_parser.add_argument("--all", action="store_true")
    set_tag_parser.add_argument("--dry-run", action="store_true")
    set_tag_parser.set_defaults(func=cmd_set_tag)

    enable_parser = subparsers.add_parser("enable", help="set status=1")
    add_common_filter_args(enable_parser)
    enable_parser.add_argument("--all", action="store_true")
    enable_parser.add_argument("--dry-run", action="store_true")
    enable_parser.set_defaults(func=lambda args: cmd_set_status(args, 1, "enable"))

    disable_parser = subparsers.add_parser("disable", help="set status=2")
    add_common_filter_args(disable_parser)
    disable_parser.add_argument("--all", action="store_true")
    disable_parser.add_argument("--dry-run", action="store_true")
    disable_parser.set_defaults(func=lambda args: cmd_set_status(args, 2, "disable"))

    delete_parser = subparsers.add_parser("delete", help="delete channels")
    add_common_filter_args(delete_parser)
    delete_parser.add_argument("--all", action="store_true")
    delete_parser.add_argument("--yes", action="store_true")
    delete_parser.add_argument("--dry-run", action="store_true")
    delete_parser.set_defaults(func=cmd_delete)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args) or 0)
    except ChannelManagerError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("aborted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
