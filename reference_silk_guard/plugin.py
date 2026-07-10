from __future__ import annotations

from dataclasses import dataclass
import math
from pathlib import Path

import pcbnew
import wx


PLUGIN_NAME = "Reference Silk Guard"
PLUGIN_DIR = Path(__file__).resolve().parent


@dataclass
class ReferenceIssue:
    reference: str
    kind: str
    closest_reference: str | None = None
    own_distance_mm: float | None = None
    closest_distance_mm: float | None = None
    footprint_axis: str | None = None
    reference_axis: str | None = None
    x_mm: float | None = None
    y_mm: float | None = None


@dataclass
class OrientedBounds:
    origin: tuple[float, float]
    rotation_degrees: float
    local_bounds: tuple[float, float, float, float]


def _point_xy(point) -> tuple[float, float]:
    return float(point.x), float(point.y)


def _distance_mm(a, b) -> float:
    ax, ay = _point_xy(a)
    bx, by = _point_xy(b)
    return pcbnew.ToMM(math.hypot(ax - bx, ay - by))


def _rect_bounds(rect) -> tuple[float, float, float, float]:
    return (
        float(rect.GetLeft()),
        float(rect.GetTop()),
        float(rect.GetRight()),
        float(rect.GetBottom()),
    )


def _rotate_to_local(
    point: tuple[float, float],
    origin: tuple[float, float],
    rotation_degrees: float,
) -> tuple[float, float]:
    x, y = point
    origin_x, origin_y = origin
    radians = math.radians(rotation_degrees)
    cos_angle = math.cos(radians)
    sin_angle = math.sin(radians)
    dx = x - origin_x
    dy = y - origin_y
    return (
        dx * cos_angle + dy * sin_angle,
        -dx * sin_angle + dy * cos_angle,
    )


def _distance_to_rect_bounds_mm(
    point: tuple[float, float],
    bounds: tuple[float, float, float, float],
) -> float:
    x, y = point
    left, top, right, bottom = bounds
    if left > right:
        left, right = right, left
    if top > bottom:
        top, bottom = bottom, top

    dx = max(left - x, 0.0, x - right)
    dy = max(top - y, 0.0, y - bottom)
    return pcbnew.ToMM(math.hypot(dx, dy))


def _distance_to_oriented_bounds_mm(point, bounds: OrientedBounds) -> float:
    local_point = _rotate_to_local(
        _point_xy(point),
        bounds.origin,
        bounds.rotation_degrees,
    )
    return _distance_to_rect_bounds_mm(local_point, bounds.local_bounds)


def _merge_bounds(
    bounds: tuple[float, float, float, float] | None,
    item_bounds: tuple[float, float, float, float],
) -> tuple[float, float, float, float]:
    if bounds is None:
        return item_bounds
    left, top, right, bottom = bounds
    item_left, item_top, item_right, item_bottom = item_bounds
    return (
        min(left, item_left),
        min(top, item_top),
        max(right, item_right),
        max(bottom, item_bottom),
    )


def _layer_ids(names: tuple[str, ...]) -> set[int]:
    return {
        getattr(pcbnew, name)
        for name in names
        if hasattr(pcbnew, name)
    }


def _rect_corners(rect) -> list[tuple[float, float]]:
    return _rect_corners_from_bounds(_rect_bounds(rect))


def _rect_corners_from_bounds(
    bounds: tuple[float, float, float, float],
) -> list[tuple[float, float]]:
    left, top, right, bottom = bounds
    return [
        (left, top),
        (left, bottom),
        (right, top),
        (right, bottom),
    ]


def _item_points(item) -> list[tuple[float, float]]:
    try:
        return _rect_corners(item.GetBoundingBox())
    except AttributeError:
        return []


def _items_on_layers_bounds(
    items,
    layer_ids: set[int],
    origin: tuple[float, float],
    rotation_degrees: float,
) -> tuple[float, float, float, float] | None:
    bounds = None
    for item in items:
        try:
            layer = int(item.GetLayer())
        except AttributeError:
            continue
        if layer not in layer_ids:
            continue
        for point in _item_points(item):
            local_point = _rotate_to_local(point, origin, rotation_degrees)
            point_bounds = (
                local_point[0],
                local_point[1],
                local_point[0],
                local_point[1],
            )
            bounds = _merge_bounds(bounds, point_bounds)
    return bounds


