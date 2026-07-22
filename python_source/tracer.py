"""
Core ray tracer engine.

Traces parallel horizontal light rays through one or more lenses in series
using Snell's Law at each surface intersection. Returns the full path of
each ray and its landing position on the target, with per-lens intermediate
results.

Coordinate architecture (per PROJECT.txt):
  - ALL tracing physics operates in USER SPACE (-1 to +1 for both axes).
    Surface equations take user-space y, return user-space x.
    Rectangle dimensions and lens positions are user-space values.
  - Only the final TraceResult is converted to DISPLAY SPACE (pixels).
    The frontend receives display-space coordinates for rendering.

Each lens has:
  - A horizontal position (x_offset) in user space
  - Independent surface equations (left and right) — curve expressions
  - Rectangle width and height in user space
  - Its own refractive index

Surface equation model:
  The user expression defines a **curve offset** in user-space x units.
  The curve is evaluated directly — no internal sign flipping — and
  added to the body-edge position (`x_offset ± half_w`).  The user
  controls the sign: positive moves the surface rightward, negative
  moves it leftward.  When auto_align=True, the curve is anchored to
  zero at the body edges (y = ±half_height).  The `rect_width` and
  `rect_height` parameters define the body edges so the expression
  scales with the lens dimensions.

Example expressions (using A/B variables, A=B=0.5 by default):
  Converging biconvex:  left = -A*sqrt(1-y*y),  right = -B*sqrt(1-y*y)
  Diverging biconcave:  left = A*sqrt(1-y*y),  right = -B*sqrt(1-y*y)
"""

import math
from dataclasses import dataclass, field
from typing import Callable, Optional, List

from .lens import (
    safe_eval_expression,
    surface_normal,
    snells_law,
    reflect,
    body_edge_normal,
    make_surface_with_offset,
    find_collision_candidates,
    ray_display_boundary_exit,
    USER_X_MIN,
    USER_X_MAX,
    USER_Y_MIN,
    USER_Y_MAX,
    user_x_to_display,
    user_y_to_display,
)


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------


@dataclass
class LensConfig:
    """Configuration for a single lens (in user space)."""

    enabled: bool = True
    name: str = ""
    x_offset: float = 0.0  # user-space center x position
    y_offset: float = 0.0  # user-space center y position
    left_surface: str = ""
    right_surface: str = ""
    a_value: float = 0.5
    b_value: float = 0.5
    refractive_index: float = 1.5
    rect_width: float = 0.01  # user-space width
    rect_height: float = 1.5  # user-space height
    auto_align: bool = True  # snap curve endpoints to body edges
    element_type: str = "lens"  # 'lens', 'mirror', or 'sink'
    rotation_deg: float = 0.0  # Z-axis rotation of the lens in degrees

    def build(self) -> "Lens":
        """
        Build a Lens from this configuration.

        The user expression defines a **curve offset** in user-space x units.
        It is evaluated directly — no internal sign flipping — and added to
        the body-edge position.  The user controls the sign:

          Positive curve  →  surface moves rightward (higher x)
          Negative curve  →  surface moves leftward (lower x)

        Left surface:  `x_offset - half_w + curve(y)`
          The curve is added to the left body edge.
        Right surface: `x_offset + half_w + curve(y)`
          The curve is added to the right body edge.

        When auto_align=True, the curve is anchored to zero at the body
        edges (y = ±half_height), so the surface meets the flat body
        corners exactly.

        Example (A=B=0.5, x_offset=0, half_w=0.325, half_h=0.75):
          Convex left:  body_left + A*sqrt(1-y*y)
                        = -0.325 + 0.5*sqrt(...)
                        → at center: -0.325 + 0.5 = +0.175 (bulges right/into lens)
          Convex right: body_right + B*sqrt(1-y*y)
                        = +0.325 + 0.5*sqrt(...)
                        → at center: +0.325 + 0.5 = +0.825 (bulges right/out of lens)
        """
        left_expr = self.left_surface if self.left_surface else "y"
        right_expr = self.right_surface if self.right_surface else "y"
        half_w = abs(self.rect_width) / 2.0
        half_height = self.rect_height / 2.0

        left_fn = make_surface_with_offset(
            left_expr, 0.0, A=self.a_value, B=self.b_value
        )
        right_fn = make_surface_with_offset(
            right_expr, 0.0, A=self.a_value, B=self.b_value
        )

        if self.auto_align:
            # Anchor at the lens's local body edge (half_height above lens center)
            anchor_left = left_fn(half_height)
            anchor_right = right_fn(half_height)
        else:
            anchor_left = 0.0
            anchor_right = 0.0

        def left_surface(y: float) -> float:
            # Evaluate the expression in **local** coordinates so the lens
            # shape is fixed relative to its own center regardless of
            # where the lens sits in global space.
            y_local = y - self.y_offset
            clamped_y_local = max(-half_height, min(half_height, y_local))
            curve = left_fn(clamped_y_local) - anchor_left
            return self.x_offset - half_w + curve

        def right_surface(y: float) -> float:
            y_local = y - self.y_offset
            clamped_y_local = max(-half_height, min(half_height, y_local))
            curve = right_fn(clamped_y_local) - anchor_right
            return self.x_offset + half_w + curve

        def raw_left(y: float) -> float:
            y_local = y - self.y_offset
            curve = left_fn(y_local) - anchor_left
            return self.x_offset - half_w + curve

        def raw_right(y: float) -> float:
            y_local = y - self.y_offset
            curve = right_fn(y_local) - anchor_right
            return self.x_offset + half_w + curve

        return Lens.from_config(
            left_expr=left_expr,
            right_expr=right_expr,
            n=self.refractive_index,
            rect_width=self.rect_width,
            rect_height=self.rect_height,
            _left_surface_func=left_surface,
            _right_surface_func=right_surface,
            _left_raw=raw_left,
            _right_raw=raw_right,
        )


