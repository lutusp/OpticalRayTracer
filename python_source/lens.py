"""
Lens surface evaluation and Snell's Law refraction math.

Coordinate system architecture:
  - USER SPACE: (-2, +2) for x axis, (-1, +1) for y axis.
    * x = -2 is the display left edge, x = +2 is the display right edge.
    * y = -1 is the display bottom, y = +1 is the display top.
    * (0, 0) is the display center (optical axis intersection).
    * Surface equations y -> x are evaluated in user space.
    * Rectangle dimensions are specified in user space.
  - DISPLAY SPACE: pixel coordinates on the canvas.
    * Only rendering functions see display space.
    * All physics (tracing, refraction) operates in user space.

Coordinate conversion uses PROJECT.txt's ntrp (nearest-point linear interpolation):
    def ntrp(x, xa, xb, ya, yb): return (x - xa) * (yb - ya) / (xb - xa) + ya

This ensures user-entered equations, rectangle dimensions, and all physics
live in the intuitive -1..1 user space, while graphics are derived.

The lens has a central rectangular block of user-specified width and height.
The surfaces are the left and right faces of this block. The user expression
defines a **curve offset** in user-space x units.  The expression is
evaluated directly — no internal sign flipping — and added to the body-edge
position.  The user controls the sign:

    Positive curve  →  surface moves rightward (higher x)
    Negative curve  →  surface moves leftward (lower x)

The curve is added to the left body edge and to the right body edge:

    left_surface(y)  = body_left + curve(y)
    right_surface(y) = body_right + curve(y)

When auto_align=True, the curve is anchored to zero at the body edges
(y = ±half_height).  The `rect_width` and `rect_height` parameters
define the body so the expression scales with the lens dimensions.
"""

import ast
import math
from typing import Callable


# ---------------------------------------------------------------------------
# Coordinate transformations (PROJECT.txt)
# ---------------------------------------------------------------------------

def ntrp(x: float, xa: float, xb: float, ya: float, yb: float) -> float:
    """
    Linear interpolation / extrapolation (PROJECT.txt).

    Maps a value x from the range [xa, xb] into the range [ya, yb].
    This is the exact function specified in PROJECT.txt:
        def ntrp(x, xa, xb, ya, yb): return (x-xa) * (yb-ya) / (xb-xa) + ya
    """
    return (x - xa) * (yb - ya) / (xb - xa) + ya


# User-space and display-space bounds
USER_X_MIN = -2.0
USER_X_MAX = 2.0
USER_Y_MIN = -1.0
USER_Y_MAX = 1.0


def user_x_to_display(x_user: float, display_left: float, display_right: float) -> float:
    """Convert user-space x to display-space x."""
    return ntrp(x_user, USER_X_MIN, USER_X_MAX, display_left, display_right)


def user_y_to_display(y_user: float, display_top: float, display_bottom: float) -> float:
    """Convert user-space y to display-space y (top=0, bottom=height).

    User space: y=-1 is bottom, y=+1 is top.
    Display space: y=0 is top, positive y goes downward.

    So: user_y=-1 -> display_y=height (bottom), user_y=+1 -> display_y=0 (top).
    """
    return ntrp(y_user, USER_Y_MIN, USER_Y_MAX, display_bottom, display_top)


def display_to_user_x(x_display: float, display_left: float, display_right: float) -> float:
    """Convert display-space x to user-space x."""
    return ntrp(x_display, display_left, display_right, USER_X_MIN, USER_X_MAX)


def display_to_user_y(y_display: float, display_top: float, display_bottom: float) -> float:
    """Convert display-space y to user-space y."""
    return ntrp(y_display, display_top, display_bottom, USER_Y_MIN, USER_Y_MAX)


# ---------------------------------------------------------------------------
# Safe math expression evaluator
# ---------------------------------------------------------------------------