def _bounds_area(bounds: tuple[float, float, float, float]) -> float:
    left, top, right, bottom = bounds
    return abs(right - left) * abs(bottom - top)


def _footprint_graphical_items(footprint):
    for name in ("GraphicalItems", "GraphicalItemsList"):
        method = getattr(footprint, name, None)
        if method is not None:
            return list(method())
    return []


def _footprint_body_bounds(footprint) -> OrientedBounds | None:
    graphical_items = _footprint_graphical_items(footprint)
    try:
        origin = _point_xy(footprint.GetPosition())
        footprint_rotation = _orientation_degrees(footprint)
    except AttributeError:
        return None

    local_bounds = None
    rotation_degrees = footprint_rotation
    for candidate_rotation in (footprint_rotation, -footprint_rotation):
        candidate_bounds = (
            _items_on_layers_bounds(
                graphical_items,
                _layer_ids(("F_CrtYd", "B_CrtYd")),
                origin,
                candidate_rotation,
            )
            or _items_on_layers_bounds(
                graphical_items,
                _layer_ids(("F_Fab", "B_Fab")),
                origin,
                candidate_rotation,
            )
        )
        if candidate_bounds is None:
            continue
        if local_bounds is None or _bounds_area(candidate_bounds) < _bounds_area(
            local_bounds
        ):
            local_bounds = candidate_bounds
            rotation_degrees = candidate_rotation

    if local_bounds is None:
        return None
    return OrientedBounds(origin, rotation_degrees, local_bounds)


def _reference_text_item(footprint):
    try:
        return footprint.Reference()
    except AttributeError:
        return footprint.GetReferenceText()


def _reference_text_bounds(ref_item) -> tuple[float, float, float, float] | None:
    try:
        return _rect_bounds(ref_item.GetBoundingBox())
    except AttributeError:
        return None


def _reference_text_center(ref_item):
    bounds = _reference_text_bounds(ref_item)
    if bounds is None:
        return ref_item.GetPosition()
    left, top, right, bottom = bounds
    return pcbnew.VECTOR2I(
        int(round((left + right) / 2.0)),
        int(round((top + bottom) / 2.0)),
    )


def _footprint_reference(footprint) -> str:
    ref = footprint.GetReference()
    if isinstance(ref, str):
        return ref
    return str(ref)


def _orientation_degrees(item) -> float:
    for name in ("GetOrientationDegrees", "GetTextAngleDegrees"):
        method = getattr(item, name, None)
        if method is not None:
            return float(method())

    angle = item.GetOrientation()
    as_degrees = getattr(angle, "AsDegrees", None)
    if as_degrees is not None:
        return float(as_degrees())
    return float(angle) / 10.0


def _axis_from_degrees(degrees: float, tolerance_degrees: float) -> str | None:
    axis_angle = degrees % 180.0
    horizontal_error = min(axis_angle, abs(axis_angle - 180.0))
    vertical_error = abs(axis_angle - 90.0)
    if horizontal_error <= tolerance_degrees:
        return "horizontal"
    if vertical_error <= tolerance_degrees:
        return "vertical"
    return None


def _collect_reference_data(footprints):
    data = []
    for footprint in footprints:
        try:
            ref_item = _reference_text_item(footprint)
            ref_position = _reference_text_center(ref_item)
            footprint_position = footprint.GetPosition()
        except AttributeError:
            continue
        if not ref_item.IsVisible():
            continue
        data.append(
            {
                "footprint": footprint,
                "reference": _footprint_reference(footprint),
                "ref_item": ref_item,
                "ref_position": ref_position,
                "footprint_position": footprint_position,
                "body_bounds": _footprint_body_bounds(footprint),
            }
        )
    return data


