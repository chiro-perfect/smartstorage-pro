import hashlib
import os
import re
import shutil
import sys
import threading
import unicodedata
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import customtkinter as ctk
from PIL import Image

try:
    import send2trash
except ImportError:
    send2trash = None

try:
    import winshell
except ImportError:
    winshell = None


FILE_CATEGORIES = {
    ".pdf": "Documents", ".doc": "Documents", ".docx": "Documents",
    ".odt": "Documents", ".rtf": "Documents", ".txt": "Documents",
    ".xls": "Documents", ".xlsx": "Documents", ".csv": "Documents",
    ".ppt": "Documents", ".pptx": "Documents",
    ".jpg": "Images", ".jpeg": "Images", ".png": "Images",
    ".gif": "Images", ".bmp": "Images", ".webp": "Images",
    ".svg": "Images", ".ico": "Images", ".heic": "Images",
    ".mp4": "Videos", ".mkv": "Videos", ".mov": "Videos",
    ".avi": "Videos", ".wmv": "Videos", ".webm": "Videos",
    ".mp3": "Audio", ".wav": "Audio", ".flac": "Audio",
    ".m4a": "Audio", ".aac": "Audio", ".ogg": "Audio",
    ".zip": "Archives", ".rar": "Archives", ".7z": "Archives",
    ".tar": "Archives", ".gz": "Archives",
    ".exe": "Installateurs", ".msi": "Installateurs", ".msix": "Installateurs",
    ".py": "Code", ".js": "Code", ".ts": "Code", ".html": "Code",
    ".css": "Code", ".java": "Code", ".c": "Code", ".cpp": "Code",
    ".cs": "Code", ".php": "Code", ".sql": "Code", ".json": "Code",
    ".xml": "Code", ".yaml": "Code", ".yml": "Code", ".md": "Code",
}


def file_category(path):
    return FILE_CATEGORIES.get(path.suffix.lower(), "Divers")


def available_destination(destination, reserved=()):
    candidate = destination
    number = 2
    while candidate.exists() or candidate in reserved:
        candidate = destination.with_name(
            f"{destination.stem} ({number}){destination.suffix}"
        )
        number += 1
    return candidate


def build_sort_plan(directory):
    directory = directory.resolve()
    files = sorted(
        (path for path in directory.iterdir() if path.is_file() and not path.is_symlink()),
        key=lambda path: path.name.casefold(),
    )
    reserved = set()
    plan = []
    for source in files:
        category_dir = directory / file_category(source)
        if category_dir.is_symlink():
            raise OSError(f"Le dossier « {category_dir.name} » est un lien symbolique.")
        destination = available_destination(category_dir / source.name, reserved)
        reserved.add(destination)
        plan.append((source, destination))
    return plan


def scan_directory_for_duplicates(directory):
    files_by_size = {}
    errors = 0

    def on_walk_error(_error):
        nonlocal errors
        errors += 1

    for root, dirs, filenames in os.walk(directory, followlinks=False, onerror=on_walk_error):
        dirs[:] = [name for name in dirs if not (Path(root) / name).is_symlink()]
        for filename in filenames:
            path = Path(root) / filename
            try:
                if path.is_symlink() or not path.is_file():
                    continue
                size = path.stat().st_size
                if size:
                    files_by_size.setdefault(size, []).append(path)
            except OSError:
                errors += 1

    duplicates = []
    for size, paths in files_by_size.items():
        if len(paths) < 2:
            continue
        hashes = {}
        for path in paths:
            try:
                digest = hashlib.sha256()
                with path.open("rb") as file:
                    for chunk in iter(lambda: file.read(1024 * 1024), b""):
                        digest.update(chunk)
                key = digest.digest()
                if key in hashes:
                    duplicates.append((hashes[key], path, size))
                else:
                    hashes[key] = path
            except OSError:
                errors += 1
    return duplicates, errors


def execute_sort_plan(directory, plan):
    directory = directory.resolve()
    moved = []
    errors = []
    for source, planned_destination in plan:
        try:
            if (
                source.parent != directory
                or source.is_symlink()
                or not source.is_file()
                or planned_destination.parent.parent != directory
                or planned_destination.parent.is_symlink()
            ):
                raise OSError("Le fichier ou sa destination a changé depuis l’aperçu.")
            planned_destination.parent.mkdir(exist_ok=True)
            destination = available_destination(planned_destination)
            shutil.move(str(source), str(destination))
            moved.append((source, destination))
        except OSError as exc:
            errors.append(f"{source.name} : {exc}")
    return moved, errors


