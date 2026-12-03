MeetFlow orb fixed-pivot correction

This patch changes only:
- frontend/src/components/visual/Orb.jsx
- frontend/src/styles/animations.css

Install:
1. Extract this ZIP into the Homingo project root (the folder containing frontend/).
2. Allow the two files to be overwritten.
3. Restart Vite or let it hot-reload, then hard-refresh the browser (Ctrl+Shift+R).

The tick ring uses SVG animateTransform with an explicit pivot of 0,0 in the SVG viewBox.
It no longer relies on CSS transform-box / transform-origin calculations, which can use
an off-centre bounding box for the radial bar group. The core and orbit remain stationary;
the tick ring rotates around the centre at a 90-second cycle. No sizing, colour, font,
layout, backend, or dependency changes are included.