def find_suspect_reference_positions(
    footprints,
    search_radius_mm: float = 10.0,
    min_ratio: float = 1.2,
) -> list[ReferenceIssue]:
    data = _collect_reference_data(footprints)
    issues = []
    for item in data:
        own_distance = (
            _distance_to_oriented_bounds_mm(item["ref_position"], item["body_bounds"])
            if item["body_bounds"] is not None
            else _distance_mm(item["ref_position"], item["footprint_position"])
        )
        closest = None
        closest_distance = None
        for other in data:
            if other is item:
                continue
            origin_distance = _distance_mm(
                item["ref_position"], other["footprint_position"]
            )
            if origin_distance > search_radius_mm:
                continue
            distance = (
                _distance_to_oriented_bounds_mm(
                    item["ref_position"], other["body_bounds"]
                )
                if other["body_bounds"] is not None
                else _distance_mm(item["ref_position"], other["footprint_position"])
            )
            if closest_distance is None or distance < closest_distance:
                closest = other
                closest_distance = distance

        if closest is None or closest_distance is None:
            continue
        if own_distance < closest_distance * min_ratio:
            continue

        x, y = _point_xy(item["ref_position"])
        issues.append(
            ReferenceIssue(
                reference=item["reference"],
                kind="position",
                closest_reference=closest["reference"],
                own_distance_mm=own_distance,
                closest_distance_mm=closest_distance,
                x_mm=pcbnew.ToMM(x),
                y_mm=pcbnew.ToMM(y),
            )
        )
    return sorted(
        issues,
        key=lambda issue: (issue.closest_distance_mm or 0.0, issue.reference),
    )


def find_suspect_reference_orientations(
    footprints,
    tolerance_degrees: float = 20.0,
) -> list[ReferenceIssue]:
    issues = []
    for item in _collect_reference_data(footprints):
        footprint_axis = _axis_from_degrees(
            _orientation_degrees(item["footprint"]), tolerance_degrees
        )
        reference_axis = _axis_from_degrees(
            _orientation_degrees(item["ref_item"]), tolerance_degrees
        )
        if footprint_axis is None or reference_axis is None:
            continue
        if footprint_axis == reference_axis:
            continue
        x, y = _point_xy(item["ref_position"])
        issues.append(
            ReferenceIssue(
                reference=item["reference"],
                kind="orientation",
                footprint_axis=footprint_axis,
                reference_axis=reference_axis,
                x_mm=pcbnew.ToMM(x),
                y_mm=pcbnew.ToMM(y),
            )
        )
    return sorted(issues, key=lambda issue: issue.reference)