def safe_eval_expression(expression: str, A: float = 1.0, B: float = 1.0) -> Callable[[float], float]:
    """
    Parse a math expression string into a callable f(y) -> x.

    Only allows standard Python numeric operators and common math functions.
    Raises ValueError on unsafe or invalid expressions.

    The expression should use 'y' as the variable.
    Optional parameters 'A' and 'B' can be passed at runtime.
    Example: "A*sqrt(1-y*y)"
    """
    # First, do a static safety check by walking the AST.
    _validate_ast(ast.parse(expression, mode="eval"))

    # Pre-compile the expression once so we avoid reparsing the AST
    # on every surface evaluation.  This yields a 3-5x speedup.
    compiled = compile(ast.parse(expression, mode="eval"), '<surface_expr>', 'eval')

    # Build a restricted namespace with only allowed math functions/constants.
    safe_ns = {
        "sin": math.sin, "cos": math.cos, "tan": math.tan,
        "asin": math.asin, "acos": math.acos, "atan": math.atan,
        "sqrt": math.sqrt, "exp": math.exp, "log": math.log,
        "log10": math.log10, "abs": abs, "pow": pow,
        "pi": math.pi, "e": math.e,
    }

    def f(y_val: float) -> float:
        """Evaluate the surface equation at the given y.

        Both A and B are available in the expression — either variable
        can appear in either surface equation.
        """
        try:
            return eval(compiled, {"__builtins__": {}}, {**safe_ns, "y": y_val, "A": A, "B": B})
        except (ValueError, OverflowError):
            return float('nan')

    return f


def _validate_ast(tree: ast.Module) -> None:
    """
    Walk the AST and raise ValueError if any disallowed constructs are found.
    Only numeric literals, variables, binops, unary ops, and function calls
    to allowed math names are permitted.
    """
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant):
            # Only allow numeric constants
            if not isinstance(node.value, (int, float)):
                raise ValueError(f"Non-numeric constant: {node.value!r}")
        elif isinstance(node, ast.Name):
            # 'y' is the only required variable; 'A' and 'B' are optional parameters
            if node.id not in (
                "y", "A", "B",
                "sin", "cos", "tan",
                "asin", "acos", "atan",
                "sqrt", "exp", "log", "log10",
                "abs", "pow",
            ):
                raise ValueError(f"Unauthorized name: {node.id}")
        elif isinstance(node, ast.BinOp):
            if type(node.op) not in (
                ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow,
            ):
                raise ValueError(f"Unauthorized operator: {type(node.op).__name__}")
        elif isinstance(node, ast.UnaryOp):
            if type(node.op) not in (ast.USub, ast.UAdd):
                raise ValueError(f"Unauthorized unary operator: {type(node.op).__name__}")
        elif isinstance(node, ast.Call):
            # Only allow calls to names that will be in the safe namespace
            if isinstance(node.func, ast.Name):
                if node.func.id not in (
                    "sin", "cos", "tan",
                    "asin", "acos", "atan",
                    "sqrt", "exp", "log", "log10",
                    "abs", "pow",
                ):
                    raise ValueError(f"Unauthorized function: {node.func.id}")
            else:
                raise ValueError("Only simple function calls allowed")
        elif isinstance(node, ast.Expression):
            pass  # Top-level wrapper, ignore
        elif isinstance(node, (ast.Add, ast.Sub, ast.Mult, ast.Div,
                               ast.Pow, ast.USub, ast.UAdd)):
            pass  # Operators are checked via BinOp/UnaryOp above
        elif isinstance(node, (ast.Load, ast.Store, ast.Del)):
            pass  # AST context markers, always safe
        else:
            raise ValueError(f"Disallowed AST node: {type(node).__name__}")


# ---------------------------------------------------------------------------
# Surface geometry helpers
# ---------------------------------------------------------------------------

def surface_x(surface_func: Callable[[float], float], y: float) -> float:
    """
    Evaluate x = surface_func(y).

    Since surfaces are now defined as x = f(y), this is a direct evaluation.
    Returns nan if the expression is undefined at this y.
    """
    result = surface_func(y)
    return result