def undo_sort_records(directory, records):
    directory = directory.resolve()
    restored = 0
    errors = []
    for original, sorted_path in reversed(records):
        try:
            if (
                original.parent != directory
                or sorted_path.parent.parent != directory
                or sorted_path.is_symlink()
                or not sorted_path.is_file()
            ):
                raise OSError("Le fichier trié n’est plus à son emplacement prévu.")
            destination = available_destination(original)
            shutil.move(str(sorted_path), str(destination))
            restored += 1
        except OSError as exc:
            errors.append(f"{original.name} : {exc}")
    return restored, errors


def format_size(size):
    value = float(size)
    for unit in ("o", "Ko", "Mo", "Go", "To"):
        if value < 1024 or unit == "To":
            return f"{value:.0f} {unit}" if unit == "o" else f"{value:.1f} {unit}"
        value /= 1024


def available_drives():
    if os.name != "nt":
        return ["/"]
    return [
        f"{letter}:\\"
        for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
        if os.path.exists(f"{letter}:\\")
    ]


def resolve_assistant_intent(command):
    normalized = unicodedata.normalize("NFKD", command.casefold())
    normalized = "".join(char for char in normalized if not unicodedata.combining(char))
    words = set(re.findall(r"[a-z0-9]+", normalized))

    if words & {"aide", "help", "commandes"}:
        return "help"
    if words & {"doublon", "doublons", "duplicate", "duplicates", "identique", "identiques"}:
        return "duplicates"
    if words & {"tri", "trier", "ranger", "organiser", "classer", "classement"}:
        return "sort"
    if words & {"disque", "disques", "lecteur", "lecteurs", "espace", "stockage", "etat", "capacite", "libre"}:
        return "storage"
    return "unknown"


