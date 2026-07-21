// Standalone renderer for "Open Full-Size" (1920x1080)
// Receives: R (trace result), G (showGrid boolean)
// Renders into canvas#c

(function () {
    var canvas = document.getElementById('c');
    var ctx = canvas.getContext('2d');
    var w = canvas.width;
    var h = canvas.height;
    var result = R;
    var showGrid = G;

    // --- Coordinate transforms ---
    function userXToDisplay(x) { return (x + 2) / 4 * w; }
    function userYToDisplay(y) { return (1 - y) / 2 * h; }

    // --- Clear ---
    function clearCanvas() {
        ctx.fillStyle = '#0a0a1a';
        ctx.fillRect(0, 0, w, h);
    }

    // --- Grid ---
    function drawGrid() {
        if (!showGrid) return;
        var step = 0.2;
        ctx.font = Math.round(w / 180) + 'px sans-serif';
        ctx.lineWidth = 0.5;
        ctx.strokeStyle = 'rgba(100,150,200,0.4)';

        ctx.beginPath();
        for (var ux = -2; ux <= 2 + 1e-9; ux += step) {
            var rounded = Math.round(ux * 10) / 10;
            var dx = userXToDisplay(rounded);
            ctx.moveTo(dx, 0);
            ctx.lineTo(dx, h);
        }
        ctx.stroke();

        ctx.textAlign = 'center';
        ctx.textBaseline = 'top';
        for (ux = -2; ux <= 2 + 1e-9; ux += step) {
            rounded = Math.round(ux * 10) / 10;
            dx = userXToDisplay(rounded);
            if (rounded !== 0) {
                ctx.fillStyle = 'rgba(100,150,200,0.75)';
                ctx.fillText(rounded.toFixed(1), dx, h - 18);
            }
        }
        ctx.fillStyle = 'rgba(100,150,200,0.9)';
        ctx.fillText('0', userXToDisplay(0), h - 18);

        ctx.strokeStyle = 'rgba(100,150,200,0.4)';
        ctx.beginPath();
        for (var uy = -1; uy <= 1 + 1e-9; uy += step) {
            rounded = Math.round(uy * 10) / 10;
            var dy = userYToDisplay(rounded);
            ctx.moveTo(0, dy);
            ctx.lineTo(w, dy);
        }
        ctx.stroke();

        ctx.textAlign = 'right';
        ctx.textBaseline = 'middle';
        for (uy = -1; uy <= 1 + 1e-9; uy += step) {
            rounded = Math.round(uy * 10) / 10;
            dy = userYToDisplay(rounded);
            if (rounded !== 0) {
                ctx.fillStyle = 'rgba(100,150,200,0.75)';
                ctx.fillText(rounded.toFixed(1), 24, dy);
            }
        }
        ctx.fillStyle = 'rgba(100,150,200,0.9)';
        ctx.fillText('0', 24, userYToDisplay(0));
    }

    // --- Target line ---
    function drawTarget(targetX) {
        ctx.strokeStyle = '#e74c3c66';
        ctx.lineWidth = 1;
        ctx.setLineDash([5, 5]);
        ctx.beginPath();
        ctx.moveTo(userXToDisplay(targetX), 0);
        ctx.lineTo(userXToDisplay(targetX), h);
        ctx.stroke();
        ctx.setLineDash([]);
        ctx.fillStyle = '#e74c3c';
        ctx.font = Math.round(w / 140) + 'px sans-serif';
        ctx.textAlign = 'left';
        ctx.textBaseline = 'top';
        ctx.fillText('TARGET', userXToDisplay(targetX) + 5, 20);
    }

    // --- Rays ---
    function drawRays(rays) {
        ctx.strokeStyle = 'rgb(0,200,0)';
        ctx.lineWidth = 1.5;
        ctx.beginPath();
        for (var i = 0; i < rays.length; i++) {
            var ray = rays[i];
            if (ray.path.length < 2) continue;
            for (var j = 0; j < ray.path.length; j++) {
                var px = userXToDisplay(ray.path[j][0]);
                var py = userYToDisplay(ray.path[j][1]);
                if (j === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
            }
        }
        ctx.stroke();

        for (i = 0; i < rays.length; i++) {
            ray = rays[i];
            if (ray.path.length < 2) continue;
            var last = ray.path[ray.path.length - 1];
            var lx = userXToDisplay(last[0]);
            var ly = userYToDisplay(last[1]);
            ctx.fillStyle = ray.tir_point ? 'rgb(255,50,50)' : 'rgb(0,255,0)';
            ctx.beginPath();
            ctx.arc(lx, ly, 3, 0, Math.PI * 2);
            ctx.fill();
        }
    }

    // --- Lenses ---
    function drawLens(lr) {
        ctx.strokeStyle = 'rgba(100,180,255,1)';
        ctx.lineWidth = Math.round(w / 750);
        ctx.beginPath();

        var curve = lr.left_curve;
        for (i = 0; i < curve.length; i++) {
            px = userXToDisplay(curve[i][0]);
            py = userYToDisplay(curve[i][1]);
            if (i === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
        }
        curve = lr.right_curve;
        for (i = 0; i < curve.length; i++) {
            px = userXToDisplay(curve[i][0]);
            py = userYToDisplay(curve[i][1]);
            if (i === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
        }
        if (lr.top_line && lr.top_line.length === 2) {
            ctx.moveTo(userXToDisplay(lr.top_line[0][0]), userYToDisplay(lr.top_line[0][1]));
            ctx.lineTo(userXToDisplay(lr.top_line[1][0]), userYToDisplay(lr.top_line[1][1]));
        }
        if (lr.bottom_line && lr.bottom_line.length === 2) {
            ctx.moveTo(userXToDisplay(lr.bottom_line[0][0]), userYToDisplay(lr.bottom_line[0][1]));
            ctx.lineTo(userXToDisplay(lr.bottom_line[1][0]), userYToDisplay(lr.bottom_line[1][1]));
        }
        ctx.stroke();
    }

    // --- Main render ---
    clearCanvas();
    drawGrid();
    drawTarget(result.target_x);

    if (result.lens_results) {
        for (i = 0; i < result.lens_results.length; i++) {
            drawLens(result.lens_results[i]);
        }
    }

    drawRays(result.rays);
})();