@dataclass
class RayPath:
    """The traced path of a single ray (user-space coordinates)."""

    color: str = ""
    entry_x: float = 0.0  # user-space x where ray entered the lens
    entry_y: float = 0.0  # user-space y where ray entered the lens
    exit_x: float = 0.0  # user-space x where ray exited the lens
    exit_y: float = 0.0  # user-space y where ray exited the lens
    target_x: float = 0.0  # user-space x of target plane
    target_y: float = 0.0  # user-space y where ray landed on target
    path: list[tuple[float, float]] = field(default_factory=list)  # user-space (x, y)
    tir_point: Optional[tuple[float, float]] = (
        None  # (display_x, display_y) of TIR point
    )
    reached_target: bool = False  # True if ray intentionally stopped at target
    stopped_by_tir: bool = (
        False  # True if ray was terminated by TIR (not boundary exit)
    )
    entry_angle: float = 0.0  # compass angle of initial direction (degrees)
    target_angle: float = (
        0.0  # compass angle at target (degrees); 0=up, 90=right, 180=down
    )
    _exit_x: float = 0.0  # actual exit point (boundary if ray goes off-screen)
    _exit_y: float = 0.0


@dataclass
class Lens:
    """A two-surface optical lens, all in user space."""

    left_surface_func: Callable[[float], float]
    right_surface_func: Callable[[float], float]
    # Unclamped surface functions (raw, without y-clamping).
    # Used by rotated intersection finders to evaluate the surface
    # at local-y values outside the body extent.
    _left_surface_func_raw: Optional[Callable] = None
    _right_surface_func_raw: Optional[Callable] = None
    refractive_index: float = 1.5
    rect_width: float = 0.01  # user-space width
    rect_height: float = 1.5  # user-space height (total)

    @classmethod
    def from_config(
        cls,
        left_expr: str,
        right_expr: str,
        n: float = 1.5,
        rect_width: float = 0.25,
        rect_height: float = 1.5,
        _left_surface_func: Optional[Callable] = None,
        _right_surface_func: Optional[Callable] = None,
        _left_raw: Optional[Callable] = None,
        _right_raw: Optional[Callable] = None,
    ) -> "Lens":
        """Create a Lens from string expressions and refractive index.

        If _left_surface_func/_right_surface_func are provided, use them
        directly (they already have edge offsets applied). Otherwise, build
        from the raw expressions.
        """
        if _left_surface_func is not None and _right_surface_func is not None:
            left_func = _left_surface_func
            right_func = _right_surface_func
            # Use raw versions for rotated intersection finders
            left_raw = _left_raw if _left_raw is not None else left_func
            right_raw = _right_raw if _right_raw is not None else right_func
        else:
            left_func = safe_eval_expression(left_expr)
            right_func = safe_eval_expression(right_expr)
            left_raw = left_func
            right_raw = right_func

        return cls(
            left_surface_func=left_func,
            right_surface_func=right_func,
            _left_surface_func_raw=left_raw,
            _right_surface_func_raw=right_raw,
            refractive_index=n,
            rect_width=rect_width,
            rect_height=rect_height,
        )


@dataclass
class LensResult:
    """Intermediate result for a single lens in the series."""

    lens_index: int = 0
    lens_name: str = ""
    x_offset_user: float = 0.0  # user-space x position of this lens
    x_offset_display: float = 0.0
    rays: list = field(default_factory=list)  # RayPath at this lens (user space)
    rect_left_user: float = 0.0
    rect_right_user: float = 0.0
    rect_top_user: float = 0.0
    rect_bottom_user: float = 0.0
    rect_width_user: float = 0.0
    rect_height_user: float = 0.0
    # Surface curve waypoints in display space: list of (x, y) tuples
    left_curve: list = field(default_factory=list)
    right_curve: list = field(default_factory=list)


@dataclass
class TraceResult:
    """Result of a full ray trace computation (display-space coordinates)."""

    rays: list = field(default_factory=list)  # RayPath with display-space coords
    display_width: float = 0.0
    display_height: float = 0.0
    # Per-lens intermediate results (display-space)
    lens_results: list[dict] = field(default_factory=list)
    # Display boundary position (user-space limits rendered in display coords)
    target_x: float = 0.0
    target_y: float = 0.0


# ---------------------------------------------------------------------------
# Ray colors (rainbow spectrum)
# ---------------------------------------------------------------------------


def ray_color(index: int, total: int) -> str:
    """Return a green RGB string for all rays."""
    return "rgb(0,200,0)"


def _compass_angle(dx: float, dy: float) -> float:
    """Convert a user-space direction vector to compass angle (degrees).

    Compass convention: 0° = up (+y), 90° = right (+x), 180° = down (-y),
    270° = left (-x).
    """
    angle_rad = math.atan2(dx, dy)  # atan2(right, up)
    angle_deg = math.degrees(angle_rad)
    # Normalize to [0, 360)
    return angle_deg % 360


# ---------------------------------------------------------------------------
# Ray generation (user-space)
# ---------------------------------------------------------------------------