def make_surface_with_offset(
    expression: str, edge_at_zero: float,
    A: float = 1.0, B: float = 1.0,
) -> Callable[[float], float]:
    """
    Evaluate the user's surface expression to get a curve value.

    The expression is evaluated directly — the result is an offset
    value.  The caller (LensConfig.build) shifts this offset left or
    right by half the lens body width to position the surface curve.

    Args:
        expression: User-entered math expression in terms of y.
        edge_at_zero: Deprecated; kept for API compatibility.
        A, B: Numeric values substituted into the expression.

    Returns:
        Callable f(y) -> curve value in user space.
    """
    fn = safe_eval_expression(expression, A=A, B=B)

    def surface(y: float) -> float:
        val = fn(y)
        if not math.isfinite(val):
            return float('nan')
        return val

    return surface


def surface_normal(surface_func: Callable[[float], float], x: float,
                   y: float, dy: float = 1e-6) -> tuple[float, float]:
    """
    Compute the unit normal vector at (x, y) on the surface x = f(y).

    For x = f(y), the tangent vector is (f'(y), 1) in (dx, dy) space,
    so the normal is (1, -f'(y)) normalized, pointing in the +x direction
    for surfaces that open to the right.

    Args:
        surface_func: Callable x = f(y).
        x, y: Point on the surface.
        dy: Step size for central difference derivative.

    Returns:
        (nx, ny) unit normal vector.
    """
    dx = (surface_func(y + dy) - surface_func(y - dy)) / (2 * dy)
    # Normal = (1, -dx/dy), normalized
    length = math.sqrt(dx * dx + 1)
    nx = 1.0 / length
    ny = -dx / length
    return (nx, ny)


# ---------------------------------------------------------------------------
# Rotated surface helpers & unified collision detection
# ---------------------------------------------------------------------------
# These utilities wrap unrotated surface functions with rotation transforms.
# They are used by the tracer to evaluate rotated surfaces and normals in
# global coordinates. See tracer.py for the main intersection-finding logic.


def surface_normal_rotated(
    surface_func: Callable[[float], float],
    global_x: float, global_y: float,
    cx: float, cy: float,
    rotation_deg: float,
    dy: float = 1e-6,
) -> tuple[float, float]:
    """
    Compute the unit normal vector at a point on a rotated lens surface.

    1. Transform global point to local frame
    2. Compute normal in local frame using unrotated surface derivative
    3. Rotate normal by +θ to get global-space normal

    Args:
        surface_func: Unrotated surface function x = f(y) in local frame.
        global_x, global_y: Point on the rotated surface in global coordinates.
        cx, cy: Lens center in global coordinates.
        rotation_deg: Rotation angle in degrees.
        dy: Step size for derivative.

    Returns:
        (nx, ny) unit normal vector in global coordinates.
    """
    if abs(rotation_deg) < 1e-9:
        return surface_normal(surface_func, global_x, global_y, dy)

    theta = math.radians(rotation_deg)
    cos_t = math.cos(theta)
    sin_t = math.sin(theta)

    # Transform global point to local frame
    xl = (global_x - cx) * cos_t + (global_y - cy) * sin_t + cx
    yl = -(global_x - cx) * sin_t + (global_y - cy) * cos_t + cy

    # Compute normal in local frame
    nx_local, ny_local = surface_normal(surface_func, xl, yl, dy)

    # Rotate normal by +θ to get global-space normal
    # (same rotation as rendering applies to curve points)
    nx_global = nx_local * cos_t - ny_local * sin_t
    ny_global = nx_local * sin_t + ny_local * cos_t

    return (nx_global, ny_global)


