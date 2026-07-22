"""
FastAPI application entry point for the ray tracer.

Serves the web UI and provides REST API endpoints for:
- Running ray traces (single or multi-lens)
- Saving/loading/deleting session configurations.
  Each session is stored as a separate .db file named after the session.
"""

import json
import math

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .database import (
    SessionConfig, LensRow,
    save_session, load_session_by_name, load_lenses_by_name,
    delete_session_by_name, list_sessions, clone_session,
)
from .tracer import run_trace, LensConfig


app = FastAPI(title="Ray Tracer", version="1.0.0")

templates = Jinja2Templates(directory="python_source/templates")

app.mount("/static", StaticFiles(directory="python_source/static"), name="static")


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------

@app.get("/", response_class=HTMLResponse)
def index(request: Request):
    """Serve the main ray tracer UI."""
    return templates.TemplateResponse(request, "index.html", {"request": request})


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _serialize_ray(rp) -> dict:
    """Serialize a RayPath for JSON output."""
    tir_point = None
    if rp.tir_point:
        tx, ty = rp.tir_point
        if math.isfinite(tx) and math.isfinite(ty):
            tir_point = (tx, ty)
    return {
        "color": rp.color,
        # User-space values (dataclass fields are now user-space)
        "entry_y_user": round(rp.entry_y, 6) if math.isfinite(rp.entry_y) else 0.0,
        "exit_y_user": round(rp.exit_y, 6) if math.isfinite(rp.exit_y) else 0.0,
        "entry_x_user": round(rp.entry_x, 6) if math.isfinite(rp.entry_x) else 0.0,
        "exit_x_user": round(rp.exit_x, 6) if math.isfinite(rp.exit_x) else 0.0,
        "target_y_user": round(rp.target_y, 6) if math.isfinite(rp.target_y) else 0.0,
        "target_x_user": round(rp.target_x, 6) if math.isfinite(rp.target_x) else 0.0,
        "exit_x_user": rp._exit_x if hasattr(rp, '_exit_x') and math.isfinite(rp._exit_x) else rp.exit_x,
        "exit_y_user": rp._exit_y if hasattr(rp, '_exit_y') and math.isfinite(rp._exit_y) else rp.exit_y,
        "entry_angle": round(rp.entry_angle, 2) if math.isfinite(rp.entry_angle) else 0.0,
        "target_angle": round(rp.target_angle, 2) if math.isfinite(rp.target_angle) else 0.0,
        # Display-space values for canvas rendering
        "entry_y": rp._disp_entry_y if hasattr(rp, '_disp_entry_y') and math.isfinite(rp._disp_entry_y) else 0.0,
        "exit_y": rp._disp_exit_y if hasattr(rp, '_disp_exit_y') and math.isfinite(rp._disp_exit_y) else 0.0,
        "entry_x": rp._disp_entry_x if hasattr(rp, '_disp_entry_x') and math.isfinite(rp._disp_entry_x) else 0.0,
        "exit_x": rp._disp_exit_x if hasattr(rp, '_disp_exit_x') and math.isfinite(rp._disp_exit_x) else 0.0,
        "target_y": rp._disp_target_y if hasattr(rp, '_disp_target_y') and math.isfinite(rp._disp_target_y) else 0.0,
        "target_x": rp._disp_target_x if hasattr(rp, '_disp_target_x') and math.isfinite(rp._disp_target_x) else 0.0,
        "path": rp._disp_path if hasattr(rp, '_disp_path') else rp.path,
        "stopped_by_tir": rp.stopped_by_tir,
        "tir_point": tir_point,
        "reached_target": rp.reached_target,
    }


def _trim(s: str) -> str:
    """Trim leading and trailing whitespace from a string."""
    return s.strip()


def _parse_lenses_json(lenses_json_str: str) -> list:
    """Parse lenses_json string into a list of LensConfig dicts.
    Returns empty list on parse failure."""
    if not lenses_json_str:
        return []
    try:
        raw = json.loads(lenses_json_str)
        if isinstance(raw, list):
            return raw
    except (json.JSONDecodeError, TypeError):
        pass
    return []


def _lens_dict_to_config(d: dict) -> LensConfig:
    """Convert a lens JSON dict to a LensConfig."""
    return LensConfig(
        enabled=d.get("enabled", True),
        name=d.get("name", "Lens"),
        x_offset=d.get("x_offset", 0.0),
        y_offset=d.get("y_offset", 0.0),
        left_surface=_trim(d.get("left_surface", "")),
        right_surface=_trim(d.get("right_surface", "")),
        a_value=d.get("a_value", 0.5),
        b_value=d.get("b_value", 0.5),
        refractive_index=d.get("refractive_index", 1.5),
        rect_width=d.get("rect_width", 0.65),
        rect_height=d.get("rect_height", 1.5),
        auto_align=d.get("auto_align", True),
        element_type=d.get("element_type", "lens"),
        rotation_deg=d.get("rotation_deg", 0.0),
    )


