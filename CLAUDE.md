# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

A web-based optical ray tracer that simulates parallel light rays passing through a two-surface lens, visualized in real-time on an HTML Canvas. Users provide two mathematical expressions defining the lens surfaces and an index of refraction; the system traces rays using Snell's Law and displays the results.

## Directory Structure

```
ray_tracer/
├── PROJECT.txt           # Original project description
├── DESCRIPTION.md        # Detailed project overview
├── CLAUDE.md             # This file
├── requirements.txt      # Python dependencies
├── run.sh                # Startup script
├── raytracer.db          # SQLite database (created at runtime)
└── python_source/        # All Python code
    ├── main.py            # FastAPI application entry point
    ├── database.py        # SQLite session config storage
    ├── tracer.py          # Core ray tracer engine
    ├── lens.py            # Lens surface evaluation & Snell's Law
    └── templates/
        └── index.html     # Web UI with Canvas rendering + JS
```

## How It Works

1. **Ray Generation**: Parallel horizontal rays from the left display edge, spaced evenly vertically
2. **Lens Intersection**: Each ray's path is tested for intersection with the left lens surface (y = f(x) inverted via bisection)
3. **First Refraction**: Snell's Law bends the ray entering the lens material (n_air → n_lens)
4. **Internal Propagation**: Ray travels through lens interior to the right surface
5. **Second Refraction**: Snell's Law bends the ray exiting back into air (n_lens → n_air)
6. **Target Recording**: Ray continues to the target, landing position recorded
7. **Visualization**: Canvas renders lens outline, all ray paths (rainbow-colored), and target readout table

## Running the Project

```bash
# Install dependencies
pip install -r requirements.txt

# Start the server (default port 8000)
./run.sh

# Or specify a port
./run.sh 8080

# Or directly
uvicorn python_source.main:app --host 0.0.0.0 --port 8000 --reload
```

Then open http://localhost:8000 in a browser.

## API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| GET | `/` | Main web UI page |
| POST | `/api/trace` | Run a ray trace (form data: left_surface, right_surface, refractive_index, ray_count) |
| GET | `/api/sessions` | List all saved session configs |
| POST | `/api/sessions` | Save/update a session config (form data) |
| GET | `/api/sessions/{id}` | Load a specific session |
| DELETE | `/api/sessions/{id}` | Delete a session |

## Core Modules

- **`python_source/lens.py`**: Safe math expression evaluation (AST-based), surface equation inversion (bisection), surface normal computation, Snell's Law refraction with total internal reflection detection
- **`python_source/tracer.py`**: Ray generation, single-ray tracing through both lens surfaces, full batch trace, rainbow color assignment, RayPath/TraceResult data classes
- **`python_source/database.py`**: SQLite CRUD for session configs (lens equations, refractive index, ray count). Single `sessions` table. No ray path data stored — only configurations.
- **`python_source/main.py`**: FastAPI app with Jinja2 templates, routes for UI and REST API
- **`python_source/templates/index.html`**: Single-page UI with Canvas rendering, form inputs, session management, target results table

## Key Math

- **Snell's Law**: n₁ sin(θ₁) = n₂ sin(θ₂), implemented as vector refraction
- **Surface inversion**: Given y, find x on surface y = f(x) using bisection search
- **Surface normal**: For y = f(x), normal = (-f'(x), 1) normalized, computed via central difference
- **Ray-surface intersection**: Parametric ray P(t) = origin + t·direction vs surface y = f(origin_x + t·dx)

## Architecture Notes

- Python handles all physics computation; the frontend only renders and collects user input
- SQLite stores only session configurations, not ray trace results (results are transient)
- Lens surfaces are defined as y = f(x) expressions, allowing arbitrary shapes (spherical, aspherical, custom)
- The frontend mirrors the Python safe_eval logic in JavaScript for lens outline rendering