def body_edge_normal(
    cx: float, cy: float,
    rotation_deg: float,
    edge: str,  # 'top' or 'bottom'
    dy: float = 1e-6,
) -> tuple[float, float]:
    """
    Compute the unit normal for a body edge (top/bottom) of a lens.

    In the lens's local frame, the top edge is a horizontal line at y = half_height,
    and the bottom edge at y = -half_height. The normal points outward from the lens.

    For rotated lenses, the edges are slanted in global coordinates, so the normal
    must be rotated by +θ to get the global-space normal.

    Args:
        cx, cy: Lens center in global coordinates.
        rotation_deg: Rotation angle in degrees.
        edge: 'top' or 'bottom'.
        dy: Unused but kept for API consistency.

    Returns:
        (nx, ny) unit normal vector in global coordinates, pointing outward.
    """
    # In local frame (unrotated):
    #   Top edge: normal = (0, -1) (pointing up, outward)
    #   Bottom edge: normal = (0, +1) (pointing down, outward)
    # Wait — the local y axis is the same as global y (only rotated around z).
    # For y = f(x) surfaces, normal = (1, -dx/dy).
    # For top edge (y = constant), in local coords: tangent = (1, 0), normal = (0, 1)
    # The normal points toward +y (upward in local frame) for top edge.
    # For bottom edge: normal = (0, -1) (downward in local frame).

    if edge == 'top':
        nx_local, ny_local = 0.0, 1.0
    else:
        nx_local, ny_local = 0.0, -1.0

    if abs(rotation_deg) < 1e-9:
        return (nx_local, ny_local)

    theta = math.radians(rotation_deg)
    cos_t = math.cos(theta)
    sin_t = math.sin(theta)

    # Rotate by +θ (direction vector)
    nx_global = nx_local * cos_t - ny_local * sin_t
    ny_global = nx_local * sin_t + ny_local * cos_t

    return (nx_global, ny_global)


def reflect(incident_dir: tuple[float, float],
            normal: tuple[float, float]) -> tuple[float, float]:
    """
    Reflect a direction vector about a normal (mirror mode).

    R = D - 2(D·N)N.  For unit D and N, |R| is always 1.0.

    Args:
        incident_dir: (dx, dy) unit vector of the incident ray.
        normal: (nx, ny) unit normal vector at the surface.

    Returns:
        (dx, dy) unit vector of the reflected ray.
    """
    dx, dy = incident_dir
    nx, ny = normal
    dot = dx * nx + dy * ny
    rx = dx - 2.0 * dot * nx
    ry = dy - 2.0 * dot * ny
    rlen = math.sqrt(rx * rx + ry * ry)
    if rlen > 0:
        return (rx / rlen, ry / rlen)
    return (0.0, 0.0)


