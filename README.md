# Optical Ray Tracer

![Screenshot](./images/telescope_cassegrain_af5e0b10_sm.png)

This is an updated version of a same-name program I wrote decades ago in Java. Its purpose is to support design and analysis of optical systems -- lenses, mirrors, prisms -- in advance of building optics. It's also an engaging interactive optical principles teaching tool.

The program, written in Python and JavaScript, relies on a local browser for display. The user interface preserves state between sessions, so one can exit, return and continue work on a project.

The application generates modeled beams of light, which are then deflected and/or reflected by lenses and mirrors. The program's mathematical cornerstone is Snell's Law, which defines how glass changes light's direction.

Unlike this program's Java ancestor, this new version supports complex optical modeling projects like that shown above, The shape of lenses is controlled by user-entered plain-text equations, which grants much latitude in lens design. Of particular interest is this program's ability to model hyperbolic lenses, which are much easier to model than to build.

The program's requirements are listed in requirments.txt, which includes fastapi, uvicorn and jinja2, Python libraries meant to support modern full-stack browser-based apps.

**Installation**

* Create a dedicated application directory, unpack this application's archive, and:
* `$ python -m pip install -r requirements.txt`
* Then:
* `$ ./launch_clickable.sh`

On Linux, the launch command will run the program and start the system default browser, pointing to http://localhost:8092. On Windows, well, some adjustment may be required.

**First Launch**

The easiest way to learn this program is to experiment -- look at the provided example "sessions" (meaning projects, more or less), create some optical elements, see what happens. The only slightly complex aspect is that the lens surfaces are controlled by user-entered plain-text equations. Here are some examples:

Spherical lens:

* Left Surface X: -A\*sqrt(1-y\*y)
* Right Surface X: A\*sqrt(1-y\*y)

To simplify code entry, a right-click in the provided entry field will launch a multi-line editing dialog.

To create a lens with one flat and one curved side, simply enter a zero instead of an equation on the intended flat side.

Hyperbolic lens:

* Left Surface X: -sqrt(y\*y+A) \* B
* Right Surface X: sqrt(y\*y+A) \* B

For hyperbolic lenses, one adjusts variables A and B while monitoring the lens' ability to converge light beams to a single point. Hyperbolic lenses solve every issue with spherical lenses ... except their difficulty of creation and their cost. They're part of the reason optical design is still regarded as an art form.

Parabolic surface (example: telescope mirror):

* Left (or right) Surface X: A * y\*y

The two named variables A and B are controlled by adjacent data entry fields. They're optional -- they simplify system tuning because their values can be change by spinning a mouse wheel. To avoid confusion with many mathematical functions and other entries, these variables must be entered in uppercase. The controlling variable 'y' tracks the vertical axis in the model space.

The basic idea of these equation entries is that a negative result moves the lens surface toward the left in user-space, opposite for positive. The presence of two defining equations per lens means one can design any number of complex lens types by tuning the equations and numeric constants.

Saving a session preserves everything -- lens definitions, light-ray generator settings, everything. Named sessions are saved in the directory python_source/session_databases, which contains a named Sqlite3 database file for each user-defined session.

This program comes with a number of example projects ("sessions"), listed in the sessions dialog. Of particular interest are two telescope designs (Newtonian and Cassegrain) and a workbench for tuning hyperbolic lenses. For people unfamiliar with lens design, the hyperbolic-lens session reveals why the only advantage of spherical lenses is how cheap they are.

One more thing. Even though I used a lot of AI horsepower in creating this app (see below), the finished application uses no AI and does not require a GPU to function correctly.

**Vibe Coding**

As with most of my recent projects, this project greatly benefited from "Vibe coding," a slang expression referring to reliance on a code-adept LLM for code creation. My primary system is equipped with an RTX 4090 (24 GB VRAM) in a system with 96GB of RAM.

This is just enough horsepower to support a locally installed qwen3.6-35b-a3b-gguf:Q4_K_M from HuggingFace. I regularly compare this LLM with others and so far it prevails in comparisons on this system.

This may not be a fast-breaking story, but I recently dropped Ollama in favor of llama-server (the core on which Ollama depends), which substantially improved tokens/second and some other properties like context window size.

My daily agent is Claude Code. Although debates rage about different coding agents, I haven't found any others that I can get comfortable with. This is not a meaningful comparison -- maybe I should give other agents a better chance to show what they can do.

I've included the Claude Code configuration/archive files in this repository, so others can make changes without having to start from zero with Claude Code.
