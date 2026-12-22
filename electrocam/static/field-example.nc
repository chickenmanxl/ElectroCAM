%
(Field compensation example for default assembly)
(Nominal wall on right of travel, tool center left, Z is target floor)
G21 G90 G17 G94
T1 M6
S1000 M3
G54
G0 X-1.5 Y-1.5
G1 Z-0.15 F4
G1 X0 F5
G1 X1.5 F15
G0 Z1.5
M5
M30
%