def find_collision_candidates(
    origin: tuple[float, float],
    direction: tuple[float, float],
    left_surface_func: Callable[[float], float],
    right_surface_func: Callable[[float], float],
    _left_surface_func_raw: Callable[[float], float] | None,
    _right_surface_func_raw: Callable[[float], float] | None,
    y_bot: float,
    y_top: float,
    cx: float,
    cy: float,
    rotation_deg: float = 0.0,
    local_half_height: float = 0.0,
    local_half_width: float = 0.0,
) -> list[tuple[float, float, float, str]]:
    """
    Unified surface collision finder for a ray and a lens.

    Tests all 4 surfaces (left curve, right curve, top edge, bottom edge)
    and returns collision candidates sorted by t ascending.

    For a point P = origin + t * direction, the residual for curved surfaces
    is: local_x(P(t)) - surface_x(local_y(P(t))).  A zero-crossing of this
    residual means the ray intersects the surface.

    For flat edges, the intersection is solved via direct algebra.

    Args:
        origin: (ox, oy) ray origin in global (user) coordinates.
        direction: (dx, dy) unit direction vector.
        left_surface_func: Clamped left surface x = f(y).
        right_surface_func: Clamped right surface x = f(y).
        _left_surface_func_raw: Unclamped left surface (for bisection).
        _right_surface_func_raw: Unclamped right surface (for bisection).
        y_bot, y_top: Global y-coordinates of the lens body edges.
            Used for flat-edge detection and surface function calls.
        cx, cy: Lens center in global coords.
        rotation_deg: Z-axis rotation of the lens.
        local_half_height: Half the lens body height in the lens's local
            frame. Used for local-coordinate validation of collision points.

    Returns:
        List of (t, x, y, surface_name) sorted by t ascending.
        surface_name is 'left', 'right', 'top', or 'bottom'.
        Only candidates with t > 1e-12 are included (avoids self-intersection).
    """
    candidates: list[tuple[float, float, float, str]] = []
    ox, oy = origin
    dx, dy = direction
    has_rotation = abs(rotation_deg) > 1e-9

    def _local_coords(gx: float, gy: float) -> tuple[float, float]:
        """Transform a global point into the lens's local frame."""
        if not has_rotation:
            return (gx, gy)
        theta = math.radians(rotation_deg)
        cos_t = math.cos(theta)
        sin_t = math.sin(theta)
        lx = (gx - cx) * cos_t + (gy - cy) * sin_t + cx
        ly = -(gx - cx) * sin_t + (gy - cy) * cos_t + cy
        return (lx, ly)

    def _bisect_residual(
        raw_func: Callable[[float], float],
        t_start: float = 0.0,
        t_guess: float = 1.0,
    ) -> tuple[float, float, float] | None:
        """
        Find a sign change in the surface residual via exponential search,
        then bisection.  Returns (t_hit, x_hit, y_hit) or None.

        The surface functions (raw_func) expect **global** y and internally
        shift by y_offset.  The residual is computed in local coords
        (local_x - surface_x), so we transform the ray point to local frame
        for the x comparison but pass global y to the surface function.
        """
        def residual(t: float) -> float:
            rx = ox + t * dx
            ry = oy + t * dy
            lx, ly = _local_coords(rx, ry)
            ls = raw_func(ry)
            if not math.isfinite(ls):
                return float('nan')
            return lx - ls

        t_lo = t_start
        f_lo = residual(t_lo)
        if math.isfinite(f_lo) and abs(f_lo) < 1e-10:
            t_lo = 1e-6
            f_lo = residual(t_lo)

        t_hi = t_guess
        f_hi = residual(t_hi)

        # Max iterations: 40 gives 2^-40 ~ 1e-12 precision, far more
        # than needed for ray tracing (float64 epsilon is ~1e-16).
        for _ in range(40):
            if math.isfinite(f_hi) and f_lo * f_hi < 0:
                break
            # Only exit early if residual is positive AND increasing
            # (ray heading away from surface). If residual is positive
            # but decreasing, the ray is approaching the surface and we
            # should keep searching for the sign change.
            if f_hi >= f_lo > 0:
                return None
            t_lo = t_hi
            f_lo = f_hi
            t_hi *= 2.0
            f_hi = residual(t_hi)
            if not math.isfinite(f_hi):
                continue
            if math.isfinite(f_lo) and math.isfinite(f_hi):
                if f_lo * f_hi < 0:
                    break
                if f_hi >= f_lo > 0:
                    return None

        if not (math.isfinite(f_hi) and f_lo * f_hi < 0):
            return None

        # Bisection
        for _ in range(40):
            t_mid = (t_lo + t_hi) / 2.0
            f_mid = residual(t_mid)
            if not math.isfinite(f_mid) or abs(f_mid) < 1e-12:
                break
            if f_mid * f_lo < 0:
                t_hi = t_mid
                f_hi = f_mid
            else:
                t_lo = t_mid
                f_lo = f_mid

        t_final = (t_lo + t_hi) / 2.0
        x_final = ox + t_final * dx
        y_final = oy + t_final * dy

        if not math.isfinite(x_final):
            return None

        # Validate the hit point lies within the lens body extent in local coords.
        # The _local_coords transform keeps the lens center at (cx, cy), so the
        # body bounds in local y are cy ± local_half_height.
        # When local_half_height is zero (zero-size lens), reject any hit that
        # is not exactly at the center line — this prevents the bisection from
        # returning phantom hits on the infinite mathematical extension of the
        # surface when the lens has no physical extent.
        if local_half_height >= 0:
            lx_f, ly_f = _local_coords(x_final, y_final)
            # For curved surfaces the local-x extent is NOT a hard limit — the curve
            # can extend beyond the flat body width.  We only check the local-y
            # extent because that determines whether the hit falls on the actual
            # surface segment or on its infinite extension.
            # When local_half_height is zero, use a minimal tolerance so only hits
            # exactly at the center line survive.
            tol = max(local_half_height, 1e-10)
            if ly_f < cy - tol or ly_f > cy + tol:
                return None

        return (t_final, x_final, y_final)

    # --- Curved surfaces ---
    for surface_name, raw_func in [
        ('left', _left_surface_func_raw if _left_surface_func_raw is not None else left_surface_func),
        ('right', _right_surface_func_raw if _right_surface_func_raw is not None else right_surface_func),
    ]:
        result = _bisect_residual(raw_func)
        if result is not None:
            t_hit, x_hit, y_hit = result
            if t_hit > 1e-12:
                candidates.append((t_hit, x_hit, y_hit, surface_name))

    # --- Flat edges: top and bottom ---
    # Determine the edge x extent in local coords.
    # The surface functions take global y (which equals local y ± y_offset)
    # and return the local x of the surface at that y.
    left_at_top = left_surface_func(y_top) if math.isfinite(left_surface_func(y_top)) else float('nan')
    right_at_top = right_surface_func(y_top) if math.isfinite(right_surface_func(y_top)) else float('nan')
    left_at_bot = left_surface_func(y_bot) if math.isfinite(left_surface_func(y_bot)) else float('nan')
    right_at_bot = right_surface_func(y_bot) if math.isfinite(right_surface_func(y_bot)) else float('nan')

    if math.isfinite(left_at_top) and math.isfinite(right_at_top):
        top_x_left = min(left_at_top, right_at_top)
        top_x_right = max(left_at_top, right_at_top)
    else:
        top_x_left, top_x_right = cx - 1.0, cx + 1.0

    if math.isfinite(left_at_bot) and math.isfinite(right_at_bot):
        bot_x_left = min(left_at_bot, right_at_bot)
        bot_x_right = max(left_at_bot, right_at_bot)
    else:
        bot_x_left, bot_x_right = cx - 1.0, cx + 1.0

    # Compute the flat-edge positions in LOCAL coords.
    local_half_h = local_half_height if local_half_height > 0 else abs(y_top - y_bot) / 2.0
    top_edge_local_y = cy + local_half_h
    bot_edge_local_y = cy - local_half_h

    # Corresponding GLOBAL edge positions (for the inverse rotation transform).
    # The global edge y is the edge_y_local transformed back through the rotation.
    def _local_y_to_global(gx_candidate: float, local_y: float) -> float:
        """Given a local x, local y, produce the global y of that point."""
        if abs(rotation_deg) < 1e-9:
            return local_y
        theta = math.radians(rotation_deg)
        # Local point (gx_candidate, local_y) → global via inverse rotation
        # Inverse of _local_coords: rotate by -θ
        # Actually, _local_coords does: lx = (gx-cx)*cos + (gy-cy)*sin + cx
        #                              ly = -(gx-cx)*sin + (gy-cy)*cos + cy
        # Inverse: given (lx, ly), find (gx, gy):
        #   gx = (lx-cx)*cos - (ly-cy)*sin + cx
        #   gy = (lx-cx)*sin + (ly-cy)*cos + cy
        gy = (gx_candidate - cx) * math.sin(theta) + (local_y - cy) * math.cos(theta) + cy
        return gy

    # For each flat edge, transform the ray to local coords and solve for t.
    for edge_y_local, edge_xl, edge_xr, edge_name in [
        (top_edge_local_y, top_x_left, top_x_right, 'top'),
        (bot_edge_local_y, bot_x_left, bot_x_right, 'bottom'),
    ]:
        # Transform ray origin and direction to local frame
        lx_o, ly_o = _local_coords(ox, oy)
        if has_rotation:
            theta = math.radians(rotation_deg)
            ldx = dx * math.cos(theta) + dy * math.sin(theta)
            ldy = -dx * math.sin(theta) + dy * math.cos(theta)
        else:
            ldx, ldy = dx, dy

        # Solve: ly_o + t * ldy = edge_y_local
        # Only use ldy to solve — the edge is at a fixed y, and the ray
        # must have a non-zero dy component to reach it.
        if abs(ldy) > 1e-15:
            t = (edge_y_local - ly_o) / ldy
        else:
            continue  # ray parallel to edge, no intersection

        if t <= 1e-12:
            continue  # behind the ray

        # Local x at intersection
        lx_exit = lx_o + t * ldx
        if lx_exit < edge_xl - 1e-10 or lx_exit > edge_xr + 1e-10:
            continue

        # Transform exit point back to global
        if abs(rotation_deg) < 1e-9:
            gx, gy = lx_exit, edge_y_local
        else:
            theta = math.radians(rotation_deg)
            gx = (lx_exit - cx) * math.cos(theta) - (edge_y_local - cy) * math.sin(theta) + cx
            gy = (lx_exit - cx) * math.sin(theta) + (edge_y_local - cy) * math.cos(theta) + cy

        candidates.append((t, gx, gy, edge_name))

    # Sort by t ascending
    candidates.sort(key=lambda c: c[0])
    return candidates


