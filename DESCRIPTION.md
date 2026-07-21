# Ray Tracer Project

A web-based optical ray tracer that simulates parallel light rays passing through a two-surface lens, visualized in real-time on a web page.

## What It Does

User provides:
- Two mathematical expressions defining the left and right surfaces of an optical lens
- An index of refraction value for the lens material
- A count of parallel horizontal rays to simulate

The system traces each ray through the lens using Snell's Law and displays the results visually, showing ray paths and where they land on the target.

## How It Works

1. **Ray Generation**: Parallel horizontal rays are generated from the left edge of the display at evenly spaced vertical positions.
2. **Lens Surface Intersection**: Each ray's path is tested for intersection with the lens's left surface.
3. **First Refraction**: At the left surface, Snell's Law bends the ray as it enters the lens material.
4. **Internal Propagation**: The bent ray travels through the lens interior to the right surface.
5. **Second Refraction**: At the right surface, Snell's Law bends the ray again as it exits back into air.
6. **Target Recording**: The ray continues to the target on the right, where its landing position is recorded.
7. **Visualization**: Everything is rendered on an HTML Canvas — the lens shape, all ray paths, and the target readout.

## Data Persistence

Session configurations (lens equations, index of refraction, ray count) are stored in SQLite so users can save, reload, and compare different setups.

## Tech Stack

- **Backend**: Python 3 + FastAPI (web server) + SQLite (session storage)
- **Frontend**: HTML5 Canvas + vanilla JavaScript (ray visualization + data entry UI)
- **Physics**: Pure Python ray tracing engine with safe math expression evaluation

## Directory Structure

```
ray_tracer/
├── PROJECT.txt           # Original project description
├── DESCRIPTION.md        # This file — detailed project overview
├── CLAUDE.md             # Claude Code guidance
├── requirements.txt      # Python dependencies
├── run.sh                # Startup script
└── python_source/        # All Python code
    ├── main.py            # FastAPI application entry point
    ├── database.py        # SQLite session config storage
    ├── tracer.py          # Core ray tracer engine
    ├── lens.py            # Lens surface evaluation & Snell's Law
    └── templates/
        └── index.html     # Web UI with Canvas rendering
```