# ---------------------------------------------------------------------------
# API: Ray trace
# ---------------------------------------------------------------------------

@app.post("/api/trace")
def api_trace(
    left_surface: str = Form(""),
    right_surface: str = Form(""),
    refractive_index: float = Form(1.5),
    ray_count: int = Form(20),
    rect_width: float = Form(0.01),
    rect_height: float = Form(1.5),
    lenses_json: str = Form(""),
    target_x_user: float = Form(1.9),
    ray_center_y_user: float = Form(0.0),
    ray_height_user: float = Form(1.5),
    convergence_angle_deg: float = Form(0.0),
    tilt_angle_deg: float = Form(0.0),
    display_width: float = Form(800.0),
    display_height: float = Form(400.0),
):
    """Run a ray trace and return JSON results."""
    raw = _parse_lenses_json(lenses_json)
    if raw:
        lens_configs = [_lens_dict_to_config(d) for d in raw]
    else:
        # Fallback to single-lens form fields
        lens_configs = [LensConfig(
            enabled=True,
            name="Lens 1",
            x_offset=0.0,
            y_offset=0.0,
            left_surface=left_surface,
            right_surface=right_surface,
            a_value=0.5,
            b_value=0.5,
            refractive_index=refractive_index,
            rect_width=rect_width,
            rect_height=rect_height,
            auto_align=True,
            element_type="lens",
            rotation_deg=0.0,
        )]

    try:
        result = run_trace(
            lenses=lens_configs,
            ray_count=ray_count,
            display_width=display_width,
            display_height=display_height,
            ray_center_y_user=ray_center_y_user,
            ray_height_user=ray_height_user,
            convergence_angle_deg=convergence_angle_deg,
            tilt_angle_deg=tilt_angle_deg,
        )
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Trace error: {str(e)}")

    rays_data = [_serialize_ray(rp) for rp in result.rays]

    return {
        "rays": rays_data,
        "target_x": result.target_x,
        "display_width": result.display_width,
        "display_height": result.display_height,
        "lens_results": result.lens_results,
    }


# ---------------------------------------------------------------------------
# API: Startup / Initialization
# ---------------------------------------------------------------------------

@app.get("/api/initial_session")
def api_initial_session():
    """Return the most recently saved session so the frontend can pre-fill the form.

    This is called once on page load (before any save) to populate the
    session-name field with the last session the user worked on.
    """
    sessions = list_sessions()
    if sessions:
        return {"name": sessions[0].name}
    return {"name": None}


# ---------------------------------------------------------------------------
# API: Sessions
# ---------------------------------------------------------------------------

@app.get("/api/sessions")
def api_list_sessions():
    """Return all saved session configurations with their lenses."""
    sessions = list_sessions()
    result = []
    for s in sessions:
        lenses = load_lenses_by_name(s.name)
        lenses_list = []
        for lens in lenses:
            lenses_list.append({
                "name": lens.name,
                "enabled": lens.enabled,
                "x_offset": lens.x_offset,
                "y_offset": lens.y_offset,
                "left_surface": lens.left_surface,
                "right_surface": lens.right_surface,
                "a_value": lens.a_value,
                "b_value": lens.b_value,
                "refractive_index": lens.refractive_index,
                "rect_width": lens.rect_width,
                "rect_height": lens.rect_height,
                "auto_align": lens.auto_align,
                "element_type": lens.element_type,
                "rotation_deg": lens.rotation_deg,
            })
        result.append({
            "id": s.id,
            "name": s.name,
            "ray_count": s.ray_count,
            "ray_center_y_user": s.ray_center_y_user,
            "ray_height_user": s.ray_height_user,
            "target_x_user": s.target_x_user,
            "convergence_angle_deg": s.convergence_angle_deg,
            "tilt_angle_deg": s.tilt_angle_deg,
            "display_width": s.display_width,
            "display_height": s.display_height,
            "lenses": lenses_list,
            "created_at": s.created_at,
            "updated_at": s.updated_at,
        })
    return result