def generate_rays(
    count: int,
    start_x: float = -0.95,
    user_y_min: float = USER_Y_MIN,
    user_y_max: float = USER_Y_MAX,
    convergence_angle_deg: float = 0.0,
    tilt_angle_deg: float = 0.0,
) -> list[tuple[float, float, float]]:
    """
    Generate 'count' rays in user space, optionally with a fan of directions
    and an overall tilt of the entire bundle.

    Rays start at start_x and are evenly spaced vertically across
    the specified user-space y range.  Each ray carries its initial
    direction as a third tuple element (dx, dy).

    convergence_angle_deg > 0  -->  diverging fan  (rays spread apart)
    convergence_angle_deg < 0  -->  converging fan  (rays angle inward)
    tilt_angle_deg             -->  rotate all ray directions by this
                                    amount (degrees) around horizontal

    The bottom ray (i=0) gets -convergence/2 degrees relative to the tilted
    mean direction, the top ray (i=count-1) gets +convergence/2 degrees.

    Returns:
        List of (x, y, direction) tuples in user-space coordinates,
        where direction is a unit (dx, dy) tuple.
    """
    if count <= 0:
        return []
    # Distribute rays evenly so the span from first to last equals user_y_max - user_y_min
    if count == 1:
        positions = [(start_x, (user_y_max + user_y_min) / 2)]
    else:
        spacing = (user_y_max - user_y_min) / (count - 1)
        positions = [(start_x, user_y_max - spacing * i) for i in range(count)]
    tilt_rad = math.radians(tilt_angle_deg)
    if abs(convergence_angle_deg) < 1e-12:
        # No fan — all rays tilted together, direction = (cos(tilt), sin(tilt))
        return [(x, y, (math.cos(tilt_rad), math.sin(tilt_rad))) for x, y in positions]

    half_angle_rad = math.radians(convergence_angle_deg / 2.0)
    # Bottom ray (i=0) -> -half_angle, top ray (i=count-1) -> +half_angle
    # relative to the tilted mean direction.
    results = []
    for i, (x, y) in enumerate(positions):
        t = i / (count - 1) if count > 1 else 0.0  # 0 at bottom, 1 at top
        fan_angle = (-1.0 + 2.0 * t) * half_angle_rad  # [-half, +half]
        angle = tilt_rad + fan_angle  # apply tilt on top
        dx, dy = math.cos(angle), math.sin(angle)
        results.append((x, y, (dx, dy)))
    return results


# ---------------------------------------------------------------------------
# Single lens trace (user-space)
# ---------------------------------------------------------------------------


def _compute_normal(
    surface_name: str,
    gx: float,
    gy: float,
    cx: float,
    cy: float,
    rotation_deg: float,
    lens: Lens,
) -> tuple[float, float]:
    """Compute the unit normal at a collision point on a surface."""
    if surface_name in ("left", "right"):
        raw_sf = (
            lens._left_surface_func_raw
            if surface_name == "left"
            else lens._right_surface_func_raw
        )
        sf = (
            raw_sf
            if raw_sf is not None
            else (
                lens.left_surface_func
                if surface_name == "left"
                else lens.right_surface_func
            )
        )
        if abs(rotation_deg) > 1e-9:
            theta = math.radians(rotation_deg)
            lx = (gx - cx) * math.cos(theta) + (gy - cy) * math.sin(theta) + cx
            ly = -(gx - cx) * math.sin(theta) + (gy - cy) * math.cos(theta) + cy
            local_nx, local_ny = surface_normal(sf, lx, ly, dy=1e-6)
            nx = local_nx * math.cos(theta) - local_ny * math.sin(theta)
            ny = local_nx * math.sin(theta) + local_ny * math.cos(theta)
        else:
            nx, ny = surface_normal(sf, gx, gy)
        return (nx, ny)
    else:
        return body_edge_normal(cx, cy, rotation_deg, surface_name)


def _is_inside_body(
    px: float,
    py: float,
    lens: Lens,
    cx: float,
    cy: float,
    y_bot: float,
    y_top: float,
    rotation_deg: float = 0.0,
) -> bool:
    """Check if a point is inside the lens body."""
    if abs(rotation_deg) > 1e-9:
        theta = math.radians(rotation_deg)
        lx = (px - cx) * math.cos(theta) + (py - cy) * math.sin(theta) + cx
        ly = -(px - cx) * math.sin(theta) + (py - cy) * math.cos(theta) + cy
    else:
        lx, ly = px, py
    if not (y_bot <= ly <= y_top):
        return False
    ls = lens.left_surface_func(ly)
    rs = lens.right_surface_func(ly)
    if not (math.isfinite(ls) and math.isfinite(rs)):
        return False
    return ls - 1e-10 <= lx <= rs + 1e-10


