"""Human-readable rendering of a plan tree."""

from typing import Any

from town.assets import COMMAND_LABELS


class PlanRenderer:
    def render(self, node: dict[str, Any]) -> str:
        """Render 'then'/'and' as lines in order, 'or' as braced options."""
        lines: list[str] = []
        self._render_node(node, lines)
        return "\n".join(lines)

    def _render_node(self, node: dict[str, Any], lines: list[str]) -> None:
        kind = node["t"]
        if kind == "build":
            self._render_build(node, lines)
        elif kind == "next_day":
            for _ in range(max(1, int(node.get("count", 1)))):
                lines.append("next day")
        elif kind == "unknown":
            lines.append(f'# ignored: {node.get("text", "")}')
        elif kind in ("seq", "par"):
            for kid in node.get("kids", []):
                self._render_node(kid, lines)
        elif kind == "alt":
            self._render_alt(node, lines)
        else:
            raise ValueError(f"unknown plan node {kind!r}")

    def _render_build(self, node: dict[str, Any], lines: list[str]) -> None:
        label = COMMAND_LABELS.get(node["kind"], node["kind"])
        if "max" in node:
            for _ in range(max(1, int(node["min"]))):
                lines.append(f"build {label}")
            lines.append(f"# maybe up to {int(node['max'])}")
            return
        for _ in range(max(1, int(node.get("count", 1)))):
            lines.append(f"build {label}")

    def _render_alt(self, node: dict[str, Any], lines: list[str]) -> None:
        options: list[list[str]] = []
        for kid in node.get("kids", []):
            option_lines: list[str] = []
            self._render_node(kid, option_lines)
            options.append(option_lines)
        lines.append("{")
        for index, option in enumerate(options):
            lines.extend("  " + line for line in option)
            if index < len(options) - 1:
                lines.append("} or {")
        lines.append("}")