@app.post("/api/sessions")
def api_save_session(
    name: str = Form(...),
    ray_count: int = Form(20),
    ray_center_y_user: float = Form(0.0),
    ray_height_user: float = Form(1.5),
    target_x_user: float = Form(1.9),
    convergence_angle_deg: float = Form(0.0),
    tilt_angle_deg: float = Form(0.0),
    display_width: float = Form(800.0),
    display_height: float = Form(400.0),
    lenses_json: str = Form(""),
    session_id: int = Form(None),
    # Legacy single-lens fields (fallback)
    left_surface: str = Form(""),
    right_surface: str = Form(""),
    refractive_index: float = Form(1.5),
    rect_width: float = Form(0.65),
    rect_height: float = Form(1.5),
):
    """Save or overwrite a session. Each session gets its own .db file."""
    # Build LensRow objects from lenses_json
    raw = _parse_lenses_json(lenses_json)
    if raw:
        lens_rows = [
            LensRow(
                name=ld.get("name", f"Lens {i+1}"),
                enabled=ld.get("enabled", True),
                x_offset=ld.get("x_offset", 0.0),
                y_offset=ld.get("y_offset", 0.0),
                left_surface=_trim(ld.get("left_surface", "")),
                right_surface=_trim(ld.get("right_surface", "")),
                a_value=ld.get("a_value", 0.5),
                b_value=ld.get("b_value", 0.5),
                refractive_index=ld.get("refractive_index", 1.5),
                rect_width=ld.get("rect_width", 0.65),
                rect_height=ld.get("rect_height", 1.5),
                auto_align=ld.get("auto_align", True),
                element_type=ld.get("element_type", "lens"),
                rotation_deg=ld.get("rotation_deg", 0.0),
            )
            for i, ld in enumerate(raw)
        ]
    else:
        # Fallback to single-lens form fields
        lens_rows = [LensRow(
            name="Lens 1",
            enabled=True,
            x_offset=0.0,
            y_offset=0.0,
            left_surface=_trim(left_surface),
            right_surface=_trim(right_surface),
            a_value=0.5,
            b_value=0.5,
            refractive_index=refractive_index,
            rect_width=rect_width,
            rect_height=rect_height,
            auto_align=True,
            element_type="lens",
            rotation_deg=0.0,
        )]

    config = SessionConfig(
        name=name,
        ray_count=ray_count,
        ray_center_y_user=ray_center_y_user,
        ray_height_user=ray_height_user,
        convergence_angle_deg=convergence_angle_deg,
        tilt_angle_deg=tilt_angle_deg,
        display_width=display_width,
        display_height=display_height,
    )

    save_session(config, lens_rows)
    return {"name": name, "message": "Session saved"}


@app.get("/api/sessions/{session_name}")
def api_load_session(session_name: str):
    """Load a single session by name (URL-encoded)."""
    config = load_session_by_name(session_name)
    if config is None:
        raise HTTPException(status_code=404, detail="Session not found")

    lenses = load_lenses_by_name(session_name)
    lenses_list = []
    for lens in lenses:
        lenses_list.append({
            "name": lens.name,
            "enabled": lens.enabled,
            "x_offset": lens.x_offset,
            "y_offset": lens.y_offset,
            "left_surface": lens.left_surface,
            "right_surface": lens.right_surface,
            "a_value": lens.a_value,
            "b_value": lens.b_value,
            "refractive_index": lens.refractive_index,
            "rect_width": lens.rect_width,
            "rect_height": lens.rect_height,
            "auto_align": lens.auto_align,
            "element_type": lens.element_type,
            "rotation_deg": lens.rotation_deg,
        })

    return {
        "id": config.id,
        "name": config.name,
        "ray_count": config.ray_count,
        "ray_center_y_user": config.ray_center_y_user,
        "ray_height_user": config.ray_height_user,
        "target_x_user": config.target_x_user,
        "convergence_angle_deg": config.convergence_angle_deg,
        "tilt_angle_deg": config.tilt_angle_deg,
        "display_width": config.display_width,
        "display_height": config.display_height,
        "lenses": lenses_list,
        "created_at": config.created_at,
        "updated_at": config.updated_at,
    }


@app.delete("/api/sessions/{session_name}")
def api_delete_session(session_name: str):
    """Delete a session by name."""
    if not delete_session_by_name(session_name):
        raise HTTPException(status_code=404, detail="Session not found")
    return {"message": "Session deleted"}


@app.post("/api/sessions/clone")
def api_clone_session(
    source_name: str = Form(...),
):
    """Clone a session database file with an auto-incremented suffix."""
    # Find the next available suffix
    existing = list_sessions()
    existing_names = {s.name for s in existing}
    # Parse out existing suffixes for this base name
    import re
    base = source_name
    pattern = re.compile(re.escape(base) + r'_(\d{2})$')
    max_suffix = 0
    for n in existing_names:
        m = pattern.match(n)
        if m:
            max_suffix = max(max_suffix, int(m.group(1)))
    new_suffix = f"_{max_suffix + 1:02d}"
    new_name = clone_session(source_name, new_suffix)
    if new_name is None:
        raise HTTPException(status_code=404, detail="Session not found")
    return {"name": new_name, "message": f"Cloned as '{new_name}'"}