def find_target_plane_collision(
    origin: tuple[float, float],
    direction: tuple[float, float],
    target_x: float,
    y_min: float = USER_Y_MIN,
    y_max: float = USER_Y_MAX,
) -> tuple[float, float, float] | None:
    """
    Find where a ray hits a vertical target plane at a given x.

    Ray: P(t) = origin + t * direction, t > 0.
    Target plane: x = target_x.  Only returns a hit if the intersection
    point lies within the display bounds [y_min, y_max]; otherwise
    returns None so the ray continues toward the display boundary.

    Args:
        origin: (ox, oy) ray origin.
        direction: (dx, dy) unit direction vector.
        target_x: The x-coordinate of the target plane.
        y_min, y_max: Y bounds for the target plane.

    Returns:
        (t, x, y) of intersection, or None if no hit or intersection
        lies outside the display y-bounds.
    """
    ox, oy = origin
    dx, dy = direction
    if abs(dx) > 1e-15:
        t = (target_x - ox) / dx
        if t > 1e-12:
            y = oy + t * dy
            # Only count as a hit if y is within display bounds
            if y_min - 1e-10 <= y <= y_max + 1e-10:
                y = max(y_min, min(y_max, y))
                return (t, target_x, y)
            else:
                return None
    elif abs(dy) > 1e-15:
        # Vertical ray: extend to top/bottom edge
        if dy > 0:
            y = y_max
        else:
            y = y_min
        x = max(USER_X_MIN, min(USER_X_MAX, ox))
        # Compute t for this point in dy direction
        t = (y - oy) / dy
        if t > 1e-12:
            return (t, x, y)
    return None


