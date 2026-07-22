# Optical Ray Tracer

![Screenshot](./images/telescope_cassegrain_af5e0b10_sm.png)

This is an updated version of a same-name program I wrote decades ago in Java. Its purpose is to facilitate design and analysis of optical systems -- lenses, mirrors, prisms -- in advance of building optics. It's also an engaging interactive optical principles teaching tool.

The program, written in Python and JavaScript, relies on a local browser for display. The user interface preserves state between sessions, so one can exit, return and continue work on a project.

The application generates modeled beams of light, which are then deflected and reflected by lenses and mirrors. The program's mathematical cornerstone is Snell's Law, which defines how glass changes light's direction.

Unlike this program's antecedent, this new version supports complex optical modeling projects like that shown above, The shape of lenses is controlled by user-entered plain-text equations, which grants much latitude in lens design. Of particular interest is this program's ability to model hyperbolic lenses, much easier to model than to build.

The program's requirements are listed in requirments.txt, which includes fastapi, uvicorn and jinja2, Python libraries meant to support modern full-stack browser-based apps.

**Installation**

* Create a dedicated application directory, unpack this application's archive, and:
* ``$ pip install -r requirements.txt
* Then:
* ``$ ./launch_clickable.sh

On Linux, the launch command will run the program and start the system default browser, pointing to http://localhost:8092. On Windows, well, some adjustmnt may be required.

The easiest way to learn this program is to experiment -- look at the provided example "sessions" (meaning projects, more or less), create some optical elements, see what happens. The only slightly complex aspect is that the lens surfaces are governed by user-entered plain-text equations. Here are some examples:

Spherical lens:

* Left Surface X: -A\*sqrt(1-y\*y)
* Right Surface X: A\*sqrt(1-y\*y)

To simplify code entry, a right-click in the entry field will launch a multi-line editing dialog.

Hyperbolic lens:

* Left Surface X: -sqrt(y\*y+A) \* B
* Right Surface X: sqrt(y\*y+A) \* B

For hyperbolic lenses, one adjusts variables A and B while monitoring the lens' ability to converge light beams.

Parabolic surface (example: telescope mirror):

* Left (or right) Surface X: A * y\*y

The two named variables A and B are adjacent data entry fields that can be incremented/decremented with a mouse wheel.
