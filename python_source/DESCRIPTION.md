# python_source/ — Python Backend

All Python code for the ray tracer lives here. The directory is organized into four modules plus a templates subdirectory.

## Module Overview

### main.py — FastAPI Application
The web server entry point. Handles HTTP routes, serves the HTML page, exposes REST API endpoints for:
- Loading and saving session configurations
- Triggering a ray trace computation (returns ray path data as JSON)
- Serving static assets (if any)

Uses `fastapi.templating.Jinja2Templates` for server-side HTML rendering.

### database.py — SQLite Session Storage
Manages a SQLite database (`raytracer.db`) with a single `sessions` table:

| Column          | Type    | Description                          |
|-----------------|---------|--------------------------------------|
| id              | INTEGER | Primary key, auto-increment          |
| name            | TEXT    | Human-readable session name          |
| left_surface    | TEXT    | Python math expression for left surface (y as function of x) |
| right_surface   | TEXT    | Python math expression for right surface |
| refractive_index| REAL    | Index of refraction (n)              |
| ray_count       | INTEGER | Number of parallel rays to generate  |
| created_at      | TEXT    | ISO timestamp                        |
| updated_at      | TEXT    | ISO timestamp                        |

Provides `save_session()`, `load_session()`, `list_sessions()`, `delete_session()` functions.

### tracer.py — Core Ray Tracer Engine
The physics computation engine. Contains:

- `Ray` dataclass: position (x, y), direction (dx, dy), color
- `Lens` dataclass: left_surface_func, right_surface_func, refractive_index
- `trace_ray(ray, lens, display_width, display_height)` → list of (x, y) path points
- `generate_rays(count, display_height)` → list of parallel horizontal rays from left edge
- `run_trace(config)` → full trace result: all ray paths and target hit positions

### lens.py — Lens Surface & Refraction Math
Handles the geometric optics:

- `evaluate_surface(surface_func, y)` → x position where a horizontal ray at height y intersects the surface
- `surface_normal(surface_func, x, y)` → unit normal vector at a point on the surface
- `snells_law(n1, n2, incident_dir, normal)` → refracted direction vector
- `ray_line_intersection(ray_origin, ray_dir, surface_func, search_range)` → find intersection point
- `safe_eval(expression, x)` → safely evaluate a Python math expression with `x` as variable (uses `ast` module for safety, allows only math operations and common functions)

## Template Directory

### templates/index.html
The single-page web UI. Contains:
- Form inputs for lens left surface equation, right surface equation, refractive index, ray count
- Buttons: Run, Save Session, Load Session, Delete Session
- `<canvas>` element for ray visualization
- Table showing target hit positions
- JavaScript for Canvas rendering (drawing lens outline, ray paths, target line) and API calls