def _trace_single_ray_unified(
    ray_start: tuple[float, float],
    initial_dir: tuple[float, float],
    lenses: List[Lens],
    lens_configs: List[LensConfig],
    lens_bounds: List[
        tuple[float, float, float, float]
    ],  # (cx, cy, y_bot, y_top) per lens
    lens_indices: List[int],  # original index for each enabled lens
    ray_idx: int,
    ray_total: int,
) -> tuple:
    """
    Unified ray tracer: direction-agnostic collision loop.

    For each ray: test ALL enabled lenses simultaneously, pick the
    nearest collision, process it, repeat.  The target plane is just
    another collision surface.  If the ray goes offscreen (no collision
    with any lens or target), it terminates.

    Returns:
        (full_ray_path, per_lens_paths)
    """
    color = ray_color(ray_idx, ray_total)
    full_path: list[tuple[float, float]] = [ray_start]
    current_pos = ray_start
    current_dir = initial_dir
    first_entry_x = None
    per_lens_hits: list[
        dict
    ] = []  # ordered list of {lens_si, entry_x, entry_y, exit_x, exit_y, entry_dir, exit_dir}
    entry_angle_deg = _compass_angle(initial_dir[0], initial_dir[1])
    target_angle_deg = entry_angle_deg  # default: same as entry
    stopped_by_tir = False
    reached_target = False
    entry_y = 0.0
    exit_y = 0.0
    entry_x = 0.0
    exit_x = 0.0
    num_enabled = len(lenses)

    # Track per-lens interaction state: for each lens, track whether the
    # ray is currently inside it, and the entry point of the current pass.
    # State per enabled-lens index: [inside: bool, entry_x: float, entry_y: float]
    state = [[False, 0.0, 0.0] for _ in range(num_enabled)]

    # Initialize per-lens state: check if the ray origin starts inside any
    # lens body. This handles the case where the ray enters lens 1, exits
    # at a position that falls inside the body extent of lens 2 (e.g. when
    # lenses overlap or lens 2's left surface bulges left past lens 1's exit).
    for si, (lens, cfg, (cx, cy, y_bot, y_top)) in enumerate(
        zip(lenses, lens_configs, lens_bounds)
    ):
        # For mirror-mode lenses, skip the inside-body check. Mirrors reflect
        # off their surface regardless of which side the ray approaches from.
        # The inside-body check is only meaningful for refractive lenses where
        # the ray's position inside the lens material affects refraction direction.
        if (
            cfg.enabled
            and cfg.element_type != "mirror"
            and _is_inside_body(
                current_pos[0],
                current_pos[1],
                lens,
                cx,
                cy,
                y_bot,
                y_top,
                cfg.rotation_deg,
            )
        ):
            state[si] = [True, current_pos[0], current_pos[1]]

    MAX_COLLISIONS = 200  # safety limit against infinite loops

    for _ in range(MAX_COLLISIONS):
        # Collect ALL collision candidates from ALL enabled lenses + target
        all_candidates = []  # (t, x, y, sorted_lens_idx, surface_name)
        dx, dy = current_dir
        for si, (lens, cfg, (cx, cy, y_bot, y_top)) in enumerate(
            zip(lenses, lens_configs, lens_bounds)
        ):
            if not cfg.enabled:
                continue
            # Zero-size mirrors are invisible — they block nothing.
            if (
                cfg.element_type == "mirror"
                and abs(cfg.rect_width) < 1e-12
                and abs(cfg.rect_height) < 1e-12
            ):
                continue
            # Quick bounding-box cull: if the ray is heading in the
            # positive-x direction, skip lenses whose right edge is
            # behind the ray (their body is entirely to the left).
            # Similarly for rays heading negative-x.
            # For rotated lenses, the bounding box in global coords may
            # differ from the unrotated rect_width/rect_height. Use the
            # full display bounds as a safe fallback for rotated lenses.
            if abs(cfg.rotation_deg) < 1e-9:
                half_w = abs(cfg.rect_width) / 2.0
                body_right = cx + half_w
                body_left = cx - half_w
            else:
                # For rotated lenses, the body may span the full display.
                # Skip the cull to avoid false negatives.
                body_right = USER_X_MAX
                body_left = USER_X_MIN
            if dx > 0 and body_right < current_pos[0] - 1e-10:
                continue
            if dx < 0 and body_left > current_pos[0] + 1e-10:
                continue
            hits = find_collision_candidates(
                origin=current_pos,
                direction=current_dir,
                left_surface_func=lens.left_surface_func,
                right_surface_func=lens.right_surface_func,
                _left_surface_func_raw=lens._left_surface_func_raw,
                _right_surface_func_raw=lens._right_surface_func_raw,
                y_bot=y_bot,
                y_top=y_top,
                cx=cx,
                cy=cy,
                rotation_deg=cfg.rotation_deg,
                local_half_height=abs(cfg.rect_height) / 2.0,
                local_half_width=abs(cfg.rect_width) / 2.0,
            )
            for t, x, y, surface in hits:
                # For rotated mirror-mode lenses, the rotated surface extends
                # across global coords and can catch rays whose global y is
                # outside the mirror's apparent vertical extent (±half_h).
                # Reject such hits: a ray whose global y is far from the lens
                # center cy should not hit a small mirror, even if the rotated
                # surface happens to cross that y within the local body extent.
                if cfg.element_type == "mirror" and abs(cfg.rotation_deg) > 1e-9:
                    half_h = abs(cfg.rect_height) / 2.0
                    cy = cfg.y_offset
                    if abs(y - cy) > half_h + 1e-10:
                        continue
                all_candidates.append((t, x, y, si, surface))

        # No target plane — rays exit through display boundaries
        # Skip target plane when the ray is inside a mirror-mode lens
        # so it can bounce freely before exiting.
        if not all_candidates:
            # No collision with any object — ray goes offscreen
            break

        # Pick closest collision
        t, x, y, lens_si, surface_name = min(all_candidates, key=lambda c: c[0])

        # Extend path
        full_path.append((x, y))

        if surface_name == "target":
            target_angle_deg = _compass_angle(current_dir[0], current_dir[1])
            reached_target = True
            break

        # Lens surface collision
        lens = lenses[lens_si]
        cfg = lens_configs[lens_si]
        cx, cy, y_bot, y_top = lens_bounds[lens_si]

        normal = _compute_normal(surface_name, x, y, cx, cy, cfg.rotation_deg, lens)

        if cfg.element_type == "mirror":
            new_dir = reflect(current_dir, normal)
            if new_dir == (0.0, 0.0):
                raise ValueError(
                    f"Mirror reflection produced zero vector at ({x:.4f}, {y:.4f}) "
                    f"with direction {current_dir} and normal {normal}."
                )
            inside = state[lens_si][0]
            entry_y, exit_y = y, y
            entry_x, exit_x = x, x
            # Track the first mirror hit point so the frontend can map
            # per-lens mirror rays back to the full ray entry point.
            if first_entry_x is None:
                entry_x = x
                entry_y = y
                first_entry_x = x
            if not inside:
                # Reflected off outside — instant entry+exit
                per_lens_hits.append(
                    {
                        "lens_si": lens_si,
                        "entry_x": x,
                        "entry_y": y,
                        "exit_x": x,
                        "exit_y": y,
                        "entry_dir": current_dir,
                        "exit_dir": new_dir,
                    }
                )
            else:
                # Reflected off inside — start an internal bounce pass
                state[lens_si] = [True, x, y]
                per_lens_hits.append(
                    {
                        "lens_si": lens_si,
                        "entry_x": x,
                        "entry_y": y,
                        "exit_x": None,
                        "exit_y": None,
                        "entry_dir": current_dir,
                        "exit_dir": None,
                    }
                )
            # Advance past collision — move slightly in the reflected direction
            # to avoid self-intersection on the next iteration.
            # For rotated mirrors, the reflected direction may be nearly parallel
            # to the surface normal, making 1e-6 insufficient. Advance by a
            # distance relative to the lens's smallest dimension.
            advance_dist = min(abs(cfg.rect_width), abs(cfg.rect_height)) * 0.01
            if advance_dist < 1e-4:
                advance_dist = 1e-4
            current_pos = (x + new_dir[0] * advance_dist, y + new_dir[1] * advance_dist)
            current_dir = new_dir
            continue

        if cfg.element_type == "sink":
            # Sink absorbs the ray — stop tracing this ray
            reached_target = True  # prevents boundary extension after the loop
            entry_y = state[lens_si][1] if state[lens_si][0] else y
            entry_x = state[lens_si][2] if state[lens_si][0] else x
            # Ensure first_entry_x/y is set (sink may be the first collision)
            if first_entry_x is None:
                entry_x = x
                entry_y = y
                first_entry_x = x
            target_angle_deg = _compass_angle(current_dir[0], current_dir[1])
            # Record per-lens hit for the sink tab
            per_lens_hits.append(
                {
                    "lens_si": lens_si,
                    "entry_x": x,
                    "entry_y": y,
                    "exit_x": x,
                    "exit_y": y,
                    "entry_dir": current_dir,
                    "exit_dir": current_dir,
                }
            )
            break

        # Refraction
        inside = state[lens_si][0]
        if inside:
            # Exiting the lens
            new_dir = snells_law(lens.refractive_index, 1.0, current_dir, normal)
            if new_dir == (0.0, 0.0):
                # TIR at exit
                exit_x, exit_y = x, y
                stopped_by_tir = True
                # Finalize the in-progress per-lens record (search all, not just last)
                for h in per_lens_hits:
                    if h["lens_si"] == lens_si and h["exit_x"] is None:
                        h["exit_x"] = x
                        h["exit_y"] = y
                        h["tir"] = True
                        break
                break
            exit_x, exit_y = x, y
            # Finalize the per-lens record (search all, not just last)
            for h in per_lens_hits:
                if h["lens_si"] == lens_si and h["exit_x"] is None:
                    h["exit_x"] = x
                    h["exit_y"] = y
                    h["exit_dir"] = new_dir
                    break
            state[lens_si] = [False, x, y]
        else:
            # Entering the lens
            new_dir = snells_law(1.0, lens.refractive_index, current_dir, normal)
            if new_dir == (0.0, 0.0):
                # TIR at entry
                entry_x, entry_y = x, y
                exit_x, exit_y = x, y
                per_lens_hits.append(
                    {
                        "lens_si": lens_si,
                        "entry_x": x,
                        "entry_y": y,
                        "exit_x": x,
                        "exit_y": y,
                        "entry_dir": current_dir,
                        "exit_dir": current_dir,
                        "tir": True,
                    }
                )
                stopped_by_tir = True
                break
            state[lens_si] = [True, x, y]
            # Record the first entry point for the final ray summary
            if first_entry_x is None:
                entry_x = x
                entry_y = y
                first_entry_x = x
            # Start a new per-lens record
            per_lens_hits.append(
                {
                    "lens_si": lens_si,
                    "entry_x": x,
                    "entry_y": y,
                    "exit_x": None,
                    "exit_y": None,
                    "entry_dir": current_dir,
                    "exit_dir": None,
                }
            )

        # Advance past collision — update position and direction
        # The collision point is already in full_path
        current_pos = (x + current_dir[0] * 1e-6, y + current_dir[1] * 1e-6)
        current_dir = new_dir
        continue

    # Note: target_y is already recorded when surface == 'target'.
    # If the ray never reached the target (exited the loop without a hit)
    # and was NOT stopped by TIR, extend it to the user-space display
    # boundary in its current direction.
    boundary_exit = None
    if not reached_target and not stopped_by_tir and full_path:
        boundary_exit = ray_display_boundary_exit(
            current_pos,
            current_dir,
            x_min=USER_X_MIN,
            x_max=USER_X_MAX,
            y_min=USER_Y_MIN,
            y_max=USER_Y_MAX,
        )
        full_path.append(boundary_exit)

    # Use the actual exit point as target if the ray never reached the
    # Use the actual boundary exit point as the target if the ray never
    # reached a sink (e.g., it went off a boundary).
    if boundary_exit is not None:
        final_target_x = boundary_exit[0]
        final_target_y = boundary_exit[1]
    elif reached_target:
        final_target_x = entry_x
        final_target_y = entry_y
    else:
        final_target_x = USER_X_MAX if dx > 0 else USER_X_MIN
        final_target_y = ray_start[1]

    full_ray = RayPath(
        color=color,
        entry_y=entry_y,
        exit_y=exit_y,
        entry_x=entry_x,
        exit_x=exit_x,
        path=full_path,
        reached_target=reached_target,
        stopped_by_tir=stopped_by_tir,
        entry_angle=entry_angle_deg,
        target_angle=target_angle_deg,
        target_x=final_target_x,
        target_y=final_target_y,
        _exit_x=boundary_exit[0] if boundary_exit else exit_x,
        _exit_y=boundary_exit[1] if boundary_exit else exit_y,
    )

    # Convert per-lens hit records to RayPath objects
    # Each hit record: {lens_si, entry_x, entry_y, exit_x, exit_y}
    # For multi-pass scenarios (e.g., ray reflects off mirror and passes
    # through the same lens again), accumulate one RayPath per hit.
    per_lens_paths: dict[int, list[RayPath]] = {}
    for hit in per_lens_hits:
        si = hit["lens_si"]
        if si not in per_lens_paths:
            per_lens_paths[si] = []
        if hit["exit_x"] is not None:
            rp = RayPath(color=color)
            rp.entry_y = hit["entry_y"]
            rp.entry_x = hit["entry_x"]
            rp.exit_y = hit["exit_y"]
            rp.exit_x = hit["exit_x"]
            entry_dir = hit.get("entry_dir")
            exit_dir = hit.get("exit_dir")
            rp.entry_angle = (
                _compass_angle(entry_dir[0], entry_dir[1]) if entry_dir else 0.0
            )
            rp.target_angle = (
                _compass_angle(exit_dir[0], exit_dir[1]) if exit_dir else 0.0
            )
            if hit.get("tir"):
                rp.stopped_by_tir = True
            per_lens_paths[si].append(rp)

    # Assign "next hit" targets: use the global hit sequence.
    # The per_lens_hits list is in chronological order.
    # For each hit that has an exit, find the NEXT hit (skipping
    # the same entry if it's the same pass continuing).
    # For each RayPath pass, match it to its hit and assign target.
    for si, path_list in per_lens_paths.items():
        # Build hit index for this lens: list of (global_hit_index, hit) for hits belonging to this lens
        lens_hits = [
            (pi, h) for pi, h in enumerate(per_lens_hits) if h["lens_si"] == si
        ]
        # Each pass in path_list corresponds to a hit in lens_hits
        for pass_idx, (hit_pi, hit) in enumerate(lens_hits):
            if pass_idx >= len(path_list):
                break
            rp = path_list[pass_idx]
            if hit["exit_x"] is None or hit.get("tir"):
                # TIR — no exit, target = same as entry
                rp.target_x = hit["entry_x"]
                rp.target_y = hit["entry_y"]
                continue
            # Find the next hit after this one in the global sequence
            next_found = False
            for nh_pi, nh in enumerate(per_lens_hits):
                if nh_pi <= hit_pi:
                    continue
                rp.target_x = nh["entry_x"]
                rp.target_y = nh["entry_y"]
                next_found = True
                break
            if not next_found:
                rp.target_x = full_ray.target_x
                rp.target_y = full_ray.target_y

    # Return dict mapping sorted lens index to list of RayPaths (one per pass)
    return full_ray, {si: per_lens_paths.get(si, []) for si in range(num_enabled)}