class SmartStorageUltimate(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("SmartStorage Pro")
        bundle_dir = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
        if os.name == "nt":
            self.iconbitmap(str(bundle_dir / "logo.ico"))
        logo = Image.open(bundle_dir / "logo.ico").convert("RGBA")
        self.logo_image = ctk.CTkImage(light_image=logo, dark_image=logo, size=(38, 38))
        self.geometry("1180x780")
        self.minsize(900, 640)
        self.protocol("WM_DELETE_WINDOW", self.close_app)
        self.closing = False

        self.duplicates_list = []
        self.duplicate_dir = None
        self.sort_dir = None
        self.sort_plan = []
        self.sort_history = []
        self.busy = False

        self.configure_table_style()
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, padx=24, pady=(18, 12), sticky="ew")
        header.grid_columnconfigure(0, weight=1)
        brand = ctk.CTkFrame(header, fg_color="transparent")
        brand.grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(brand, text="", image=self.logo_image).pack(side="left", padx=(0, 10))
        title_box = ctk.CTkFrame(brand, fg_color="transparent")
        title_box.pack(side="left")
        ctk.CTkLabel(title_box, text="SmartStorage Pro", font=ctk.CTkFont(size=24, weight="bold")).pack(anchor="w")
        ctk.CTkLabel(title_box, text="Gestion de fichiers locale, simple et sûre", text_color="gray").pack(anchor="w")

        self.btn_undo = ctk.CTkButton(header, text="↶ Annuler le dernier tri", command=self.undo_last_action, state="disabled", width=190)
        self.btn_undo.grid(row=0, column=1, padx=(10, 14))
        ctk.CTkLabel(header, text="Thème").grid(row=0, column=2, padx=(4, 8))
        self.theme_menu = ctk.CTkOptionMenu(
            header,
            values=["Système", "Clair", "Sombre"],
            command=self.change_theme,
            width=110,
        )
        self.theme_menu.set("Système")
        self.theme_menu.grid(row=0, column=3)

        self.tabs = ctk.CTkTabview(self, corner_radius=14)
        self.tabs.grid(row=1, column=0, padx=22, pady=(0, 10), sticky="nsew")
        self.tab_home = self.tabs.add("Vue d’ensemble")
        self.tab_sort = self.tabs.add("Tri intelligent")
        self.tab_duplicates = self.tabs.add("Doublons")
        self.tab_assistant = self.tabs.add("Assistant local")
        self.setup_home_tab()
        self.setup_sort_tab()
        self.setup_duplicates_tab()
        self.setup_assistant_tab()

        footer = ctk.CTkFrame(self, corner_radius=12)
        footer.grid(row=2, column=0, padx=22, pady=(0, 16), sticky="ew")
        footer.grid_columnconfigure(0, weight=1)
        self.lbl_status = ctk.CTkLabel(footer, text="Prêt · vos fichiers restent sur cet ordinateur.", anchor="w")
        self.lbl_status.grid(row=0, column=0, padx=14, pady=10, sticky="ew")
        self.progress = ctk.CTkProgressBar(footer, mode="indeterminate", width=150)
        self.progress.grid(row=0, column=1, padx=14, pady=10)
        self.progress.grid_remove()
        self.refresh_all_storage_data()

    def setup_home_tab(self):
        self.tab_home.grid_columnconfigure(0, weight=1)
        self.tab_home.grid_rowconfigure(2, weight=1)
        intro = ctk.CTkFrame(self.tab_home, corner_radius=14)
        intro.grid(row=0, column=0, padx=12, pady=12, sticky="ew")
        intro.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(intro, text="Vos disques, en un coup d’œil", font=ctk.CTkFont(size=21, weight="bold")).grid(
            row=0, column=0, padx=18, pady=(16, 4), sticky="w"
        )
        ctk.CTkLabel(
            intro,
            text="SmartStorage n’analyse pas vos disques sans votre accord. Choisissez un dossier pour trier ou rechercher des doublons.",
            text_color="gray",
            wraplength=850,
            justify="left",
        ).grid(row=1, column=0, padx=18, pady=(0, 12), sticky="w")
        actions = ctk.CTkFrame(intro, fg_color="transparent")
        actions.grid(row=2, column=0, padx=14, pady=(0, 14), sticky="w")
        ctk.CTkButton(actions, text="Organiser un dossier", command=lambda: self.tabs.set("Tri intelligent")).pack(side="left", padx=4)
        ctk.CTkButton(actions, text="Rechercher des doublons", fg_color="transparent", border_width=1, command=lambda: self.tabs.set("Doublons")).pack(side="left", padx=4)
        ctk.CTkButton(
            actions,
            text="Vider la corbeille…",
            fg_color="transparent",
            border_width=1,
            command=self.empty_recycle_bin,
        ).pack(side="left", padx=4)
        ctk.CTkButton(
            actions,
            text="Actualiser les disques",
            fg_color="transparent",
            border_width=1,
            command=self.refresh_all_storage_data,
        ).pack(side="left", padx=4)

        self.disk_summary = ctk.CTkFrame(self.tab_home, fg_color="transparent")
        self.disk_summary.grid(row=1, column=0, padx=12, pady=(0, 8), sticky="ew")
        for column in range(3):
            self.disk_summary.grid_columnconfigure(column, weight=1, uniform="disk_stats")
        self.disk_summary_values = {}
        for column, (key, title, value) in enumerate((
            ("drives", "LECTEURS DÉTECTÉS", "—"),
            ("free", "ESPACE DISPONIBLE", "—"),
            ("total", "CAPACITÉ TOTALE", "—"),
        )):
            card = ctk.CTkFrame(self.disk_summary, corner_radius=12)
            card.grid(row=0, column=column, padx=5, pady=4, sticky="ew")
            ctk.CTkLabel(card, text=title, text_color="gray", font=ctk.CTkFont(size=11, weight="bold")).pack(
                anchor="w", padx=14, pady=(11, 2)
            )
            value_label = ctk.CTkLabel(card, text=value, font=ctk.CTkFont(size=20, weight="bold"))
            value_label.pack(anchor="w", padx=14, pady=(0, 11))
            self.disk_summary_values[key] = value_label

        self.disk_cards = ctk.CTkScrollableFrame(self.tab_home, label_text="Espace disque")
        self.disk_cards.grid(row=2, column=0, padx=12, pady=(0, 12), sticky="nsew")

    def refresh_all_storage_data(self):
        for widget in self.disk_cards.winfo_children():
            widget.destroy()
        drives = available_drives()
        total_capacity = 0
        total_free = 0
        visible_drives = 0
        for drive in drives:
            try:
                total, used, free = shutil.disk_usage(drive)
            except OSError as exc:
                ctk.CTkLabel(self.disk_cards, text=f"{drive} · Impossible de lire le disque : {exc}").pack(anchor="w", padx=14, pady=8)
                continue
            visible_drives += 1
            total_capacity += total
            total_free += free
            percent = used / total if total else 0
            card = ctk.CTkFrame(self.disk_cards, corner_radius=12)
            card.pack(fill="x", padx=10, pady=8)
            card.grid_columnconfigure(0, weight=1)
            ctk.CTkLabel(card, text=f"Lecteur {drive}", font=ctk.CTkFont(size=17, weight="bold")).grid(
                row=0, column=0, padx=16, pady=(13, 3), sticky="w"
            )
            ctk.CTkLabel(card, text=f"{percent:.0%} utilisé", text_color="gray").grid(
                row=0, column=1, padx=16, pady=(13, 3), sticky="e"
            )
            bar = ctk.CTkProgressBar(card, height=10)
            bar.configure(progress_color="#D99A28" if percent >= 0.75 else "#2FA572")
            bar.set(0)
            bar.grid(row=1, column=0, columnspan=2, padx=16, pady=8, sticky="ew")
            self.animate_disk_bar(bar, percent)
            ctk.CTkLabel(
                card,
                text=f"{format_size(used)} utilisés  ·  {format_size(free)} libres  ·  {format_size(total)} au total",
                text_color="gray",
            ).grid(row=2, column=0, columnspan=2, padx=16, pady=(0, 13), sticky="w")
        if not visible_drives:
            ctk.CTkLabel(self.disk_cards, text="Aucun disque disponible à afficher.").pack(padx=14, pady=14)
        self.disk_summary_values["drives"].configure(text=str(visible_drives))
        self.disk_summary_values["free"].configure(text=format_size(total_free))
        self.disk_summary_values["total"].configure(text=format_size(total_capacity))
        if not self.busy:
            self.lbl_status.configure(text="Vue des disques actualisée · aucune analyse de fichiers en arrière-plan.")

    def animate_disk_bar(self, bar, target, step=0):
        if not bar.winfo_exists():
            return
        bar.set(target * step / 12)
        if step < 12:
            self.after(18, self.animate_disk_bar, bar, target, step + 1)

    def empty_recycle_bin(self):
        if self.busy:
            return
        if winshell is None:
            messagebox.showwarning("Corbeille", "La gestion de la corbeille Windows n’est pas disponible.")
            return
        if not messagebox.askyesno(
            "Vider la corbeille",
            "Cette action supprime définitivement son contenu. Continuer ?",
        ):
            return
        try:
            winshell.recycle_bin().empty(confirm=False, show_progress=True, sound=False)
        except OSError as exc:
            messagebox.showerror("Corbeille", f"Impossible de vider la corbeille :\n{exc}")
            return
        self.lbl_status.configure(text="Corbeille vidée.")
        messagebox.showinfo("Corbeille", "La corbeille a été vidée.")

    def setup_sort_tab(self):
        self.tab_sort.grid_columnconfigure(0, weight=1)
        self.tab_sort.grid_rowconfigure(2, weight=1)
        toolbar = ctk.CTkFrame(self.tab_sort, corner_radius=12)
        toolbar.grid(row=0, column=0, padx=12, pady=12, sticky="ew")
        toolbar.grid_columnconfigure(0, weight=1)
        self.lbl_sort_dir = ctk.CTkLabel(toolbar, text="Sélectionnez un dossier à organiser", anchor="w", text_color="gray")
        self.lbl_sort_dir.grid(row=0, column=0, padx=14, pady=12, sticky="ew")
        self.btn_choose_sort = ctk.CTkButton(toolbar, text="Choisir un dossier", command=self.select_sort_dir)
        self.btn_choose_sort.grid(row=0, column=1, padx=6, pady=10)
        self.btn_preview = ctk.CTkButton(toolbar, text="Prévisualiser", command=self.preview_sort)
        self.btn_preview.grid(row=0, column=2, padx=6, pady=10)
        self.btn_sort = ctk.CTkButton(toolbar, text="Lancer le tri", command=self.run_sort, state="disabled")
        self.btn_sort.grid(row=0, column=3, padx=(6, 12), pady=10)

        filters = ctk.CTkFrame(self.tab_sort, fg_color="transparent")
        filters.grid(row=1, column=0, padx=14, pady=(0, 8), sticky="ew")
        filters.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(filters, text="Filtrer l’aperçu").grid(row=0, column=0, padx=(0, 10))
        self.sort_filter = ctk.CTkEntry(filters, placeholder_text="Rechercher un nom ou une catégorie…")
        self.sort_filter.grid(row=0, column=1, sticky="ew")
        self.sort_filter.bind("<KeyRelease>", self.filter_sort_preview)
        self.lbl_sort_count = ctk.CTkLabel(filters, text="0 fichier")
        self.lbl_sort_count.grid(row=0, column=2, padx=12)

        frame = ctk.CTkFrame(self.tab_sort, corner_radius=12)
        frame.grid(row=2, column=0, padx=12, pady=(0, 12), sticky="nsew")
        frame.grid_rowconfigure(0, weight=1)
        frame.grid_columnconfigure(0, weight=1)
        self.tree_sort = ttk.Treeview(frame, columns=("name", "category", "destination"), show="headings")
        self.tree_sort.heading("name", text="Fichier")
        self.tree_sort.heading("category", text="Catégorie")
        self.tree_sort.heading("destination", text="Destination prévue")
        self.tree_sort.column("name", width=360)
        self.tree_sort.column("category", width=150, anchor="center")
        self.tree_sort.column("destination", width=340)
        self.tree_sort.grid(row=0, column=0, sticky="nsew", padx=(8, 0), pady=8)
        scrollbar = ttk.Scrollbar(frame, orient="vertical", command=self.tree_sort.yview)
        scrollbar.grid(row=0, column=1, sticky="ns", padx=(0, 8), pady=8)
        self.tree_sort.configure(yscrollcommand=scrollbar.set)
        ctk.CTkLabel(
            self.tab_sort,
            text="Classement local par extension · seuls les fichiers directement dans ce dossier sont déplacés · aucun écrasement.",
            text_color="gray",
            wraplength=950,
        ).grid(row=3, column=0, padx=14, pady=(0, 10), sticky="w")

    def setup_duplicates_tab(self):
        self.tab_duplicates.grid_columnconfigure(0, weight=1)
        self.tab_duplicates.grid_rowconfigure(1, weight=1)
        toolbar = ctk.CTkFrame(self.tab_duplicates, corner_radius=12)
        toolbar.grid(row=0, column=0, padx=12, pady=12, sticky="ew")
        toolbar.grid_columnconfigure(0, weight=1)
        self.lbl_duplicate_dir = ctk.CTkLabel(toolbar, text="Choisissez le dossier à analyser", text_color="gray", anchor="w")
        self.lbl_duplicate_dir.grid(row=0, column=0, padx=14, pady=12, sticky="ew")
        self.btn_choose_duplicate = ctk.CTkButton(toolbar, text="Choisir un dossier", command=self.select_duplicate_dir)
        self.btn_choose_duplicate.grid(row=0, column=1, padx=6, pady=10)
        self.btn_scan_duplicates = ctk.CTkButton(toolbar, text="Analyser", command=self.scan_duplicates)
        self.btn_scan_duplicates.grid(row=0, column=2, padx=6, pady=10)
        self.btn_delete_duplicates = ctk.CTkButton(
            toolbar,
            text="Mettre à la corbeille",
            fg_color="#B54747",
            hover_color="#963A3A",
            command=self.delete_selected_duplicates,
            state="disabled",
        )
        self.btn_delete_duplicates.grid(row=0, column=3, padx=(6, 12), pady=10)
        frame = ctk.CTkFrame(self.tab_duplicates, corner_radius=12)
        frame.grid(row=1, column=0, padx=12, pady=(0, 12), sticky="nsew")
        frame.grid_rowconfigure(0, weight=1)
        frame.grid_columnconfigure(0, weight=1)
        self.tree_duplicates = ttk.Treeview(frame, columns=("name", "size", "original", "copy"), show="headings")
        for column, heading in (
            ("name", "Nom"),
            ("size", "Taille"),
            ("original", "Conserver"),
            ("copy", "Doublon sélectionnable"),
        ):
            self.tree_duplicates.heading(column, text=heading)
        self.tree_duplicates.column("name", width=180)
        self.tree_duplicates.column("size", width=90, anchor="e")
        self.tree_duplicates.column("original", width=330)
        self.tree_duplicates.column("copy", width=330)
        self.tree_duplicates.grid(row=0, column=0, sticky="nsew", padx=(8, 0), pady=8)
        scrollbar = ttk.Scrollbar(frame, orient="vertical", command=self.tree_duplicates.yview)
        scrollbar.grid(row=0, column=1, sticky="ns", padx=(0, 8), pady=8)
        self.tree_duplicates.configure(yscrollcommand=scrollbar.set)
        self.tree_duplicates.bind("<<TreeviewSelect>>", self.on_duplicate_selection)
        ctk.CTkLabel(
            self.tab_duplicates,
            text="L’analyse reste dans le dossier choisi. Les éléments supprimés passent par la corbeille Windows.",
            text_color="gray",
            wraplength=950,
        ).grid(row=2, column=0, padx=14, pady=(0, 10), sticky="w")

    def setup_assistant_tab(self):
        self.tab_assistant.grid_columnconfigure(0, weight=1)
        self.tab_assistant.grid_rowconfigure(0, weight=1)
        self.chat_box = ctk.CTkTextbox(self.tab_assistant, wrap="word", font=("Segoe UI", 13))
        self.chat_box.grid(row=0, column=0, padx=12, pady=12, sticky="nsew")
        self.chat_box.insert(
            "end",
            "Bonjour ! Je suis l’assistant hors ligne de SmartStorage.\n"
            "Je peux actualiser les disques, préparer un tri ou rechercher les doublons dans un dossier choisi.\n"
            "Les commandes sont reconnues localement : aucun modèle d’IA ni service externe n’est utilisé.\n",
        )
        self.chat_box.configure(state="disabled")
        quick_actions = ctk.CTkFrame(self.tab_assistant, fg_color="transparent")
        quick_actions.grid(row=1, column=0, padx=12, pady=(0, 8), sticky="ew")
        quick_prompts = (
            ("État des disques", "État de mes disques"),
            ("Trier un dossier", "Organiser un dossier"),
            ("Chercher des doublons", "Rechercher les doublons"),
        )
        for column, (label, prompt) in enumerate(quick_prompts):
            ctk.CTkButton(
                quick_actions,
                text=label,
                command=lambda value=prompt: self.send_chat_command(command=value),
                height=32,
            ).grid(row=0, column=column, padx=(0, 7), sticky="ew")
            quick_actions.grid_columnconfigure(column, weight=1)
        controls = ctk.CTkFrame(self.tab_assistant, corner_radius=12)
        controls.grid(row=2, column=0, padx=12, pady=(0, 12), sticky="ew")
        controls.grid_columnconfigure(0, weight=1)
        self.chat_entry = ctk.CTkEntry(controls, placeholder_text="Ex. : état des disques, trier un dossier…")
        self.chat_entry.grid(row=0, column=0, padx=(10, 6), pady=10, sticky="ew")
        self.chat_entry.bind("<Return>", self.send_chat_command)
        ctk.CTkButton(controls, text="Envoyer", command=self.send_chat_command).grid(row=0, column=1, padx=(6, 10), pady=10)

    def change_theme(self, choice):
        ctk.set_appearance_mode({"Système": "System", "Clair": "Light", "Sombre": "Dark"}[choice])
        self.configure_table_style()

    def configure_table_style(self):
        style = ttk.Style(self)
        style.theme_use("clam")
        dark = ctk.get_appearance_mode().lower() == "dark"
        background = "#202a36" if dark else "#ffffff"
        foreground = "#e8edf4" if dark else "#243447"
        heading = "#293748" if dark else "#eef2f7"
        selected = "#1f6aa5"
        style.configure(
            "Treeview",
            background=background,
            fieldbackground=background,
            foreground=foreground,
            rowheight=32,
            borderwidth=0,
            font=("Segoe UI", 10),
        )
        style.configure(
            "Treeview.Heading",
            background=heading,
            foreground=foreground,
            font=("Segoe UI", 10, "bold"),
            relief="flat",
        )
        style.map(
            "Treeview",
            background=[("selected", selected)],
            foreground=[("selected", "#ffffff")],
        )
        style.map("Treeview.Heading", background=[("active", selected)], foreground=[("active", "#ffffff")])

    def set_busy(self, busy, status):
        self.busy = busy
        self.lbl_status.configure(text=status)
        if busy:
            self.progress.grid()
            self.progress.start()
        else:
            self.progress.stop()
            self.progress.grid_remove()

    def post_to_ui(self, callback, *args):
        if not self.closing:
            self.after(0, lambda: callback(*args))

    def select_sort_dir(self):
        if self.busy:
            return False
        selected = filedialog.askdirectory(title="Choisir le dossier à organiser")
        if not selected:
            return False
        self.sort_dir = Path(selected)
        self.lbl_sort_dir.configure(text=str(self.sort_dir), text_color=("gray10", "gray90"))
        self.preview_sort()
        return True

    def preview_sort(self):
        if self.busy:
            return
        if self.sort_dir is None or not self.sort_dir.is_dir():
            messagebox.showwarning("Tri intelligent", "Choisissez un dossier existant.")
            return
        directory = self.sort_dir
        self.sort_plan = []
        self.btn_choose_sort.configure(state="disabled")
        self.btn_preview.configure(state="disabled")
        self.btn_sort.configure(state="disabled")
        self.set_busy(True, "Préparation de l’aperçu…")

        def worker():
            try:
                plan = build_sort_plan(directory)
                self.post_to_ui(self.finish_sort_preview, directory, plan, None)
            except OSError as exc:
                self.post_to_ui(self.finish_sort_preview, directory, [], str(exc))

        threading.Thread(target=worker, daemon=True).start()

    def finish_sort_preview(self, directory, plan, error):
        if self.sort_dir != directory:
            return
        self.btn_choose_sort.configure(state="normal")
        self.btn_preview.configure(state="normal")
        self.sort_plan = plan
        self.render_sort_preview()
        self.btn_sort.configure(state="normal" if plan and error is None else "disabled")
        if error:
            self.lbl_sort_count.configure(text="Aperçu impossible")
            self.set_busy(False, f"Erreur pendant l’aperçu : {error}")
        else:
            self.set_busy(False, f"Aperçu prêt · {len(plan)} fichier(s) · rien n’a été déplacé.")

    def render_sort_preview(self):
        query = self.sort_filter.get().casefold().strip()
        self.tree_sort.delete(*self.tree_sort.get_children())
        visible = 0
        for source, destination in self.sort_plan:
            category = destination.parent.name
            if query and query not in source.name.casefold() and query not in category.casefold():
                continue
            self.tree_sort.insert("", "end", values=(source.name, category, destination.relative_to(self.sort_dir)))
            visible += 1
        self.lbl_sort_count.configure(text=f"{visible} / {len(self.sort_plan)} fichier(s)")

    def filter_sort_preview(self, _event=None):
        self.render_sort_preview()

    def run_sort(self):
        if self.busy or not self.sort_plan or self.sort_dir is None:
            return
        count = len(self.sort_plan)
        if not messagebox.askyesno(
            "Confirmer le tri",
            f"Classer {count} fichier(s) dans des sous-dossiers ?\n\n"
            f"{self.sort_dir}\n\nLes fichiers existants ne seront pas écrasés.",
        ):
            return
        directory, plan = self.sort_dir, list(self.sort_plan)
        self.btn_choose_sort.configure(state="disabled")
        self.btn_preview.configure(state="disabled")
        self.btn_sort.configure(state="disabled")
        self.set_busy(True, f"Tri en cours · {count} fichier(s)…")

        def worker():
            moved, errors = execute_sort_plan(directory, plan)
            self.post_to_ui(self.finish_sort, directory, count, moved, errors)

        threading.Thread(target=worker, daemon=True).start()

    def finish_sort(self, directory, count, moved, errors):
        if moved:
            self.sort_history.append((directory, moved))
            self.btn_undo.configure(state="normal")
        self.sort_plan = []
        self.tree_sort.delete(*self.tree_sort.get_children())
        self.lbl_sort_count.configure(text="0 fichier")
        self.btn_choose_sort.configure(state="normal")
        self.btn_preview.configure(state="normal")
        self.btn_sort.configure(state="disabled")
        self.refresh_all_storage_data()
        self.set_busy(False, f"Tri terminé · {len(moved)}/{count} fichier(s) classé(s).")
        if errors:
            messagebox.showwarning(
                "Tri partiel",
                f"{len(moved)} fichier(s) classé(s), {len(errors)} erreur(s).\n\n"
                + "\n".join(errors[:8]),
            )
        elif moved:
            messagebox.showinfo("Tri terminé", f"{len(moved)} fichier(s) classé(s). Vous pouvez annuler cette action.")
        else:
            messagebox.showinfo("Tri", "Aucun fichier n’a été déplacé.")

    def undo_last_action(self):
        if self.busy or not self.sort_history:
            return
        directory, records = self.sort_history[-1]
        self.btn_choose_sort.configure(state="disabled")
        self.btn_preview.configure(state="disabled")
        self.set_busy(True, "Annulation du dernier tri…")

        def worker():
            restored, errors = undo_sort_records(directory, records)
            self.post_to_ui(self.finish_undo, restored, errors)

        threading.Thread(target=worker, daemon=True).start()

    def finish_undo(self, restored, errors):
        if not errors:
            self.sort_history.pop()
        elif restored:
            self.sort_history[-1] = (
                self.sort_history[-1][0],
                [(source, destination) for source, destination in self.sort_history[-1][1]
                 if destination.exists()],
            )
        self.btn_undo.configure(state="normal" if self.sort_history else "disabled")
        self.refresh_all_storage_data()
        self.btn_choose_sort.configure(state="normal")
        self.btn_preview.configure(state="normal")
        self.set_busy(False, f"Annulation terminée · {restored} fichier(s) restauré(s).")
        if errors:
            messagebox.showwarning("Annulation partielle", "\n".join(errors[:8]))

    def select_duplicate_dir(self):
        if self.busy:
            return False
        selected = filedialog.askdirectory(title="Choisir le dossier à analyser")
        if not selected:
            return False
        self.duplicate_dir = Path(selected)
        self.lbl_duplicate_dir.configure(text=str(self.duplicate_dir), text_color=("gray10", "gray90"))
        self.tree_duplicates.delete(*self.tree_duplicates.get_children())
        self.duplicates_list = []
        self.btn_delete_duplicates.configure(state="disabled")
        return True

    def scan_duplicates(self):
        if self.busy:
            return
        if self.duplicate_dir is None or not self.duplicate_dir.is_dir():
            messagebox.showwarning("Doublons", "Choisissez un dossier existant.")
            return
        directory = self.duplicate_dir
        self.btn_scan_duplicates.configure(state="disabled")
        self.btn_choose_duplicate.configure(state="disabled")
        self.btn_delete_duplicates.configure(state="disabled")
        self.set_busy(True, "Recherche de doublons dans le dossier choisi…")

        def worker():
            try:
                duplicates, errors = scan_directory_for_duplicates(directory)
                self.post_to_ui(self.finish_duplicate_scan, duplicates, errors, None)
            except OSError as exc:
                self.post_to_ui(self.finish_duplicate_scan, [], 0, str(exc))

        threading.Thread(target=worker, daemon=True).start()

    def finish_duplicate_scan(self, duplicates, errors, failure):
        self.btn_scan_duplicates.configure(state="normal")
        self.btn_choose_duplicate.configure(state="normal")
        self.tree_duplicates.delete(*self.tree_duplicates.get_children())
        self.duplicates_list = duplicates
        for index, (original, duplicate, size) in enumerate(duplicates):
            self.tree_duplicates.insert(
                "",
                "end",
                iid=str(index),
                values=(duplicate.name, format_size(size), original, duplicate),
            )
        self.set_busy(False, "Analyse impossible." if failure else f"Analyse terminée · {len(duplicates)} doublon(s).")
        if failure:
            messagebox.showerror("Doublons", failure)
        elif errors:
            messagebox.showwarning(
                "Analyse partielle",
                f"{len(duplicates)} doublon(s) trouvé(s). Certains fichiers étaient inaccessibles ({errors}).",
            )
        elif not duplicates:
            messagebox.showinfo("Doublons", "Aucun doublon trouvé dans ce dossier.")
        self.on_duplicate_selection()

    def on_duplicate_selection(self, _event=None):
        enabled = bool(self.tree_duplicates.selection()) and send2trash is not None and not self.busy
        self.btn_delete_duplicates.configure(state="normal" if enabled else "disabled")

    def delete_selected_duplicates(self):
        selected = self.tree_duplicates.selection()
        if self.busy or not selected:
            return
        if send2trash is None:
            messagebox.showerror(
                "Corbeille indisponible",
                "Le déplacement vers la corbeille nécessite send2trash. Aucun fichier n’a été supprimé.",
            )
            return
        indices = sorted((int(item) for item in selected), reverse=True)
        names = [self.duplicates_list[index][1].name for index in indices]
        if not messagebox.askyesno(
            "Confirmer",
            f"Mettre {len(indices)} doublon(s) sélectionné(s) à la corbeille ?\n\n"
            + "\n".join(names[:8]),
        ):
            return
        self.btn_delete_duplicates.configure(state="disabled")
        self.btn_scan_duplicates.configure(state="disabled")
        self.btn_choose_duplicate.configure(state="disabled")
        self.set_busy(True, "Déplacement des doublons sélectionnés vers la corbeille…")

        def worker():
            removed = []
            errors = []
            for index in indices:
                path = self.duplicates_list[index][1]
                try:
                    if path.is_symlink() or not path.is_file():
                        raise OSError("le fichier n’est plus disponible")
                    send2trash.send2trash(str(path))
                    removed.append(index)
                except OSError as exc:
                    errors.append(f"{path.name} : {exc}")
            self.post_to_ui(self.finish_duplicate_delete, removed, errors)

        threading.Thread(target=worker, daemon=True).start()

    def finish_duplicate_delete(self, removed, errors):
        for index in sorted(removed, reverse=True):
            self.duplicates_list.pop(index)
        self.tree_duplicates.delete(*self.tree_duplicates.get_children())
        for index, (original, duplicate, size) in enumerate(self.duplicates_list):
            self.tree_duplicates.insert(
                "", "end", iid=str(index),
                values=(duplicate.name, format_size(size), original, duplicate),
            )
        self.btn_scan_duplicates.configure(state="normal")
        self.btn_choose_duplicate.configure(state="normal")
        self.set_busy(False, f"{len(removed)} doublon(s) déplacé(s) vers la corbeille.")
        self.on_duplicate_selection()
        if errors:
            messagebox.showwarning("Suppression partielle", "\n".join(errors[:8]))

    def send_chat_command(self, _event=None, command=None):
        command = (self.chat_entry.get() if command is None else command).strip()
        if not command:
            return "break"
        self.chat_entry.delete(0, "end")
        self.append_chat(f"Vous : {command}")
        intent = resolve_assistant_intent(command)
        if self.busy:
            self.append_chat("SmartStorage : une opération est en cours. Réessayez lorsqu’elle sera terminée.")
        elif intent == "storage":
            self.append_chat("SmartStorage : la vue des disques est actualisée dans l’onglet « Vue d’ensemble ».")
            self.refresh_all_storage_data()
        elif intent == "duplicates":
            self.tabs.set("Doublons")
            if self.select_duplicate_dir():
                self.append_chat("SmartStorage : analyse des doublons lancée dans le dossier choisi.")
                self.scan_duplicates()
            else:
                self.append_chat("SmartStorage : sélection du dossier annulée.")
        elif intent == "sort":
            self.tabs.set("Tri intelligent")
            if self.select_sort_dir():
                self.append_chat("SmartStorage : aperçu préparé. Vérifiez la liste avant de confirmer le tri.")
            else:
                self.append_chat("SmartStorage : sélection du dossier annulée.")
        elif intent == "help":
            self.append_chat("SmartStorage : essayez « état des disques », « organiser un dossier » ou « rechercher les doublons ».")
        else:
            self.append_chat("SmartStorage : je n’ai pas reconnu la demande. Essayez « état des disques », « organiser un dossier » ou « rechercher les doublons ».")
        return "break"

    def append_chat(self, text):
        self.chat_box.configure(state="normal")
        self.chat_box.insert("end", text + "\n\n")
        self.chat_box.see("end")
        self.chat_box.configure(state="disabled")

    def close_app(self):
        self.closing = True
        self.destroy()


if __name__ == "__main__":
    app = SmartStorageUltimate()
    app.mainloop()