class SettingsDialog(wx.Dialog):
    def __init__(self, parent=None):
        super().__init__(parent, title=PLUGIN_NAME)
        config = wx.Config(PLUGIN_NAME)

        panel = wx.Panel(self)
        outer = wx.BoxSizer(wx.VERTICAL)
        grid = wx.FlexGridSizer(3, 3, 8, 8)
        grid.AddGrowableCol(1)

        grid.Add(wx.StaticText(panel, label="Closer ratio:"), 0, wx.ALIGN_CENTER_VERTICAL)
        self.min_ratio = wx.TextCtrl(
            panel,
            value=config.Read("min_ratio", "1.2"),
            size=(90, -1),
        )
        grid.Add(self.min_ratio, 1, wx.EXPAND)
        grid.Add(wx.StaticText(panel, label="x or more"), 0, wx.ALIGN_CENTER_VERTICAL)

        grid.Add(wx.StaticText(panel, label="Axis tolerance:"), 0, wx.ALIGN_CENTER_VERTICAL)
        self.axis_tolerance = wx.TextCtrl(
            panel,
            value=config.Read("axis_tolerance_degrees", "20.0"),
            size=(90, -1),
        )
        grid.Add(self.axis_tolerance, 1, wx.EXPAND)
        grid.Add(wx.StaticText(panel, label="degrees"), 0, wx.ALIGN_CENTER_VERTICAL)

        grid.Add(wx.StaticText(panel, label="Search radius:"), 0, wx.ALIGN_CENTER_VERTICAL)
        self.search_radius = wx.TextCtrl(
            panel,
            value=config.Read(
                "search_radius_mm", config.Read("max_other_distance_mm", "10.0")
            ),
            size=(90, -1),
        )
        grid.Add(self.search_radius, 1, wx.EXPAND)
        grid.Add(wx.StaticText(panel, label="mm"), 0, wx.ALIGN_CENTER_VERTICAL)

        outer.Add(grid, 0, wx.EXPAND | wx.ALL, 12)

        buttons = self.CreateButtonSizer(wx.OK | wx.CANCEL)
        self.FindWindowById(wx.ID_OK).SetLabel("Check")
        outer.Add(buttons, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 12)

        panel.SetSizer(outer)
        top = wx.BoxSizer(wx.VERTICAL)
        top.Add(panel, 1, wx.EXPAND)
        self.SetSizerAndFit(top)

    def get_values(self) -> tuple[float, float, float]:
        try:
            search_radius = float(self.search_radius.GetValue())
            min_ratio = float(self.min_ratio.GetValue())
            axis_tolerance = float(self.axis_tolerance.GetValue())
        except ValueError as exc:
            raise ValueError("Settings must be numbers.") from exc
        if search_radius <= 0 or min_ratio <= 1:
            raise ValueError("Search radius must be > 0 and ratio must be > 1.")
        if axis_tolerance < 0 or axis_tolerance >= 45:
            raise ValueError("Axis tolerance must be >= 0 and < 45 degrees.")

        config = wx.Config(PLUGIN_NAME)
        config.Write("search_radius_mm", self.search_radius.GetValue())
        config.Write("min_ratio", self.min_ratio.GetValue())
        config.Write("axis_tolerance_degrees", self.axis_tolerance.GetValue())
        config.Flush()
        return search_radius, min_ratio, axis_tolerance


class ReferenceSilkGuardPlugin(pcbnew.ActionPlugin):
    def defaults(self):
        self.name = PLUGIN_NAME
        self.category = "Inspection"
        self.description = (
            "Find reference designators placed near another footprint "
            "or rotated against their footprint"
        )
        self.show_toolbar_button = True
        self.icon_file_name = str(PLUGIN_DIR / "icon.png")

    def Run(self):
        board = pcbnew.GetBoard()
        if board is None:
            wx.MessageBox("No board is open.", PLUGIN_NAME, wx.OK | wx.ICON_ERROR)
            return

        dialog = SettingsDialog()
        try:
            if dialog.ShowModal() != wx.ID_OK:
                return
            try:
                search_radius, min_ratio, axis_tolerance = dialog.get_values()
            except ValueError as exc:
                wx.MessageBox(str(exc), PLUGIN_NAME, wx.OK | wx.ICON_ERROR)
                return
        finally:
            dialog.Destroy()

        position_issues = find_suspect_reference_positions(
            board.GetFootprints(),
            search_radius_mm=search_radius,
            min_ratio=min_ratio,
        )
        orientation_issues = find_suspect_reference_orientations(
            board.GetFootprints(),
            tolerance_degrees=axis_tolerance,
        )
        issues = position_issues + orientation_issues
        if not issues:
            wx.MessageBox("Suspicious reference silk was not found.", PLUGIN_NAME)
            return

        lines = []
        for issue in issues:
            if issue.kind == "position":
                lines.append(
                    f"[position] {issue.reference}: near {issue.closest_reference} "
                    f"(own {issue.own_distance_mm:.2f} mm, "
                    f"other {issue.closest_distance_mm:.2f} mm, "
                    f"at {issue.x_mm:.2f}, {issue.y_mm:.2f} mm)"
                )
            else:
                lines.append(
                    f"[orientation] {issue.reference}: footprint is "
                    f"{issue.footprint_axis}, reference is {issue.reference_axis} "
                    f"(at {issue.x_mm:.2f}, {issue.y_mm:.2f} mm)"
                )
        wx.MessageBox("\n".join(lines), PLUGIN_NAME, wx.OK | wx.ICON_WARNING)