# ---------------------------------------------------------------------------
# Full trace (multi-lens series)
# ---------------------------------------------------------------------------


def run_trace(
    lenses: List[LensConfig] = None,
    ray_count: int = 20,
    display_width: float = 800.0,
    display_height: float = 400.0,
    ray_center_y_user: float = 0.0,
    ray_height_user: float = 1.5,
    convergence_angle_deg: float = 0.0,
    tilt_angle_deg: float = 0.0,
) -> TraceResult:
    """
    Run a complete ray trace through one or more lenses in series.

    Args:
        lenses: List of LensConfig objects (up to 8).
        ray_count: Number of parallel horizontal rays to trace.
        display_width: Canvas width in pixels (only used for output conversion).
        display_height: Canvas height in pixels (only used for output conversion).
        ray_center_y_user: User-space vertical center of the ray bundle.
        ray_height_user: User-space total height of the ray bundle.
        convergence_angle_deg: Fan angle in degrees. Positive = diverging,
            negative = converging. 0 = all parallel.
        tilt_angle_deg: Rotate the entire ray bundle by this many degrees.
            0 = original horizontal direction. Positive = tilted upward.

    Returns:
        TraceResult with ray paths and per-lens metadata in display-space.
    """
    if lenses is None:
        lenses = []

    # Sort enabled lenses by x-offset so rays encounter them left-to-right
    # (closest to source first, furthest last). Disabled lenses stay in
    # their original positions for display purposes.
    enabled_pairs = sorted(
        [(i, lc) for i, lc in enumerate(lenses) if lc.enabled],
        key=lambda pair: pair[1].x_offset,
    )
    sorted_lens_order = [i for i, _ in enabled_pairs]

    # Build Lens objects in sorted order for tracing
    lens_objects_sorted = [lenses[i].build() for i in sorted_lens_order]
    configs_sorted = [lenses[i] for i in sorted_lens_order]

    # Ray start in user space (5% from left edge)
    ray_start_x = USER_X_MIN

    # Ray y-range is user-controlled, independent of lenses
    ray_y_bot = ray_center_y_user - ray_height_user / 2.0
    ray_y_top = ray_center_y_user + ray_height_user / 2.0

    # --- Generate rays in user space, at user-specified y-range ---
    ray_starts = generate_rays(
        ray_count,
        start_x=ray_start_x,
        user_y_min=ray_y_bot,
        user_y_max=ray_y_top,
        convergence_angle_deg=convergence_angle_deg,
        tilt_angle_deg=tilt_angle_deg,
    )

    # Filter out rays that start outside the display bounds.
    # Rays beyond y = ±1 cannot hit any lens (which are within display bounds)
    # and would cause issues with boundary exit detection.
    ray_starts = [
        (sx, sy, init_dir)
        for sx, sy, init_dir in ray_starts
        if USER_Y_MIN <= sy <= USER_Y_MAX
    ]

    # --- Trace each ray through all enabled lenses (unified collision loop) ---
    full_rays = []
    num_enabled = len(sorted_lens_order)

    # Pre-compute lens bounds for the unified loop
    lens_bounds = []
    for si, (lens, cfg) in enumerate(zip(lens_objects_sorted, configs_sorted)):
        cx = cfg.x_offset
        cy = cfg.y_offset
        y_top = cfg.y_offset + cfg.rect_height / 2.0
        y_bot = cfg.y_offset - cfg.rect_height / 2.0
        lens_bounds.append((cx, cy, y_bot, y_top))

    # all_lens_rays[li][ray_idx] = list of RayPath for each pass through lens li
    # Size by filtered ray count since we filter out rays outside display bounds
    filtered_ray_count = len(ray_starts)
    all_lens_rays: list[list[list[RayPath]]] = [
        [[] for _ in range(filtered_ray_count)] for _ in range(num_enabled)
    ]

    for i, (sx, sy, init_dir) in enumerate(ray_starts):
        start_pos = (sx, sy)
        full_ray, lens_paths_dict = _trace_single_ray_unified(
            start_pos,
            init_dir,
            lens_objects_sorted,
            configs_sorted,
            lens_bounds,
            sorted_lens_order,
            i,
            filtered_ray_count,
        )
        full_rays.append(full_ray)
        for li, lr_list in lens_paths_dict.items():
            all_lens_rays[li][i].extend(lr_list)

    # --- Convert everything to display space ---
    display_left = 0.0
    display_right = display_width
    display_top = 0.0
    display_bottom = display_height

    def to_display(x: float, y: float) -> tuple:
        return (
            user_x_to_display(x, display_left, display_right),
            user_y_to_display(y, display_top, display_bottom),
        )

    def to_display_y(y: float) -> float:
        return user_y_to_display(y, display_top, display_bottom)

    def to_display_x(x: float) -> float:
        return user_x_to_display(x, display_left, display_right)

    # Convert full ray paths: add display-space attributes for canvas rendering
    # while keeping user-space values on the object for the API table.
    display_rays = []
    for rp in full_rays:
        drp = RayPath()
        drp.color = rp.color
        drp.path = [to_display(px, py) for px, py in rp.path]
        drp.entry_x = rp.entry_x
        drp.entry_y = rp.entry_y
        drp.exit_x = rp.exit_x
        drp.exit_y = rp.exit_y
        drp.target_x = rp.target_x
        drp.target_y = rp.target_y
        drp._lens_target_x = getattr(rp, "_lens_target_x", rp.target_x)
        drp._lens_target_y = getattr(rp, "_lens_target_y", rp.target_y)
        drp.reached_target = rp.reached_target
        drp.stopped_by_tir = rp.stopped_by_tir
        drp.entry_angle = rp.entry_angle
        drp.target_angle = rp.target_angle
        drp._exit_x = getattr(rp, "_exit_x", rp.exit_x)
        drp._exit_y = getattr(rp, "_exit_y", rp.exit_y)
        # User-space values (for frontend buildRayIdxMap matching)
        drp.entry_x_user = rp.entry_x
        drp.entry_y_user = rp.entry_y
        # Display-space versions for canvas rendering
        drp._disp_entry_x = to_display_x(rp.entry_x)
        drp._disp_entry_y = to_display_y(rp.entry_y)
        drp._disp_exit_x = to_display_x(rp.exit_x)
        drp._disp_exit_y = to_display_y(rp.exit_y)
        drp._disp_target_x = to_display_x(rp.target_x)
        drp._disp_target_y = to_display_y(rp.target_y)
        drp._disp_path = drp.path  # already in display space
        # If ray was terminated by TIR, mark the TIR exit point for the frontend.
        # Rays that exit at the display boundary (not TIR) have no tir_point.
        if rp.stopped_by_tir and rp.path:
            # The TIR point is the last collision point (no boundary extension for TIR)
            drp.tir_point = drp.path[-1]  # already in display space
        display_rays.append(drp)

    # Compute surface curve points in display space for each lens
    step_user = 0.005

    def display_curve(ux: float, uy: float) -> tuple:
        """Convert user-space (x, y) to display-space (x, y)."""
        return (to_display_x(ux), to_display_y(uy))

    def compute_curve_points(
        surface_func, y_start, y_stop, step, rotation_deg=0.0, cx_user=0.0, cy_user=0.0
    ):
        """Compute (x_display, y_display) points along a surface curve."""
        pts = []
        # Use integer step count to avoid floating-point drift.
        # +1 at each end for full body-edge coverage.
        n = round((y_stop - y_start) / step)
        # Hoist rotation math outside the loop
        has_rotation = abs(rotation_deg) > 1e-9
        if has_rotation:
            theta = math.radians(rotation_deg)
            cos_t = math.cos(theta)
            sin_t = math.sin(theta)

        for i in range(n + 1):  # +1 for near-end extension
            y = y_start + i * step
            ux = surface_func(y)
            if math.isfinite(ux):
                if has_rotation:
                    dx_user = (ux - cx_user) * cos_t - (y - cy_user) * sin_t + cx_user
                    dy_user = (ux - cx_user) * sin_t + (y - cy_user) * cos_t + cy_user
                else:
                    dx_user, dy_user = ux, y
                pts.append(display_curve(dx_user, dy_user))
        return pts

    # Convert per-lens results
    # all_lens_rays is indexed by sorted (left-to-right) lens position
    display_lens_results = []
    for sorted_idx, orig_idx in enumerate(sorted_lens_order):
        lc = lenses[orig_idx]
        rays_at_lens = all_lens_rays[sorted_idx]
        abs_width = abs(lc.rect_width)
        rect_left_u = lc.x_offset - abs_width / 2.0
        rect_right_u = lc.x_offset + abs_width / 2.0
        rect_top_u = lc.y_offset + lc.rect_height / 2.0
        rect_bot_u = lc.y_offset - lc.rect_height / 2.0

        # Re-use the already-built Lens object from the tracing phase
        lens_obj = lens_objects_sorted[sorted_idx]

        # Compute surface curves in display space
        cx_u = lc.x_offset
        cy_u = lc.y_offset
        left_curve_pts = compute_curve_points(
            lens_obj.left_surface_func,
            rect_top_u,
            rect_bot_u,
            -step_user,
            lc.rotation_deg,
            cx_user=cx_u,
            cy_user=cy_u,
        )
        right_curve_pts = compute_curve_points(
            lens_obj.right_surface_func,
            rect_bot_u,
            rect_top_u,
            step_user,
            lc.rotation_deg,
            cx_user=cx_u,
            cy_user=cy_u,
        )

        # Keep all curve points as computed from the surface functions.
        # Do NOT force endpoints to rectangle corners — the curves should
        # reflect the actual X function results wherever they land.

        # Compute the four rotated corners of the lens body rectangle.
        # These are sent to the frontend for drawing straight top/bottom lines.
        corners_user = [
            (rect_left_u, rect_top_u),
            (rect_right_u, rect_top_u),
            (rect_right_u, rect_bot_u),
            (rect_left_u, rect_bot_u),
        ]
        if abs(lc.rotation_deg) > 1e-9:
            theta = math.radians(lc.rotation_deg)
            cos_t = math.cos(theta)
            sin_t = math.sin(theta)
            corners_disp = [
                (
                    to_display_x((ux - cx_u) * cos_t - (uy - cy_u) * sin_t + cx_u),
                    to_display_y((ux - cx_u) * sin_t + (uy - cy_u) * cos_t + cy_u),
                )
                for ux, uy in corners_user
            ]
        else:
            corners_disp = [to_display(ux, uy) for ux, uy in corners_user]

        dlr = {
            "lens_index": orig_idx,
            "lens_name": lc.name or f"Lens {orig_idx + 1}",
            "element_type": lc.element_type,
            "x_offset_display": to_display_x(lc.x_offset),
            "rect_left": to_display_x(rect_left_u),
            "rect_right": to_display_x(rect_right_u),
            "rect_top": to_display_y(rect_top_u),
            "rect_bottom": to_display_y(rect_bot_u),
            "rect_width": abs(to_display_x(rect_right_u) - to_display_x(rect_left_u)),
            "rect_height": abs(to_display_y(rect_bot_u) - to_display_y(rect_top_u)),
            "corners": corners_disp,  # [(x,y), ...] four rotated corners in order: TL, TR, BR, BL
            # Top and bottom edges: from actual curve endpoints so they
            # meet the surfaces exactly (not from fixed rectangle corners).
            "top_line": [left_curve_pts[0], right_curve_pts[-1]],  # top: left→right
            "bottom_line": [
                left_curve_pts[-1],
                right_curve_pts[0],
            ],  # bottom: left→right
            "left_curve": left_curve_pts,
            "right_curve": right_curve_pts,
            "rays": [
                {
                    "entry_y": to_display_y(r.entry_y),
                    "exit_y": to_display_y(r.exit_y),
                    "entry_x": to_display_x(r.entry_x),
                    "exit_x": to_display_x(r.exit_x),
                    "target_x": to_display_x(r.target_x),
                    "target_y": to_display_y(r.target_y),
                    "path": [to_display(px, py) for px, py in r.path],
                    "entry_angle": round(r.entry_angle, 2),
                    "target_angle": round(r.target_angle, 2),
                    # User-space values for analysis
                    "entry_x_user": r.entry_x,
                    "entry_y_user": r.entry_y,
                    "exit_x_user": r.exit_x,
                    "exit_y_user": r.exit_y,
                    "target_x_user": r.target_x,
                    "target_y_user": r.target_y,
                    "stopped_by_tir": r.stopped_by_tir,
                }
                for r_list in rays_at_lens
                for r in r_list
            ],
        }
        display_lens_results.append(dlr)

    # Sort lens results by original dialog index (left-to-right sorting was for tracing only)
    display_lens_results.sort(key=lambda d: d["lens_index"])

    # Target X/Y for display: the display boundary (USER_X_MAX -> x = 2.0)
    target_x_d = user_x_to_display(USER_X_MAX, display_left, display_right)
    target_y_d = user_y_to_display(USER_Y_MAX, display_top, display_bottom)
    return TraceResult(
        rays=display_rays,
        display_width=display_width,
        display_height=display_height,
        lens_results=display_lens_results,
        target_x=target_x_d,
        target_y=target_y_d,
    )
