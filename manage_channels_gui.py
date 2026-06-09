#!/usr/bin/env python3
from __future__ import annotations

import contextlib
import io
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import manage_channels


class ChannelManagerGUI:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Channel Manager")
        self.root.geometry("1180x860")
        self.root.minsize(1000, 720)

        self.result_queue: queue.Queue[tuple[str, int, str, str]] = queue.Queue()
        self.running = False

        self.db_var = tk.StringVar(value=str(manage_channels.DEFAULT_DB_PATH))
        self.ids_var = tk.StringVar()
        self.names_var = tk.StringVar()
        self.name_contains_var = tk.StringVar()
        self.group_filter_var = tk.StringVar()
        self.tag_filter_var = tk.StringVar()
        self.status_var = tk.StringVar()
        self.type_var = tk.StringVar(value=str(manage_channels.CODex_CHANNEL_TYPE))
        self.limit_var = tk.StringVar(value="50")
        self.all_var = tk.BooleanVar(value=False)

        self.tokens_dir_var = tk.StringVar(value=str(Path.cwd()))
        self.tokens_pattern_var = tk.StringVar(value=manage_channels.DEFAULT_TOKEN_GLOB)
        self.output_dir_var = tk.StringVar(value=str(Path.cwd() / "exported_tokens"))
        self.template_id_var = tk.StringVar()
        self.default_group_var = tk.StringVar()
        self.default_tag_var = tk.StringVar()
        self.models_var = tk.StringVar()
        self.import_limit_var = tk.StringVar()
        self.update_existing_var = tk.BooleanVar(value=False)
        self.include_id_var = tk.BooleanVar(value=False)

        self.set_group_value_var = tk.StringVar()
        self.set_tag_value_var = tk.StringVar()

        self._build_ui()
        self.root.after(150, self._poll_results)

    def _build_ui(self) -> None:
        main = ttk.Frame(self.root, padding=12)
        main.pack(fill="both", expand=True)

        self._build_db_bar(main)
        self._build_filters_panel(main)
        self._build_tabs(main)
        self._build_output_panel(main)

    def _build_db_bar(self, parent: ttk.Widget) -> None:
        frame = ttk.LabelFrame(parent, text="Database", padding=10)
        frame.pack(fill="x", pady=(0, 10))

        ttk.Label(frame, text="DB Path").grid(row=0, column=0, sticky="w")
        ttk.Entry(frame, textvariable=self.db_var).grid(
            row=0, column=1, sticky="ew", padx=(8, 8)
        )
        ttk.Button(frame, text="Browse", command=self._choose_db).grid(row=0, column=2)
        ttk.Button(frame, text="Use Default", command=self._reset_db_path).grid(
            row=0, column=3, padx=(8, 0)
        )
        ttk.Button(frame, text="Stats", command=self._run_stats).grid(
            row=0, column=4, padx=(16, 0)
        )
        frame.columnconfigure(1, weight=1)

    def _build_filters_panel(self, parent: ttk.Widget) -> None:
        frame = ttk.LabelFrame(parent, text="Filters", padding=10)
        frame.pack(fill="x", pady=(0, 10))

        fields = [
            ("IDs", self.ids_var),
            ("Names", self.names_var),
            ("Name Contains", self.name_contains_var),
            ("Group", self.group_filter_var),
            ("Tag", self.tag_filter_var),
            ("Status", self.status_var),
            ("Type", self.type_var),
            ("Limit", self.limit_var),
        ]

        for index, (label, var) in enumerate(fields):
            row = index // 4
            col = (index % 4) * 2
            ttk.Label(frame, text=label).grid(row=row, column=col, sticky="w", padx=(0, 6))
            ttk.Entry(frame, textvariable=var, width=28).grid(
                row=row, column=col + 1, sticky="ew", padx=(0, 14), pady=(0, 6)
            )

        ttk.Checkbutton(frame, text="Allow All Targets", variable=self.all_var).grid(
            row=2, column=0, columnspan=2, sticky="w"
        )
        ttk.Button(
            frame,
            text="Clear Filters",
            command=self._clear_filters,
        ).grid(row=2, column=6, columnspan=2, sticky="e")

        for col in (1, 3, 5, 7):
            frame.columnconfigure(col, weight=1)

    def _build_tabs(self, parent: ttk.Widget) -> None:
        notebook = ttk.Notebook(parent)
        notebook.pack(fill="both", expand=True, pady=(0, 10))

        tab_overview = ttk.Frame(notebook, padding=12)
        tab_tokens = ttk.Frame(notebook, padding=12)
        tab_update = ttk.Frame(notebook, padding=12)

        notebook.add(tab_overview, text="Overview")
        notebook.add(tab_tokens, text="Token Sync")
        notebook.add(tab_update, text="Update / Delete")

        self._build_overview_tab(tab_overview)
        self._build_tokens_tab(tab_tokens)
        self._build_update_tab(tab_update)

    def _build_overview_tab(self, parent: ttk.Widget) -> None:
        frame = ttk.Frame(parent)
        frame.pack(fill="both", expand=True)

        ttk.Label(
            frame,
            text="Use the shared filters above, then run stats or list commands here.",
        ).pack(anchor="w", pady=(0, 12))

        actions = ttk.Frame(frame)
        actions.pack(fill="x")
        ttk.Button(actions, text="Stats", command=self._run_stats).pack(
            side="left"
        )
        ttk.Button(actions, text="List", command=self._run_list).pack(side="left", padx=(8, 0))
        ttk.Button(
            actions,
            text="List + Key",
            command=lambda: self._run_list(show_key=True),
        ).pack(side="left", padx=(8, 0))

    def _build_tokens_tab(self, parent: ttk.Widget) -> None:
        frame = ttk.Frame(parent)
        frame.pack(fill="both", expand=True)

        row = 0
        self._labeled_entry(frame, row, "Tokens Dir", self.tokens_dir_var, self._choose_tokens_dir)
        row += 1
        self._labeled_entry(frame, row, "Pattern", self.tokens_pattern_var)
        row += 1
        self._labeled_entry(frame, row, "Output Dir", self.output_dir_var, self._choose_output_dir)
        row += 1
        self._labeled_entry(frame, row, "Template ID", self.template_id_var)
        row += 1
        self._labeled_entry(frame, row, "Default Group", self.default_group_var)
        row += 1
        self._labeled_entry(frame, row, "Default Tag", self.default_tag_var)
        row += 1
        self._labeled_entry(frame, row, "Models Override", self.models_var)
        row += 1
        self._labeled_entry(frame, row, "Import Limit", self.import_limit_var)
        row += 1

        checks = ttk.Frame(frame)
        checks.grid(row=row, column=0, columnspan=3, sticky="w", pady=(4, 12))
        ttk.Checkbutton(checks, text="Update Existing Keys", variable=self.update_existing_var).pack(
            side="left"
        )
        ttk.Checkbutton(checks, text="Include ID In Export File", variable=self.include_id_var).pack(
            side="left", padx=(16, 0)
        )

        row += 1
        actions = ttk.LabelFrame(frame, text="Actions", padding=10)
        actions.grid(row=row, column=0, columnspan=3, sticky="ew", pady=(4, 0))

        ttk.Button(actions, text="Import Dry Run", command=lambda: self._run_import(True)).pack(
            side="left"
        )
        ttk.Button(actions, text="Import", command=lambda: self._run_import(False)).pack(
            side="left", padx=(8, 0)
        )
        ttk.Button(actions, text="Export Dry Run", command=lambda: self._run_export(True)).pack(
            side="left", padx=(24, 0)
        )
        ttk.Button(actions, text="Export", command=lambda: self._run_export(False)).pack(
            side="left", padx=(8, 0)
        )
        ttk.Button(actions, text="Prune Dry Run", command=lambda: self._run_prune(True)).pack(
            side="left", padx=(24, 0)
        )
        ttk.Button(actions, text="Prune", command=lambda: self._run_prune(False)).pack(
            side="left", padx=(8, 0)
        )

        frame.columnconfigure(1, weight=1)

    def _build_update_tab(self, parent: ttk.Widget) -> None:
        frame = ttk.Frame(parent)
        frame.pack(fill="both", expand=True)

        row = 0
        self._labeled_entry(frame, row, "Set Group Value", self.set_group_value_var)
        row += 1
        self._labeled_entry(frame, row, "Set Tag Value", self.set_tag_value_var)
        row += 1

        actions = ttk.LabelFrame(frame, text="Actions", padding=10)
        actions.grid(row=row, column=0, columnspan=3, sticky="ew", pady=(8, 0))

        ttk.Button(actions, text="Set Group Dry Run", command=lambda: self._run_set_group(True)).pack(
            side="left"
        )
        ttk.Button(actions, text="Set Group", command=lambda: self._run_set_group(False)).pack(
            side="left", padx=(8, 0)
        )
        ttk.Button(actions, text="Set Tag Dry Run", command=lambda: self._run_set_tag(True)).pack(
            side="left", padx=(24, 0)
        )
        ttk.Button(actions, text="Set Tag", command=lambda: self._run_set_tag(False)).pack(
            side="left", padx=(8, 0)
        )

        ttk.Separator(actions, orient="vertical").pack(side="left", fill="y", padx=16)

        ttk.Button(actions, text="Enable Dry Run", command=lambda: self._run_simple("enable", True)).pack(
            side="left"
        )
        ttk.Button(actions, text="Enable", command=lambda: self._run_simple("enable", False)).pack(
            side="left", padx=(8, 0)
        )
        ttk.Button(actions, text="Disable Dry Run", command=lambda: self._run_simple("disable", True)).pack(
            side="left", padx=(24, 0)
        )
        ttk.Button(actions, text="Disable", command=lambda: self._run_simple("disable", False)).pack(
            side="left", padx=(8, 0)
        )

        ttk.Separator(actions, orient="vertical").pack(side="left", fill="y", padx=16)

        ttk.Button(actions, text="Delete Dry Run", command=lambda: self._run_delete(True)).pack(
            side="left"
        )
        ttk.Button(actions, text="Delete", command=lambda: self._run_delete(False)).pack(
            side="left", padx=(8, 0)
        )

        frame.columnconfigure(1, weight=1)

    def _build_output_panel(self, parent: ttk.Widget) -> None:
        frame = ttk.LabelFrame(parent, text="Output", padding=8)
        frame.pack(fill="both", expand=True)

        toolbar = ttk.Frame(frame)
        toolbar.pack(fill="x", pady=(0, 6))
        self.status_label = ttk.Label(toolbar, text="Ready")
        self.status_label.pack(side="left")
        ttk.Button(toolbar, text="Clear", command=self._clear_output).pack(side="right")

        self.output = tk.Text(frame, wrap="word", font=("Consolas", 10))
        self.output.pack(fill="both", expand=True)

    def _labeled_entry(
        self,
        parent: ttk.Widget,
        row: int,
        label: str,
        variable: tk.StringVar,
        browse_command=None,
    ) -> None:
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", pady=(0, 6))
        ttk.Entry(parent, textvariable=variable).grid(
            row=row, column=1, sticky="ew", padx=(8, 8), pady=(0, 6)
        )
        if browse_command:
            ttk.Button(parent, text="Browse", command=browse_command).grid(
                row=row, column=2, sticky="ew", pady=(0, 6)
            )

    def _choose_db(self) -> None:
        path = filedialog.askopenfilename(
            title="Select one-api.db",
            filetypes=[("SQLite Database", "*.db *.sqlite *.sqlite3"), ("All Files", "*.*")],
        )
        if path:
            self.db_var.set(path)

    def _choose_tokens_dir(self) -> None:
        path = filedialog.askdirectory(title="Select token directory")
        if path:
            self.tokens_dir_var.set(path)

    def _choose_output_dir(self) -> None:
        path = filedialog.askdirectory(title="Select export directory")
        if path:
            self.output_dir_var.set(path)

    def _reset_db_path(self) -> None:
        self.db_var.set(str(manage_channels.resolve_default_db_path()))

    def _clear_filters(self) -> None:
        self.ids_var.set("")
        self.names_var.set("")
        self.name_contains_var.set("")
        self.group_filter_var.set("")
        self.tag_filter_var.set("")
        self.status_var.set("")
        self.type_var.set(str(manage_channels.CODex_CHANNEL_TYPE))
        self.limit_var.set("50")
        self.all_var.set(False)

    def _clear_output(self) -> None:
        self.output.delete("1.0", tk.END)

    def _append_output(self, text: str) -> None:
        self.output.insert(tk.END, text)
        if not text.endswith("\n"):
            self.output.insert(tk.END, "\n")
        self.output.see(tk.END)

    def _common_args(self, include_limit: bool = False) -> list[str]:
        args: list[str] = ["--db", self.db_var.get().strip()]

        if self.ids_var.get().strip():
            args += ["--ids", self.ids_var.get().strip()]
        if self.names_var.get().strip():
            args += ["--names", self.names_var.get().strip()]
        if self.name_contains_var.get().strip():
            args += ["--name-contains", self.name_contains_var.get().strip()]
        if self.group_filter_var.get().strip():
            args += ["--group", self.group_filter_var.get().strip()]
        if self.tag_filter_var.get().strip():
            args += ["--tag", self.tag_filter_var.get().strip()]
        if self.status_var.get().strip():
            args += ["--status", self.status_var.get().strip()]
        if self.type_var.get().strip():
            args += ["--type", self.type_var.get().strip()]
        if include_limit and self.limit_var.get().strip():
            args += ["--limit", self.limit_var.get().strip()]
        if self.all_var.get():
            args.append("--all")
        return args

    def _run_list(self, show_key: bool = False) -> None:
        args = ["--db", self.db_var.get().strip(), "list"] + self._common_args(include_limit=True)[2:]
        if show_key:
            args.append("--show-key")
        self._run_cli("List", args)

    def _run_stats(self) -> None:
        self._run_cli("Stats", ["--db", self.db_var.get().strip(), "stats"])

    def _run_import(self, dry_run: bool) -> None:
        args = [
            "--db",
            self.db_var.get().strip(),
            "import-tokens",
            "--tokens-dir",
            self.tokens_dir_var.get().strip(),
            "--pattern",
            self.tokens_pattern_var.get().strip(),
        ]
        if self.template_id_var.get().strip():
            args += ["--template-id", self.template_id_var.get().strip()]
        if self.default_group_var.get().strip():
            args += ["--default-group", self.default_group_var.get().strip()]
        if self.default_tag_var.get().strip():
            args += ["--default-tag", self.default_tag_var.get().strip()]
        if self.models_var.get().strip():
            args += ["--models", self.models_var.get().strip()]
        if self.import_limit_var.get().strip():
            args += ["--limit", self.import_limit_var.get().strip()]
        if self.update_existing_var.get():
            args.append("--update-existing")
        if dry_run:
            args.append("--dry-run")
        self._run_cli("Import Tokens", args)

    def _run_export(self, dry_run: bool) -> None:
        args = ["--db", self.db_var.get().strip(), "export-tokens"]
        args += self._common_args()[2:]
        args += ["--output-dir", self.output_dir_var.get().strip()]
        if self.import_limit_var.get().strip():
            args += ["--limit", self.import_limit_var.get().strip()]
        if self.include_id_var.get():
            args.append("--include-id")
        if dry_run:
            args.append("--dry-run")
        self._run_cli("Export Tokens", args)

    def _run_prune(self, dry_run: bool) -> None:
        args = ["--db", self.db_var.get().strip(), "prune-tokens"]
        args += self._common_args()[2:]
        args += [
            "--tokens-dir",
            self.tokens_dir_var.get().strip(),
            "--pattern",
            self.tokens_pattern_var.get().strip(),
        ]
        if self.import_limit_var.get().strip():
            args += ["--limit", self.import_limit_var.get().strip()]
        if dry_run:
            args.append("--dry-run")
        else:
            args.append("--yes")
        self._run_cli("Prune Tokens", args)

    def _run_set_group(self, dry_run: bool) -> None:
        value = self.set_group_value_var.get().strip()
        if not value:
            messagebox.showwarning("Missing value", "Set Group Value is required.")
            return
        args = ["--db", self.db_var.get().strip(), "set-group"]
        args += self._common_args()[2:]
        args += ["--value", value]
        if dry_run:
            args.append("--dry-run")
        self._run_cli("Set Group", args)

    def _run_set_tag(self, dry_run: bool) -> None:
        value = self.set_tag_value_var.get().strip()
        if not value:
            messagebox.showwarning("Missing value", "Set Tag Value is required.")
            return
        args = ["--db", self.db_var.get().strip(), "set-tag"]
        args += self._common_args()[2:]
        args += ["--value", value]
        if dry_run:
            args.append("--dry-run")
        self._run_cli("Set Tag", args)

    def _run_simple(self, command: str, dry_run: bool) -> None:
        args = ["--db", self.db_var.get().strip(), command]
        args += self._common_args()[2:]
        if dry_run:
            args.append("--dry-run")
        self._run_cli(command.title(), args)

    def _run_delete(self, dry_run: bool) -> None:
        args = ["--db", self.db_var.get().strip(), "delete"]
        args += self._common_args()[2:]
        if dry_run:
            args.append("--dry-run")
        else:
            args.append("--yes")
        self._run_cli("Delete", args)

    def _run_cli(self, title: str, argv: list[str]) -> None:
        if self.running:
            messagebox.showinfo("Busy", "Another task is still running.")
            return
        if not self.db_var.get().strip():
            messagebox.showwarning("Missing database", "Please choose a database file first.")
            return

        self.running = True
        self.status_label.config(text=f"Running: {title}")
        self._append_output(f"\n>>> {title}")
        self._append_output(" ".join(argv))

        def worker() -> None:
            stdout = io.StringIO()
            stderr = io.StringIO()
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                code = manage_channels.main(argv)
            self.result_queue.put((title, code, stdout.getvalue(), stderr.getvalue()))

        threading.Thread(target=worker, daemon=True).start()

    def _poll_results(self) -> None:
        try:
            while True:
                title, code, stdout, stderr = self.result_queue.get_nowait()
                if stdout.strip():
                    self._append_output(stdout.rstrip())
                if stderr.strip():
                    self._append_output(stderr.rstrip())
                self._append_output(f"[exit_code={code}]")
                self.status_label.config(text=f"Finished: {title}")
                self.running = False
        except queue.Empty:
            pass
        finally:
            self.root.after(150, self._poll_results)


def main() -> None:
    root = tk.Tk()
    style = ttk.Style(root)
    if "vista" in style.theme_names():
        style.theme_use("vista")
    ChannelManagerGUI(root)
    root.mainloop()


if __name__ == "__main__":
    main()
