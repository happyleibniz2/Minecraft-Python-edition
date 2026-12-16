#version 120
varying vec4 uvLight;
varying vec4 tint;
void main() {
    uvLight = gl_MultiTexCoord0;
    tint = gl_Color;
    gl_Position = ftransform();
}
