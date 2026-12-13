"""Interactive party roster table and campaign preset controls."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import flet as ft

from src.core.config_manager import CampaignPreset, PartyMember
from src.ui.theme import AppColors, safe_update


@dataclass
class _RosterRowControls:
    """Tracks mutable Flet controls for a single party roster row."""

    player_field: ft.TextField
    character_field: ft.TextField
    role_field: ft.TextField
    dm_checkbox: ft.Checkbox
    row_container: ft.Container


class RosterTable(ft.Container):
    """Editable party roster table with campaign preset management."""

    def __init__(
        self,
        *,
        on_select_preset: Callable[[str], None],
        on_save_preset: Callable[[str, list[PartyMember]], None],
        on_delete_preset: Callable[[str], None],
    ) -> None:
        """Initialize the party roster editor.

        Args:
            on_select_preset: Callback invoked when a preset is selected from the dropdown.
            on_save_preset: Callback invoked to save the current rows under a preset name.
            on_delete_preset: Callback invoked to delete the selected preset.
        """
        self._on_select_preset = on_select_preset
        self._on_save_preset = on_save_preset
        self._on_delete_preset = on_delete_preset
        self._rows: list[_RosterRowControls] = []

        self._preset_dropdown = ft.Dropdown(
            label="Campaign Preset",
            hint_text="Choose a saved preset",
            width=220,
            on_select=self._handle_preset_select,
        )
        self._preset_name_field = ft.TextField(
            label="Preset Name",
            hint_text="e.g. Curse of Strahd",
            width=210,
            dense=True,
        )
        save_preset_btn = ft.FilledButton(
            content="Save Preset",
            icon=ft.Icons.SAVE,
            on_click=self._handle_save_preset_click,
        )
        delete_preset_btn = ft.IconButton(
            icon=ft.Icons.DELETE_OUTLINE,
            tooltip="Delete selected preset",
            icon_color=AppColors.ERROR,
            on_click=self._handle_delete_preset_click,
        )

        self._rows_column = ft.Column(spacing=8)

        add_member_btn = ft.OutlinedButton(
            content="Add Member",
            icon=ft.Icons.ADD,
            on_click=lambda _: self.add_member_row(),
        )

        preset_bar = ft.Row(
            controls=[
                self._preset_dropdown,
                self._preset_name_field,
                save_preset_btn,
                delete_preset_btn,
            ],
            wrap=True,
            spacing=10,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        )

        header_row = ft.Row(
            controls=[
                ft.Text("Player Name", size=12, weight=ft.FontWeight.W_600, expand=2),
                ft.Text("Character Name", size=12, weight=ft.FontWeight.W_600, expand=2),
                ft.Text("Class / Role", size=12, weight=ft.FontWeight.W_600, expand=2),
                ft.Text("DM", size=12, weight=ft.FontWeight.W_600, width=44),
                ft.Container(width=40),
            ],
            spacing=8,
        )

        super().__init__(
            content=ft.Column(
                controls=[
                    ft.Row(
                        controls=[
                            ft.Text("Party Roster", size=15, weight=ft.FontWeight.W_600),
                            add_member_btn,
                        ],
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    ),
                    preset_bar,
                    header_row,
                    self._rows_column,
                ],
                spacing=10,
            ),
            padding=ft.Padding.all(16),
            bgcolor=AppColors.SURFACE,
            border=ft.Border.all(1, AppColors.BORDER),
            border_radius=12,
        )

    def load_state(
        self,
        presets: list[CampaignPreset],
        active_preset: str | None,
        members: list[PartyMember],
    ) -> None:
        """Populate preset dropdown and editable party rows from config state.

        Args:
            presets: Available saved campaign presets.
            active_preset: Currently active preset name, if any.
            members: Party members to display in the table.
        """
        self._preset_dropdown.options = [
            ft.dropdown.Option(key=preset.name, text=preset.name) for preset in presets
        ]
        self._preset_dropdown.value = active_preset
        self._preset_name_field.value = active_preset or ""
        self.set_members(members)
        safe_update(self)

    def set_members(self, members: list[PartyMember]) -> None:
        """Replace all roster rows with the supplied list of party members.

        Args:
            members: Members to render; adds one blank row when empty.
        """
        self._rows.clear()
        self._rows_column.controls.clear()
        if not members:
            self.add_member_row(update_ui=False)
        else:
            for member in members:
                self.add_member_row(member, update_ui=False)
        safe_update(self)

    def add_member_row(
        self,
        member: PartyMember | None = None,
        *,
        update_ui: bool = True,
    ) -> None:
        """Append a new editable row to the roster table.

        Args:
            member: Optional initial values for the row.
            update_ui: Whether to call ``self.update()`` immediately.
        """
        player_field = ft.TextField(
            value=member.player_name if member else "",
            hint_text="Player",
            dense=True,
            expand=2,
        )
        character_field = ft.TextField(
            value=member.character_name if member else "",
            hint_text="Character",
            dense=True,
            expand=2,
        )
        role_field = ft.TextField(
            value=member.role_or_class if member else "",
            hint_text="Class / Role",
            dense=True,
            expand=2,
        )
        dm_checkbox = ft.Checkbox(
            value=member.is_dm if member else False,
            tooltip="Dungeon Master",
            width=44,
        )

        row_holder: list[_RosterRowControls] = []

        def remove_row() -> None:
            if not row_holder:
                return
            target = row_holder[0]
            if target in self._rows:
                self._rows.remove(target)
            if target.row_container in self._rows_column.controls:
                self._rows_column.controls.remove(target.row_container)
            if not self._rows:
                self.add_member_row(update_ui=False)
            safe_update(self)

        delete_btn = ft.IconButton(
            icon=ft.Icons.CLOSE,
            tooltip="Remove participant",
            icon_size=18,
            on_click=remove_row,
            width=40,
        )

        row_container = ft.Container(
            content=ft.Row(
                controls=[
                    player_field,
                    character_field,
                    role_field,
                    dm_checkbox,
                    delete_btn,
                ],
                spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            )
        )

        row_controls = _RosterRowControls(
            player_field=player_field,
            character_field=character_field,
            role_field=role_field,
            dm_checkbox=dm_checkbox,
            row_container=row_container,
        )
        row_holder.append(row_controls)
        self._rows.append(row_controls)
        self._rows_column.controls.append(row_container)

        if update_ui:
            safe_update(self)

    def get_members(self) -> list[PartyMember]:
        """Collect all non-empty rows into validated ``PartyMember`` instances.

        Returns:
            List of configured party members (skipping rows with blank player names).
        """
        members: list[PartyMember] = []
        for row in self._rows:
            player_name = (row.player_field.value or "").strip()
            if not player_name:
                continue
            members.append(
                PartyMember(
                    player_name=player_name,
                    character_name=(row.character_field.value or "").strip(),
                    role_or_class=(row.role_field.value or "").strip(),
                    is_dm=bool(row.dm_checkbox.value),
                )
            )
        return members

    def _handle_preset_select(self) -> None:
        selected = (self._preset_dropdown.value or "").strip()
        if selected:
            self._preset_name_field.value = selected
            self._on_select_preset(selected)

    def _handle_save_preset_click(self) -> None:
        preset_name = (self._preset_name_field.value or "").strip()
        self._on_save_preset(preset_name, self.get_members())

    def _handle_delete_preset_click(self) -> None:
        preset_name = (
            self._preset_dropdown.value or self._preset_name_field.value or ""
        ).strip()
        if preset_name:
            self._on_delete_preset(preset_name)