def find_lens_and_target_collisions(
    origin: tuple[float, float],
    direction: tuple[float, float],
    lens_collision_candidates: list[tuple[float, float, float, str]],
    target_x: float | None = None,
    y_min: float = USER_Y_MIN,
    y_max: float = USER_Y_MAX,
) -> list[tuple[float, float, float, str]]:
    """
    Combine lens surface collisions and target plane into one unified list.

    Each candidate is tagged with a type prefix:
      ('lens', surface_name) or ('target',)

    Args:
        origin: Ray origin in global coordinates.
        direction: Ray direction.
        lens_collision_candidates: From find_collision_candidates(), each
            item is (t, x, y, surface_name).
        target_x: If not None, add a target-plane collision at this x.

    Returns:
        List of (t, x, y, tag) sorted by t ascending.
        tag is ('lens', surface_name) or ('target',).
    """
    result: list[tuple[float, float, float, str]] = []
    for t, x, y, surface_name in lens_collision_candidates:
        result.append((t, x, y, ('lens', surface_name)))
    if target_x is not None:
        target_result = find_target_plane_collision(
            origin, direction, target_x, y_min, y_max
        )
        if target_result is not None:
            t, tx, ty = target_result
            result.append((t, tx, ty, ('target',)))
    result.sort(key=lambda c: c[0])
    return result


def ray_display_boundary_exit(
    origin: tuple[float, float],
    direction: tuple[float, float],
    x_min: float = USER_X_MIN,
    x_max: float = USER_X_MAX,
    y_min: float = USER_Y_MIN,
    y_max: float = USER_Y_MAX,
) -> tuple[float, float]:
    """
    Find the point where a ray exits the user-space display rectangle.

    Ray: P(t) = origin + t * direction, t > 0.
    Display bounds: x in [x_min, x_max], y in [y_min, y_max].

    Returns the (x, y) of the first boundary crossing.

    Args:
        origin: (ox, oy) ray origin (assumed to be inside or on the boundary).
        direction: (dx, dy) direction vector.
        x_min, x_max: User-space x bounds.
        y_min, y_max: User-space y bounds.

    Returns:
        (exit_x, exit_y) in user-space coordinates.
    """
    ox, oy = origin
    dx, dy = direction

    t_values: list[float] = []

    # Vertical boundaries (x = x_min or x = x_max)
    if abs(dx) > 1e-15:
        for x_target in (x_min, x_max):
            t = (x_target - ox) / dx
            if t > 1e-12:
                y = oy + t * dy
                if y_min - 1e-10 <= y <= y_max + 1e-10:
                    t_values.append(t)

    # Horizontal boundaries (y = y_min or y = y_max)
    if abs(dy) > 1e-15:
        for y_target in (y_min, y_max):
            t = (y_target - oy) / dy
            if t > 1e-12:
                x = ox + t * dx
                if x_min - 1e-10 <= x <= x_max + 1e-10:
                    t_values.append(t)

    # Pick the smallest positive t (first boundary hit)
    if t_values:
        t_best = min(t_values)
        exit_x = ox + t_best * dx
        exit_y = oy + t_best * dy
        return (exit_x, exit_y)

    # Fallback: shouldn't happen, but return origin if direction is zero
    return (ox, oy)


def snells_law(n1: float, n2: float,
               incident_dir: tuple[float, float],
               normal: tuple[float, float]) -> tuple[float, float]:
    """
    Compute the refracted direction using Snell's Law.

    Args:
        n1: Refractive index of the medium the ray is coming from.
        n2: Refractive index of the medium the ray is entering.
        incident_dir: (dx, dy) unit vector of the incident ray.
        normal: (nx, ny) unit normal vector at the surface.

    Returns:
        (dx, dy) unit vector of the refracted ray.
        Returns (0, 0) if total internal reflection occurs.
    """
    ix, iy = incident_dir
    nx, ny = normal

    # Ensure normal points against the incident direction
    dot_in_normal = ix * nx + iy * ny
    if dot_in_normal > 0:
        nx, ny = -nx, -ny

    # sin(theta1) = |incident x normal| (2D cross product magnitude)
    sin_theta1 = abs(ix * ny - iy * nx)
    cos_theta1 = abs(dot_in_normal)

    # Snell's Law: sin(theta2) = (n1/n2) * sin(theta1)
    ratio = n1 / n2
    sin_theta2 = ratio * sin_theta1

    # Total internal reflection
    if sin_theta2 > 1.0:
        return (0.0, 0.0)

    cos_theta2 = math.sqrt(1.0 - sin_theta2 * sin_theta2)

    # Refracted direction = ratio * incident + (ratio*cos(theta1) - cos(theta2)) * normal
    rx = ratio * ix + (ratio * cos_theta1 - cos_theta2) * nx
    ry = ratio * iy + (ratio * cos_theta1 - cos_theta2) * ny

    # Normalize
    rlen = math.sqrt(rx * rx + ry * ry)
    if rlen > 0:
        return (rx / rlen, ry / rlen)
    return (0.0, 0.0)
